"""Static files that a browser may keep for a year, and compressed text.

The address of every static file holds a version, /static/v1a2b3c4d/site.css, made from all files in static/. As soon as one
of them changes, pages ask for new addresses; nothing has to be built or renamed. Files that name others by a relative
address (modules, fonts, pictures in the style sheet) stay within the same version by themselves."""
import gzip
import hashlib
import os
import re
import time
from functools import lru_cache
from importlib.metadata import version as installed

from django.conf import settings
from django.contrib.staticfiles.storage import StaticFilesStorage
from django.utils.cache import patch_vary_headers
from django.utils.text import compress_string

TEXT = ("text/", "application/json", "application/javascript", "image/svg+xml")
SMALLEST = 500          # bytes; below that compressing gains nothing
YEAR = 365 * 24 * 3600


def _files(folder):
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_dir():
                yield from _files(entry.path)
            else:
                facts = entry.stat()
                yield f"{entry.path}|{facts.st_size}|{facts.st_mtime_ns}"


@lru_cache(maxsize=1)
def _version(moment):
    parts = [installed("Django"), installed("django-unfold"), *sorted(_files(settings.BASE_DIR / "static"))]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:8]


LOOKED_FOR = 10     # seconds: while developing, a page asked for later than this after the last look at the files looks again
_looked = 0.0       # when that look was


def version():
    """While developing the files are looked at again when a page is asked for, every ten seconds at most (not for the files
    it asks for: on a disk shared with Windows that walk takes a second); on a server only when it starts."""
    return _version(_looked if settings.DEBUG else 0)


class VersionedStorage(StaticFilesStorage):
    def url(self, name):
        address = super().url(name)
        return address.replace(settings.STATIC_URL, f"{settings.STATIC_URL}v{version()}/", 1)


@lru_cache(maxsize=200)
def _compressed(body):
    return gzip.compress(body, 9, mtime=0)


class Assets:
    """Outside everything that answers with text. Takes the version out of the address before WhiteNoise looks for the file."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.address = re.compile(rf"{re.escape(settings.STATIC_URL)}v([0-9a-f]{{8}})/")

    def __call__(self, request):
        asked = self.address.match(request.path_info)
        if asked:
            request.path_info = request.path = settings.STATIC_URL + request.path_info[asked.end():]
        static = request.path_info.startswith(settings.STATIC_URL)
        if not static:
            global _looked
            if time.monotonic() - _looked >= LOOKED_FOR:
                _looked = time.monotonic()
        response = self.get_response(request)
        if static and response.status_code in (200, 304):
            # An old page may still ask with an old version: it gets the file of today, but must not keep it under that address.
            kept = asked and asked[1] == version()
            response["Cache-Control"] = f"public, max-age={YEAR}, immutable" if kept else "no-cache"
        elif not static and response.get("Content-Type", "").startswith("text/html"):
            response.setdefault("Cache-Control", "no-cache")           # a page opened again is the page of now, not a kept one
        return self.compress(request, response, static)

    def compress(self, request, response, static):
        if response.status_code != 200 or response.has_header("Content-Encoding") or not response.get("Content-Type", "").startswith(TEXT):
            return response
        if response.streaming and not static:
            return response
        patch_vary_headers(response, ("Accept-Encoding",))
        if request.method == "HEAD" or request.headers.get("Range") or not re.search(r"\bgzip\b", request.headers.get("Accept-Encoding", "")):
            return response
        body = b"".join(response.streaming_content) if response.streaming else response.content
        if response.streaming:
            response.streaming_content = [small := _compressed(body) if len(body) >= SMALLEST else body]
        elif len(body) >= SMALLEST:
            # Pages hold secrets such as the form token: a few random bytes hide what their length could give away (BREACH).
            response.content = small = compress_string(body, max_random_bytes=100)
        if len(body) >= SMALLEST:
            response["Content-Encoding"], response["Content-Length"] = "gzip", str(len(small))
            if response.get("ETag", "").startswith('"'):
                response["ETag"] = "W/" + response["ETag"]
        return response
