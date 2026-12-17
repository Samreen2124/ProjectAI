from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from ai_services.gemini_client import GeminiError, generate_text


class Command(BaseCommand):
    help = 'Check Gemini configuration and connectivity with a minimal prompt.'

    def handle(self, *args, **options):
        try:
            generate_text('Reply with the single word: connected')
        except GeminiError as error:
            raise CommandError(str(error)) from None

        self.stdout.write(
            self.style.SUCCESS(
                f'Gemini connection successful using model {settings.GEMINI_MODEL}.'
            )
        )
