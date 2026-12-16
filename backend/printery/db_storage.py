"""Photos (meter readings, delivery notes) kept in the database instead of on the server's disk.

A Render web service's own disk is wiped on every deploy unless a paid disk is attached, so photos
saved there vanished. The database (Neon) keeps them. Photos are already shrunk on the phone
(about 1600 px, JPEG), and any large one is shrunk again here so the database stays small.
"""
from io import BytesIO
from mimetypes import guess_type

from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible

MAX_SIDE = 1600
SHRINK_ABOVE = 500 * 1024  # bytes


def _shrink(data, name):
    if len(data) <= SHRINK_ABOVE:
        return data
    try:
        from PIL import Image, ImageOps
        img = ImageOps.exif_transpose(Image.open(BytesIO(data)))
        img.thumbnail((MAX_SIDE, MAX_SIDE))
        out = BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=75, optimize=True)
        return out.getvalue() if out.tell() < len(data) else data
    except Exception:
        return data  # not an image Pillow can read: keep it as it is


@deconstructible
class DatabaseStorage(Storage):
    def _model(self):
        from .models import StoredFile
        return StoredFile

    def _open(self, name, mode="rb"):
        row = self._model().objects.filter(name=name).only("content").first()
        if row is None:
            raise FileNotFoundError(name)
        f = ContentFile(bytes(row.content))
        f.name = name
        return f

    def _save(self, name, content):
        content.seek(0)
        data = _shrink(content.read(), name)
        self._model().objects.create(name=name, content=data, size=len(data),
                                     content_type=guess_type(name)[0] or "application/octet-stream")
        return name

    def exists(self, name):
        return self._model().objects.filter(name=name).exists()

    def delete(self, name):
        self._model().objects.filter(name=name).delete()

    def size(self, name):
        row = self._model().objects.filter(name=name).only("size").first()
        if row is None:
            raise FileNotFoundError(name)
        return row.size

    def url(self, name):
        from django.conf import settings
        return settings.MEDIA_URL + name
