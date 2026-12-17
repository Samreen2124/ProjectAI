from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateInvoiceStorage(FileSystemStorage):
    def __init__(self):
        location = Path(settings.BASE_DIR) / 'private_uploads' / 'finance'
        super().__init__(location=location, base_url=None)

    def url(self, name):
        raise ValueError('Invoice files are stored privately and have no public URL.')
