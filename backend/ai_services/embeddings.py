from functools import lru_cache

from django.conf import settings
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from .gemini_client import GeminiConfigurationError


@lru_cache(maxsize=1)
def _create_embeddings(api_key: str, model_name: str):
    return GoogleGenerativeAIEmbeddings(
        model=model_name,
        google_api_key=api_key,
    )


def get_embeddings():
    """Return the shared Gemini embeddings integration using Django settings."""
    api_key = settings.GEMINI_API_KEY
    model_name = settings.GEMINI_EMBEDDING_MODEL
    if not api_key:
        raise GeminiConfigurationError(
            'Gemini is not configured. Set GEMINI_API_KEY in backend/.env.'
        )
    if not model_name:
        raise GeminiConfigurationError(
            'Gemini is not configured. Set GEMINI_EMBEDDING_MODEL in backend/.env.'
        )
    return _create_embeddings(api_key, model_name)
