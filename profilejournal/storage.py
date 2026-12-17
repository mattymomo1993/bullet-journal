import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateStorage(FileSystemStorage):
    """Journal photos and drawings are private, so they are stored outside MEDIA_ROOT
    (which is served publicly) and only reachable through a view that checks the owner.

    The folder is read from settings.PRIVATE_MEDIA_ROOT each time, so tests can point it elsewhere."""

    def __init__(self):
        super().__init__(base_url=None)

    @property
    def base_location(self):
        return settings.PRIVATE_MEDIA_ROOT

    @property
    def location(self):
        return os.path.abspath(self.base_location)
