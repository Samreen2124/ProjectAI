from io import BytesIO
import uuid
from types import SimpleNamespace
from unittest.mock import Mock, patch

import chromadb
import pymupdf
from docx import Document as DocxDocument
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from google.genai import errors as genai_errors

from document_processing import (
    MAX_DOCUMENT_SIZE_BYTES,
    DocumentProcessingError,
    process_pdf_document,
    process_resume_document,
    process_text_document,
    process_uploaded_document,
    split_text,
)

from . import gemini_client
from .embeddings import _create_embeddings, get_embeddings
from .gemini_client import (
    GeminiAPIError,
    GeminiAuthenticationError,
    GeminiConfigurationError,
    GeminiConnectionError,
    GeminiModelError,
    GeminiRateLimitError,
    GeminiResponseError,
    GeminiServerError,
    generate_text,
)
from .langchain_client import _create_chat_model, get_chat_model
from .langgraph_workflow import build_text_workflow
from .rag_service import (
    INSUFFICIENT_CONTEXT_ANSWER,
    answer_question,
    retrieve_context,
)
from .vector_store import ChromaVectorStore


class GeminiClientTests(SimpleTestCase):
    def setUp(self):
        gemini_client._get_client.cache_clear()

    def tearDown(self):
        gemini_client._get_client.cache_clear()

    @override_settings(GEMINI_API_KEY='')
    def test_missing_api_key_fails_before_client_creation(self):
        with patch('ai_services.gemini_client.genai.Client') as client:
            with self.assertRaisesRegex(GeminiConfigurationError, 'GEMINI_API_KEY'):
                generate_text('hello')
        client.assert_not_called()

    @override_settings(GEMINI_API_KEY='test-key', GEMINI_MODEL='test-model')
    def test_sends_prompt_with_configured_model_and_returns_text(self):
        mock_client = Mock()
        mock_client.models.generate_content.return_value = SimpleNamespace(
            text='  Generated answer  '
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            self.assertEqual(generate_text('hello'), 'Generated answer')

        mock_client.models.generate_content.assert_called_once_with(
            model='test-model',
            contents='hello',
        )

    def test_rejects_empty_prompt_without_network_request(self):
        with self.assertRaisesRegex(ValueError, 'non-empty'):
            generate_text('  ')

    @override_settings(GEMINI_API_KEY='test-key', DEBUG=True)
    def test_classifies_rate_limit_with_development_status(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = genai_errors.ClientError(
            429,
            {'message': 'quota reached'},
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertRaisesRegex(GeminiRateLimitError, 'HTTP 429'):
                generate_text('hello')

    @override_settings(GEMINI_API_KEY='test-key', DEBUG=True)
    def test_http_error_logs_original_type_and_sanitized_message(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = genai_errors.ClientError(
            403,
            {
                'message': (
                    'API key not valid: test-key; '
                    'Authorization: Bearer bearer-secret-value'
                )
            },
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertLogs('ai_services.gemini_client', level='ERROR') as logs:
                with self.assertRaises(GeminiAuthenticationError) as raised:
                    generate_text('hello')

        self.assertIn('HTTP 403', str(raised.exception))
        self.assertIn('API key not valid', str(raised.exception))
        self.assertNotIn('test-key', str(raised.exception))
        self.assertNotIn('bearer-secret-value', str(raised.exception))
        self.assertIn('exception_type=ClientError', logs.output[0])
        self.assertIn('status_code=403', logs.output[0])
        self.assertNotIn('test-key', logs.output[0])
        self.assertNotIn('bearer-secret-value', logs.output[0])

    @override_settings(GEMINI_API_KEY='test-key', DEBUG=True)
    def test_invalid_key_error_includes_status_without_exposing_key(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = genai_errors.ClientError(
            400,
            {'message': 'API key not valid: test-key'},
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertRaises(GeminiAuthenticationError) as raised:
                generate_text('hello')

        self.assertIn('HTTP 400', str(raised.exception))
        self.assertNotIn('test-key', str(raised.exception))

    @override_settings(GEMINI_API_KEY='test-key', DEBUG=True)
    def test_not_found_is_reported_as_model_error(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = genai_errors.ClientError(
            404,
            {'message': 'Requested model was not found'},
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertRaises(GeminiModelError) as raised:
                generate_text('hello')

        self.assertEqual(raised.exception.status_code, 404)
        self.assertIn('HTTP 404', str(raised.exception))

    @override_settings(GEMINI_API_KEY='test-key', DEBUG=True)
    def test_server_errors_are_distinguished_from_network_errors(self):
        for status_code in (500, 503):
            mock_client = Mock()
            mock_client.models.generate_content.side_effect = genai_errors.ServerError(
                status_code,
                {'message': 'service unavailable'},
            )
            with self.subTest(status_code=status_code):
                gemini_client._get_client.cache_clear()
                with patch(
                    'ai_services.gemini_client.genai.Client',
                    return_value=mock_client,
                ):
                    with self.assertLogs(
                        'ai_services.gemini_client',
                        level='ERROR',
                    ) as logs:
                        with self.assertRaises(GeminiServerError) as raised:
                            generate_text('hello')

                self.assertEqual(raised.exception.status_code, status_code)
                self.assertIn(f'HTTP {status_code}', str(raised.exception))
                self.assertIn('exception_type=ServerError', logs.output[0])

    @override_settings(GEMINI_API_KEY='test-key', DEBUG=True)
    def test_network_errors_log_safe_details_and_are_distinct(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = ConnectionError(
            'network unavailable; authorization=Bearer network-secret'
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertLogs('ai_services.gemini_client', level='ERROR') as logs:
                with self.assertRaises(GeminiConnectionError) as raised:
                    generate_text('hello')

        self.assertIn('ConnectionError', str(raised.exception))
        self.assertNotIn('network-secret', str(raised.exception))
        self.assertIn('exception_type=ConnectionError', logs.output[0])
        self.assertNotIn('network-secret', logs.output[0])

    @override_settings(GEMINI_API_KEY='test-key', DEBUG=False)
    def test_production_http_errors_remain_generic(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = genai_errors.ClientError(
            404,
            {'message': 'Requested model was not found'},
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertRaises(GeminiModelError) as raised:
                generate_text('hello')

        self.assertEqual(
            str(raised.exception),
            'The configured Gemini model is unavailable.',
        )


    @override_settings(GEMINI_API_KEY='network-secret', DEBUG=False)
    def test_production_network_errors_remain_generic(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = ConnectionError(
            'network-secret'
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertLogs('ai_services.gemini_client', level='ERROR') as logs:
                with self.assertRaises(GeminiConnectionError) as raised:
                    generate_text('hello')

        self.assertEqual(
            str(raised.exception),
            'Could not connect to Gemini. Try again later.',
        )
        self.assertNotIn('network-secret', str(raised.exception))
        self.assertNotIn('network-secret', logs.output[0])

    @override_settings(GEMINI_API_KEY='test-key')
    def test_rejects_empty_generated_response(self):
        mock_client = Mock()
        mock_client.models.generate_content.return_value = SimpleNamespace(text='  ')
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertRaises(GeminiResponseError):
                generate_text('hello')

    @override_settings(GEMINI_API_KEY='test-key')
    def test_rejects_missing_text_response(self):
        mock_client = Mock()
        mock_client.models.generate_content.return_value = None
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertRaises(GeminiResponseError):
                generate_text('hello')

    @override_settings(GEMINI_API_KEY='test-key')
    def test_classifies_other_client_errors(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = genai_errors.ClientError(
            400,
            {'message': 'unsupported model'},
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertRaises(GeminiAPIError):
                generate_text('hello')

    @override_settings(GEMINI_API_KEY='')
    def test_management_command_reports_missing_key_without_calling_sdk(self):
        with patch('ai_services.gemini_client.genai.Client') as client:
            with self.assertRaisesRegex(CommandError, 'GEMINI_API_KEY'):
                call_command('test_gemini')
        client.assert_not_called()

    @override_settings(GEMINI_API_KEY='command-secret', DEBUG=True)
    def test_management_command_displays_sanitized_development_details(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = genai_errors.ClientError(
            404,
            {'message': 'Configured model was not found; command-secret'},
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertRaises(CommandError) as raised:
                call_command('test_gemini')

        self.assertIn('HTTP 404', str(raised.exception))
        self.assertIn('Configured model was not found', str(raised.exception))
        self.assertNotIn('command-secret', str(raised.exception))

    @override_settings(GEMINI_API_KEY='test-key', DEBUG=False)
    def test_management_command_keeps_production_error_generic(self):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = genai_errors.ClientError(
            404,
            {'message': 'private response detail'},
        )
        with patch('ai_services.gemini_client.genai.Client', return_value=mock_client):
            with self.assertRaises(CommandError) as raised:
                call_command('test_gemini')

        self.assertEqual(
            str(raised.exception),
            'The configured Gemini model is unavailable.',
        )


class LangChainIntegrationTests(SimpleTestCase):
    def setUp(self):
        _create_chat_model.cache_clear()

    def tearDown(self):
        _create_chat_model.cache_clear()

    @override_settings(GEMINI_API_KEY='test-key', GEMINI_MODEL='test-model')
    def test_chat_model_uses_existing_gemini_settings(self):
        with patch(
            'ai_services.langchain_client.ChatGoogleGenerativeAI'
        ) as chat_model_class:
            model = get_chat_model()

        chat_model_class.assert_called_once_with(
            model='test-model',
            google_api_key='test-key',
        )
        self.assertIs(model, chat_model_class.return_value)

    @override_settings(GEMINI_API_KEY='')
    def test_chat_model_requires_configured_api_key(self):
        with patch('ai_services.langchain_client.ChatGoogleGenerativeAI') as model:
            with self.assertRaisesRegex(GeminiConfigurationError, 'GEMINI_API_KEY'):
                get_chat_model()

        model.assert_not_called()

    def test_workflow_processes_text_with_injected_model(self):
        chat_model = Mock()
        chat_model.invoke.return_value = SimpleNamespace(content='Processed text')
        workflow = build_text_workflow(chat_model)

        result = workflow.invoke({'text': 'Input text'})

        self.assertEqual(result, {'text': 'Input text', 'response': 'Processed text'})
        chat_model.invoke.assert_called_once_with('Input text')


class DocumentProcessingTests(SimpleTestCase):
    def test_split_text_applies_chunk_size_and_overlap(self):
        chunks = split_text('alpha beta gamma delta epsilon', chunk_size=16, chunk_overlap=5)

        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 16 for chunk in chunks))
        self.assertTrue(any(
            set(first.split()) & set(second.split())
            for first, second in zip(chunks, chunks[1:])
        ))

    def test_text_chunks_keep_source_and_metadata(self):
        chunks = process_text_document(
            'Employee leave policy text.',
            document_name='leave.txt',
            source='hr/leave.txt',
            metadata={'agent_type': 'hr', 'department': 'people'},
        )

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, 'Employee leave policy text.')
        self.assertEqual(chunks[0].metadata['document_name'], 'leave.txt')
        self.assertEqual(chunks[0].metadata['source'], 'hr/leave.txt')
        self.assertEqual(chunks[0].metadata['agent_type'], 'hr')

    def test_pdf_extraction_retains_page_number(self):
        pdf = pymupdf.open()
        page = pdf.new_page()
        page.insert_text((72, 72), 'Invoice amount is 125 dollars.')
        content = pdf.tobytes()
        pdf.close()

        chunks = process_pdf_document(
            content,
            document_name='invoice.pdf',
            source='finance/invoice.pdf',
        )

        self.assertEqual(len(chunks), 1)
        self.assertIn('Invoice amount is 125 dollars.', chunks[0].text)
        self.assertEqual(chunks[0].metadata['page_number'], 1)

    def test_empty_and_unreadable_documents_are_safe(self):
        self.assertEqual(
            process_text_document('', document_name='empty.txt'),
            [],
        )
        self.assertEqual(
            process_pdf_document(b'', document_name='empty.pdf'),
            [],
        )
        with self.assertRaises(DocumentProcessingError):
            process_pdf_document(b'not a PDF', document_name='broken.pdf')

    def test_upload_validation_checks_type_and_size(self):
        with self.assertRaisesRegex(DocumentProcessingError, 'Only plain text and PDF'):
            process_uploaded_document(b'text', filename='notes.docx')
        with self.assertRaisesRegex(DocumentProcessingError, 'size limit'):
            process_uploaded_document(
                b'x' * (MAX_DOCUMENT_SIZE_BYTES + 1),
                filename='large.txt',
            )
        with self.assertRaises(DocumentProcessingError):
            process_uploaded_document(b'\xff', filename='bad.txt')

    def test_resume_pdf_extracts_text_page_by_page(self):
        pdf = pymupdf.open()
        pdf.new_page().insert_text((72, 72), 'Resume page one.')
        pdf.new_page().insert_text((72, 72), 'Resume page two.')
        content = pdf.tobytes()
        pdf.close()

        text = process_resume_document(content, filename='resume.pdf')

        self.assertIn('Resume page one.', text)
        self.assertIn('Resume page two.', text)
        self.assertIn('\n\n', text)

    def test_resume_docx_extracts_paragraphs_and_table_cells(self):
        document = DocxDocument()
        document.add_paragraph('  Experienced   software engineer.  ')
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = 'Python'
        table.cell(0, 1).text = 'Django'
        content = BytesIO()
        document.save(content)

        text = process_resume_document(
            content.getvalue(),
            filename='resume.docx',
        )

        self.assertIn('Experienced software engineer.', text)
        self.assertIn('Python | Django', text)

    def test_resume_processing_rejects_empty_documents(self):
        empty_pdf = pymupdf.open()
        empty_pdf.new_page()
        pdf_content = empty_pdf.tobytes()
        empty_pdf.close()

        empty_docx = DocxDocument()
        docx_content = BytesIO()
        empty_docx.save(docx_content)

        for filename, content in (
            ('empty.pdf', pdf_content),
            ('empty.docx', docx_content.getvalue()),
        ):
            with self.subTest(filename=filename):
                with self.assertRaisesRegex(
                    DocumentProcessingError,
                    'no extractable text',
                ):
                    process_resume_document(content, filename=filename)

    def test_resume_processing_rejects_invalid_extensions_and_mismatched_formats(self):
        pdf = pymupdf.open()
        pdf.new_page().insert_text((72, 72), 'Resume text.')
        pdf_content = pdf.tobytes()
        pdf.close()

        docx = DocxDocument()
        docx.add_paragraph('Resume text.')
        docx_content = BytesIO()
        docx.save(docx_content)

        with self.assertRaisesRegex(DocumentProcessingError, 'Only PDF and DOCX'):
            process_resume_document(pdf_content, filename='resume.txt')
        with self.assertRaisesRegex(DocumentProcessingError, 'does not match a PDF'):
            process_resume_document(docx_content.getvalue(), filename='resume.pdf')
        with self.assertRaisesRegex(DocumentProcessingError, 'DOCX file'):
            process_resume_document(pdf_content, filename='resume.docx')

    def test_resume_processing_enforces_size_limit_and_rejects_corruption(self):
        with self.assertRaisesRegex(DocumentProcessingError, 'size limit'):
            process_resume_document(
                b'%PDF-' + b'x' * MAX_DOCUMENT_SIZE_BYTES,
                filename='large.pdf',
            )
        with self.assertRaisesRegex(DocumentProcessingError, 'PDF could not be read'):
            process_resume_document(b'%PDF-corrupt', filename='broken.pdf')
        with self.assertRaisesRegex(DocumentProcessingError, 'DOCX file'):
            process_resume_document(b'not a DOCX package', filename='broken.docx')

    def test_resume_addition_does_not_change_shared_txt_and_pdf_processing(self):
        pdf = pymupdf.open()
        pdf.new_page().insert_text((72, 72), 'Invoice amount is 125 dollars.')
        pdf_content = pdf.tobytes()
        pdf.close()

        text_chunks = process_uploaded_document(
            b'Existing UTF-8 policy.',
            filename='policy.txt',
        )
        pdf_chunks = process_uploaded_document(
            pdf_content,
            filename='invoice.pdf',
        )

        self.assertEqual(text_chunks[0].text, 'Existing UTF-8 policy.')
        self.assertEqual(
            pdf_chunks[0].text,
            'Invoice amount is 125 dollars.',
        )
        self.assertEqual(pdf_chunks[0].metadata['page_number'], 1)


class EmbeddingIntegrationTests(SimpleTestCase):
    def setUp(self):
        _create_embeddings.cache_clear()

    def tearDown(self):
        _create_embeddings.cache_clear()

    @override_settings(
        GEMINI_API_KEY='test-key',
        GEMINI_EMBEDDING_MODEL='test-embedding-model',
    )
    def test_embeddings_use_configured_gemini_model_and_api_key(self):
        with patch(
            'ai_services.embeddings.GoogleGenerativeAIEmbeddings'
        ) as embeddings_class:
            embeddings = get_embeddings()

        embeddings_class.assert_called_once_with(
            model='test-embedding-model',
            google_api_key='test-key',
        )
        self.assertIs(embeddings, embeddings_class.return_value)

    @override_settings(GEMINI_API_KEY='')
    def test_missing_api_key_fails_before_embedding_client_creation(self):
        with patch('ai_services.embeddings.GoogleGenerativeAIEmbeddings') as model:
            with self.assertRaisesRegex(GeminiConfigurationError, 'GEMINI_API_KEY'):
                get_embeddings()
        model.assert_not_called()


class ChromaVectorStoreTests(SimpleTestCase):
    def setUp(self):
        self.embeddings = Mock()
        self.client = chromadb.EphemeralClient()
        self.embeddings.embed_documents.side_effect = lambda texts: [
            [1.0, 0.0] if 'leave' in text.lower() else [0.0, 1.0]
            for text in texts
        ]
        self.embeddings.embed_query.side_effect = lambda query: (
            [1.0, 0.0] if 'leave' in query.lower() else [0.0, 1.0]
        )
        self.store = ChromaVectorStore(
            embeddings=self.embeddings,
            collection_name=f'test_{uuid.uuid4().hex}',
            client=self.client,
        )

    def test_add_and_search_documents_with_metadata_filters(self):
        chunks = process_text_document(
            'The leave policy provides annual leave.',
            document_name='leave.txt',
            source='hr/leave.txt',
            metadata={'agent_type': 'hr'},
        ) + process_text_document(
            'Invoice processing requires a purchase order.',
            document_name='invoice.txt',
            source='finance/invoice.txt',
            metadata={'agent_type': 'finance'},
        )

        self.assertEqual(self.store.add_documents(chunks), 2)
        matches = self.store.search(
            'leave policy',
            filters={'agent_type': 'hr', 'source': 'hr/leave.txt'},
        )

        self.assertEqual(len(matches), 1)
        self.assertIn('leave policy', matches[0]['text'])
        self.assertEqual(matches[0]['metadata']['document_name'], 'leave.txt')
        self.assertEqual(matches[0]['metadata']['agent_type'], 'hr')

    def test_reingestion_updates_existing_chunks_and_source_can_be_deleted(self):
        first = process_text_document(
            'The old leave policy.',
            document_name='leave.txt',
            source='hr/leave.txt',
        )
        updated = process_text_document(
            'The updated leave policy.',
            document_name='leave.txt',
            source='hr/leave.txt',
        )
        self.assertEqual(self.store.add_documents(first), 1)
        self.assertEqual(self.store.add_documents(updated), 1)
        matches = self.store.search('leave policy')
        self.assertEqual(len(matches), 1)
        self.assertIn('updated', matches[0]['text'])

        self.assertEqual(self.store.delete_source('hr/leave.txt'), 1)
        self.assertEqual(self.store.search('leave policy'), [])


class RAGServiceTests(SimpleTestCase):
    def setUp(self):
        self.embeddings = Mock()
        self.embeddings.embed_documents.side_effect = lambda texts: [
            [1.0, 0.0] if 'delivery' in text.lower() else [0.0, 1.0]
            for text in texts
        ]
        self.embeddings.embed_query.side_effect = lambda query: (
            [1.0, 0.0] if 'delivery' in query.lower() else [0.0, 1.0]
        )
        self.store = ChromaVectorStore(
            embeddings=self.embeddings,
            collection_name=f'rag_test_{uuid.uuid4().hex}',
            client=chromadb.EphemeralClient(),
        )

    @override_settings(RAG_MAX_COSINE_DISTANCE=0.35)
    def test_retrieval_keeps_relevant_and_rejects_irrelevant_documents(self):
        chunks = process_text_document(
            'Delivery tracking information for customer orders.',
            document_name='delivery-faq.txt',
            source='email/delivery-faq.txt',
        ) + process_text_document(
            'Payment methods and invoice terms.',
            document_name='payment-policy.txt',
            source='email/payment-policy.txt',
        )
        self.store.add_documents(chunks, agent_type='email')

        results = retrieve_context(
            'Where is my delivery?',
            vector_store=self.store,
            filters={'agent_type': 'email'},
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0]['metadata']['document_name'],
            'delivery-faq.txt',
        )
        self.assertLessEqual(results[0]['distance'], 0.35)
        self.assertEqual(
            self.store.search('Where is my delivery?')[1]['distance'],
            1.0,
        )

    @override_settings(RAG_MAX_COSINE_DISTANCE=0.35)
    def test_empty_collection_returns_no_context(self):
        results = retrieve_context(
            'Where is my delivery?',
            vector_store=self.store,
            filters={'agent_type': 'email'},
        )

        self.assertEqual(results, [])

    @override_settings(RAG_MAX_COSINE_DISTANCE=0.35)
    def test_email_metadata_filter_is_preserved_during_retrieval(self):
        chunks = process_text_document(
            'Delivery tracking information for customer orders.',
            document_name='email-delivery-faq.txt',
            source='email/delivery-faq.txt',
        ) + process_text_document(
            'Delivery tracking information for customer orders.',
            document_name='hr-delivery-faq.txt',
            source='hr/delivery-faq.txt',
        )
        self.store.add_documents(chunks[:1], agent_type='email')
        self.store.add_documents(chunks[1:], agent_type='hr')

        results = retrieve_context(
            'Where is my delivery?',
            vector_store=self.store,
            filters={'agent_type': 'email'},
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['metadata']['agent_type'], 'email')

    def test_answer_uses_retrieved_context_and_returns_metadata(self):
        documents = [{
            'text': 'Annual leave is 20 days.',
            'metadata': {
                'document_name': 'leave-policy.pdf',
                'source': 'hr/leave-policy.pdf',
                'page_number': 2,
            },
            'distance': 0.1,
        }]
        store = Mock()
        store.search.return_value = documents
        model = Mock()
        model.invoke.return_value = SimpleNamespace(content='Annual leave is 20 days.')

        result = answer_question(
            'How many annual leave days?',
            vector_store=store,
            chat_model=model,
        )

        self.assertEqual(result['answer'], 'Annual leave is 20 days.')
        self.assertEqual(result['retrieved_documents'], documents)
        prompt = model.invoke.call_args.args[0]
        self.assertIn('Annual leave is 20 days.', prompt)
        self.assertIn('Source: hr/leave-policy.pdf', prompt)
        self.assertIn(INSUFFICIENT_CONTEXT_ANSWER, prompt)

    def test_no_retrieved_documents_returns_insufficient_context_without_model_call(self):
        store = Mock()
        store.search.return_value = []
        model = Mock()

        result = answer_question(
            'What is the policy?',
            vector_store=store,
            chat_model=model,
        )

        self.assertEqual(result['answer'], INSUFFICIENT_CONTEXT_ANSWER)
        self.assertEqual(result['retrieved_documents'], [])
        model.invoke.assert_not_called()
