from functools import lru_cache
import logging
import time
from typing import Callable, TypeVar

import httpx
from django.conf import settings
from google import genai
from google.genai import errors as genai_errors
from google.genai.types import EmbedContentConfig, HttpOptions, HttpRetryOptions
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import GoogleTimeoutError


logger = logging.getLogger(__name__)

HELPDESK_GEMINI_TIMEOUT_SECONDS = 20
HELPDESK_GEMINI_RETRY_DELAY_SECONDS = 0.25
HELPDESK_GEMINI_MAX_ATTEMPTS = 2
_EMBEDDING_TIMEOUT_MILLISECONDS = HELPDESK_GEMINI_TIMEOUT_SECONDS * 1000

_T = TypeVar('_T')


class HelpdeskProviderError(Exception):
    def __init__(self, stage: str, reason_code: str):
        self.stage = stage
        self.reason_code = reason_code
        super().__init__(_failure_message(stage, reason_code))


def _failure_message(stage: str, reason_code: str) -> str:
    if stage == 'knowledge_embedding':
        operation = 'IT knowledge retrieval'
    else:
        operation = 'AI ticket analysis'

    if reason_code == 'provider_configuration':
        return 'IT Helpdesk AI is not configured. Please contact an administrator.'
    if reason_code == 'provider_timeout':
        return f'{operation} timed out. Please try again.'
    if reason_code == 'invalid_provider_response':
        return f'{operation} returned an invalid response. Please try again.'
    return f'{operation} is temporarily unavailable. Please try again.'


def _exception_chain(error: BaseException):
    seen = set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _provider_status_code(error: BaseException) -> int | None:
    for cause in _exception_chain(error):
        code = getattr(cause, 'code', None)
        if isinstance(code, int):
            return code
        response = getattr(cause, 'response', None)
        status_code = getattr(response, 'status_code', None)
        if isinstance(status_code, int):
            return status_code
    return None


def _original_provider_exception(error: BaseException) -> BaseException:
    chain = list(_exception_chain(error))
    for cause in reversed(chain):
        if (
            _provider_status_code(cause) is not None
            or isinstance(
                cause,
                (
                    GoogleTimeoutError,
                    httpx.TimeoutException,
                    httpx.TransportError,
                    TimeoutError,
                    ConnectionError,
                    OSError,
                ),
            )
        ):
            return cause
    return chain[-1] if chain else error


def _is_timeout(error: BaseException) -> bool:
    return any(
        isinstance(
            cause,
            (GoogleTimeoutError, httpx.TimeoutException, TimeoutError),
        )
        for cause in _exception_chain(error)
    )


def _is_retryable(error: BaseException) -> bool:
    if _is_timeout(error):
        return True
    if _provider_status_code(error) in (503, 504):
        return True
    return any(
        isinstance(cause, (httpx.TransportError, ConnectionError, OSError))
        for cause in _exception_chain(error)
    )


def _reason_code(error: BaseException) -> str:
    if _is_timeout(error):
        return 'provider_timeout'
    if _provider_status_code(error) in (503, 504):
        return 'provider_unavailable'
    return 'provider_failure'


def run_helpdesk_provider_call(
    operation: Callable[[], _T],
    *,
    stage: str,
) -> _T:
    for attempt in range(HELPDESK_GEMINI_MAX_ATTEMPTS):
        try:
            return operation()
        except Exception as error:
            retryable = _is_retryable(error)
            will_retry = (
                attempt + 1 < HELPDESK_GEMINI_MAX_ATTEMPTS
                and retryable
            )
            original_error = _original_provider_exception(error)
            logger.warning(
                'Helpdesk Gemini provider call failed '
                '(stage=%s attempt=%s/%s provider_exception_type=%s '
                'provider_status_code=%s reason_code=%s retryable=%s '
                'will_retry=%s)',
                stage,
                attempt + 1,
                HELPDESK_GEMINI_MAX_ATTEMPTS,
                type(original_error).__name__,
                _provider_status_code(error),
                _reason_code(error),
                retryable,
                will_retry,
            )
            if will_retry:
                time.sleep(HELPDESK_GEMINI_RETRY_DELAY_SECONDS)
                continue
            raise HelpdeskProviderError(stage, _reason_code(error)) from None

    raise AssertionError('The Helpdesk provider retry loop did not return.')


@lru_cache(maxsize=1)
def _create_helpdesk_chat_model(api_key: str, model_name: str):
    return ChatGoogleGenerativeAI(
        model=model_name,
        google_api_key=api_key,
        request_timeout=HELPDESK_GEMINI_TIMEOUT_SECONDS,
        retries=1,
    )


def get_helpdesk_chat_model():
    api_key = settings.GEMINI_API_KEY
    model_name = settings.GEMINI_MODEL
    if not api_key or not model_name:
        raise HelpdeskProviderError('chat_generation', 'provider_configuration')
    return _create_helpdesk_chat_model(api_key, model_name)


@lru_cache(maxsize=1)
def _create_helpdesk_embedding_client(api_key: str):
    return genai.Client(
        api_key=api_key,
        http_options=HttpOptions(
            timeout=_EMBEDDING_TIMEOUT_MILLISECONDS,
            retry_options=HttpRetryOptions(attempts=1),
        ),
    )


class HelpdeskQueryEmbeddings:
    def __init__(self, client, model_name: str):
        self.client = client
        self.model_name = model_name

    def embed_query(self, text: str) -> list[float]:
        response = run_helpdesk_provider_call(
            lambda: self.client.models.embed_content(
                model=self.model_name,
                contents=text,
                config=EmbedContentConfig(task_type='RETRIEVAL_QUERY'),
            ),
            stage='knowledge_embedding',
        )
        embeddings = getattr(response, 'embeddings', None)
        values = (
            getattr(embeddings[0], 'values', None)
            if isinstance(embeddings, list) and embeddings
            else None
        )
        if not isinstance(values, (list, tuple)) or not values:
            raise HelpdeskProviderError(
                'knowledge_embedding',
                'invalid_provider_response',
            )
        return list(values)


def get_helpdesk_query_embeddings() -> HelpdeskQueryEmbeddings:
    api_key = settings.GEMINI_API_KEY
    model_name = settings.GEMINI_EMBEDDING_MODEL
    if not api_key or not model_name:
        raise HelpdeskProviderError(
            'knowledge_embedding',
            'provider_configuration',
        )
    return HelpdeskQueryEmbeddings(
        _create_helpdesk_embedding_client(api_key),
        model_name,
    )
