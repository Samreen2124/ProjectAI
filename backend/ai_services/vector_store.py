import hashlib
import json
from pathlib import Path
from typing import Any, Sequence

import chromadb
from django.conf import settings

from document_processing import DocumentChunk

from .embeddings import get_embeddings


def _stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _chroma_metadata(metadata: dict[str, Any]) -> dict[str, str | int | float | bool]:
    result = {}
    complex_metadata = {}
    for key, value in metadata.items():
        if value is None:
            continue
        if isinstance(value, (str, int, float, bool)):
            result[key] = value
        else:
            complex_metadata[key] = value
    if complex_metadata:
        result['additional_metadata_json'] = json.dumps(
            complex_metadata,
            sort_keys=True,
            default=str,
        )
    return result


class ChromaVectorStore:
    """Persistent Chroma storage using explicit LangChain embedding calls."""

    def __init__(
        self,
        *,
        embeddings=None,
        persist_directory: str | Path | None = None,
        collection_name: str = 'business_documents',
        client=None,
    ):
        self.embeddings = embeddings if embeddings is not None else get_embeddings()
        if client is None:
            directory = Path(
                persist_directory or settings.CHROMA_PERSIST_DIRECTORY
            ).expanduser()
            directory.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(directory))
        self.client = client
        self.collection = client.get_or_create_collection(
            name=collection_name,
            metadata={'hnsw:space': 'cosine'},
            embedding_function=None,
        )

    def add_documents(
        self,
        documents: Sequence[DocumentChunk],
        *,
        agent_type: str | None = None,
    ) -> int:
        if not documents:
            return 0

        grouped: dict[str, list[DocumentChunk]] = {}
        for document in documents:
            if not isinstance(document, DocumentChunk):
                raise TypeError('Documents must be DocumentChunk instances.')
            if not document.text.strip():
                continue
            if not document.metadata.get('source'):
                raise ValueError('Each document chunk must include a source.')
            document_name = str(
                document.metadata.get('document_name')
                or document.metadata['source']
            )
            document_key = _stable_hash(
                f"{document.metadata['source']}\0{document_name}"
            )
            grouped.setdefault(document_key, []).append(document)

        added_count = 0
        for document_key, chunks in grouped.items():
            ids = []
            texts = []
            metadatas = []
            for position, chunk in enumerate(chunks):
                metadata = dict(chunk.metadata)
                metadata['document_id'] = document_key
                metadata['chunk_index'] = metadata.get('chunk_index', position)
                if agent_type is not None:
                    metadata['agent_type'] = agent_type
                metadata = _chroma_metadata(metadata)
                page_number = metadata.get('page_number', '')
                chunk_id = _stable_hash(
                    f"{document_key}\0{page_number}\0{metadata['chunk_index']}"
                )
                ids.append(chunk_id)
                texts.append(chunk.text)
                metadatas.append(metadata)

            vectors = self.embeddings.embed_documents(texts)
            existing = self.collection.get(
                where={'document_id': document_key},
                include=['metadatas'],
            )
            stale_ids = sorted(set(existing['ids']) - set(ids))
            if stale_ids:
                self.collection.delete(ids=stale_ids)

            self.collection.upsert(
                ids=ids,
                documents=texts,
                embeddings=vectors,
                metadatas=metadatas,
            )
            added_count += len(ids)
        return added_count

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError('Search query must be a non-empty string.')
        if limit <= 0:
            raise ValueError('Search limit must be greater than zero.')

        query_vector = self.embeddings.embed_query(query.strip())
        where_filter = None
        if filters:
            predicates = [{key: value} for key, value in filters.items()]
            where_filter = predicates[0] if len(predicates) == 1 else {
                '$and': predicates
            }
        results = self.collection.query(
            query_embeddings=[query_vector],
            n_results=limit,
            where=where_filter,
            include=['documents', 'metadatas', 'distances'],
        )
        matches = []
        for text, metadata, distance in zip(
            results['documents'][0],
            results['metadatas'][0],
            results['distances'][0],
        ):
            matches.append(
                {
                    'text': text,
                    'metadata': metadata,
                    'distance': distance,
                }
            )
        return matches

    def delete_source(self, source: str) -> int:
        if not isinstance(source, str) or not source.strip():
            raise ValueError('A non-empty document source is required.')
        matches = self.collection.get(
            where={'source': source.strip()},
            include=['metadatas'],
        )
        ids = matches['ids']
        if ids:
            self.collection.delete(ids=ids)
        return len(ids)
