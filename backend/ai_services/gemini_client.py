from functools import lru_cache
import logging
import os
import re

import httpx
from django.conf import settings
from google import genai
from google.genai import errors as genai_errors


logger = logging.getLogger(__name__)

_LABELED_SECRET_PATTERN = re.compile(
    r'(?i)\b(api[_ -]?key|authorization|access[_ -]?token|refresh[_ -]?token|'
    r'password|secret|credential)\b\s*([=:])\s*'
    r'(?:"[^"]*"|\'[^\']*\'|Bearer\s+)?[^\s,;&]+'
)
_QUERY_KEY_PATTERN = re.compile(r'(?i)([?&]key=)[^&\s]+')
_GOOGLE_KEY_PATTERN = re.compile(r'\bAIza[0-9A-Za-z_-]{20,}\b')
_JWT_PATTERN = re.compile(
    r'\beyJ[0-9A-Za-z_-]+\.[0-9A-Za-z_-]+\.[0-9A-Za-z_-]+\b'
)
_GOOGLE_ACCESS_TOKEN_PATTERN = re.compile(r'\bya29\.[0-9A-Za-z_-]+\b')
_URL_PASSWORD_PATTERN = re.compile(r'(?i)(://[^:/\s]+:)[^@\s]+(@)')


class GeminiError(Exception):
    """Base exception for errors raised by the Gemini service."""

    def __init__(self, message, *, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class GeminiConfigurationError(GeminiError):
    """Gemini is not configured correctly for this environment."""


class GeminiAuthenticationError(GeminiError):
    """Gemini rejected the configured API key."""


class GeminiRateLimitError(GeminiError):
    """Gemini rate limit or quota was reached."""


class GeminiModelError(GeminiError):
    """Gemini does not recognize or cannot access the configured model."""


class GeminiServerError(GeminiError):
    """Gemini returned a server-side error."""


class GeminiConnectionError(GeminiError):
    """Gemini could not be reached because of a network error."""


class GeminiResponseError(GeminiError):
    """Gemini returned no usable text."""


class GeminiAPIError(GeminiError):
    """Gemini rejected the request for a reason other than authentication."""


@lru_cache(maxsize=1)
def _get_client():
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        raise GeminiConfigurationError(
            'Gemini is not configured. Set GEMINI_API_KEY in backend/.env.'
        )
    return genai.Client(api_key=api_key)


def _is_invalid_api_key_error(error: genai_errors.ClientError) -> bool:
    if error.code in (401, 403):
        return True

    if error.code != 400:
        return False

    message = str(error.message or '').lower()
    return any(
        indicator in message
        for indicator in ('api key not valid', 'invalid api key', 'api_key_invalid')
    )


def sanitize_error_message(message):
    safe_message = str(message or 'No response message was provided.')

    sensitive_values = [settings.GEMINI_API_KEY, settings.SECRET_KEY]
    for name, value in os.environ.items():
        if any(
            marker in name.upper()
            for marker in ('KEY', 'TOKEN', 'PASSWORD', 'SECRET', 'CREDENTIAL')
        ):
            sensitive_values.append(value)

    for secret in sensitive_values:
        if secret and len(secret) >= 6:
            safe_message = safe_message.replace(secret, '[REDACTED]')

    safe_message = _LABELED_SECRET_PATTERN.sub(r'\1\2[REDACTED]', safe_message)
    safe_message = _QUERY_KEY_PATTERN.sub(r'\1[REDACTED]', safe_message)
    safe_message = _GOOGLE_KEY_PATTERN.sub('[REDACTED]', safe_message)
    safe_message = _JWT_PATTERN.sub('[REDACTED]', safe_message)
    safe_message = _GOOGLE_ACCESS_TOKEN_PATTERN.sub('[REDACTED]', safe_message)
    safe_message = _URL_PASSWORD_PATTERN.sub(r'\1[REDACTED]\2', safe_message)
    safe_message = ' '.join(safe_message.split())
    return safe_message[:500]


def _raise_api_error(error):
    status_code = error.code
    safe_message = sanitize_error_message(error.message or error.status)
    logger.error(
        'Gemini API request failed: exception_type=%s status_code=%s message=%s',
        type(error).__name__,
        status_code,
        safe_message,
    )

    if status_code == 429:
        error_class = GeminiRateLimitError
        generic_message = 'Gemini quota is unavailable. Try again later.'
        category = 'Gemini quota error'
    elif status_code in (401, 403) or _is_invalid_api_key_error(error):
        error_class = GeminiAuthenticationError
        generic_message = 'Gemini authentication failed.'
        category = 'Gemini authentication error'
    elif status_code == 404:
        error_class = GeminiModelError
        generic_message = 'The configured Gemini model is unavailable.'
        category = 'Gemini model error'
    elif status_code is not None and status_code >= 500:
        error_class = GeminiServerError
        generic_message = 'Gemini is temporarily unavailable. Try again later.'
        category = 'Gemini server error'
    else:
        error_class = GeminiAPIError
        generic_message = 'Gemini could not process the request.'
        category = 'Gemini API error'

    if settings.DEBUG:
        detail = f'{category} (HTTP {status_code}): {safe_message}'
    else:
        detail = generic_message
    raise error_class(detail, status_code=status_code) from None


def _raise_connection_error(error):
    safe_message = sanitize_error_message(error)
    logger.error(
        'Gemini network request failed: exception_type=%s message=%s',
        type(error).__name__,
        safe_message,
    )
    if settings.DEBUG:
        detail = (
            f'Gemini network error ({type(error).__name__}): {safe_message}'
        )
    else:
        detail = 'Could not connect to Gemini. Try again later.'
    raise GeminiConnectionError(detail) from None


def generate_text(prompt: str, *, model: str | None = None) -> str:
    """Send a text prompt to Gemini and return its generated text."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('Prompt must be a non-empty string.')

    model_name = (model or settings.GEMINI_MODEL).strip()
    if not model_name:
        raise GeminiConfigurationError(
            'Gemini is not configured. Set GEMINI_MODEL in backend/.env.'
        )

    client = _get_client()
    try:
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
        )
    except genai_errors.APIError as error:
        _raise_api_error(error)
    except (httpx.HTTPError, OSError) as error:
        _raise_connection_error(error)

    generated_text = getattr(response, 'text', None)
    if not isinstance(generated_text, str) or not generated_text.strip():
        raise GeminiResponseError('Gemini returned an empty response.')

    return generated_text.strip()
