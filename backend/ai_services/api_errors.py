import logging

from rest_framework import status
from rest_framework.response import Response


logger = logging.getLogger(__name__)

AI_DEPENDENCY_UNAVAILABLE_CODE = 'AI_DEPENDENCY_UNAVAILABLE'
AI_DEPENDENCY_UNAVAILABLE_DETAIL = (
    'AI processing is unavailable in this environment. Contact an administrator.'
)


def dependency_unavailable_response(service: str, error: ImportError) -> Response:
    logger.error(
        'AI dependency unavailable (service=%s exception_type=%s)',
        service,
        type(error).__name__,
    )
    return Response(
        {
            'code': AI_DEPENDENCY_UNAVAILABLE_CODE,
            'detail': AI_DEPENDENCY_UNAVAILABLE_DETAIL,
        },
        status=status.HTTP_503_SERVICE_UNAVAILABLE,
    )
