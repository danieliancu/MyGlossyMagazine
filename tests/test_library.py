import hashlib
import json
import os
import subprocess
import sys

import pytest
from PIL import Image

from apps.library import importer
from apps.library.models import Photo

from .conftest import make_image

pytestmark = pytest.mark.django_db


def test_scan_handles_nested_rotated_broken_and_duplicate_files(settings):
    root = settings.IMPORT_ROOT
    exif = Image.Exif()
    exif[0x0112] = 6
    exif.get_ifd(0x8769)[0x9003] = "2025:07:14 18:30:00"
    make_image(root / "a" / "b" / "turned.jpg", (900, 600), 1, exif=exif)
    original = make_image(root / "a" / "one.png", seed=2)
    (root / "copy.png").write_bytes(original.read_bytes())
    make_image(root / "web.webp", seed=3)
    (root / "broken.jpg").write_bytes(b"not a picture")
    (root / "notes.txt").write_text("ignored")
    (root / "phone.tiff").write_bytes(b"x")
    (root / "captions.json").write_text(json.dumps({"web.webp": {"caption": "La mare"}}), "utf-8")
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}

    result = importer.scan()

    assert result["found"] == 5 and result["failed"] == 1
    assert any("phone.tiff" in w for w in result["warnings"])
    turned = Photo.objects.get(rel_path="a/b/turned.jpg")
    assert (turned.width, turned.height) == (600, 900)
    assert turned.captured_at.isoformat().startswith("2025-07-14T18:30")
    assert Image.open(importer.derived_path(turned.pk, "proxy")).size == (600, 900)
    assert Photo.objects.get(rel_path="a/one.png").captured_at is None   # file dates are not capture dates
    assert Photo.objects.get(rel_path="copy.png").sha256 == Photo.objects.get(rel_path="a/one.png").sha256
    assert Photo.objects.get(rel_path="broken.jpg").error
    assert Photo.objects.get(rel_path="web.webp").caption == "La mare"
    assert before == {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


def test_rescan_keeps_identity(settings):
    path = make_image(settings.IMPORT_ROOT / "x.jpg")
    importer.scan()
    photo = Photo.objects.get()
    path.rename(settings.IMPORT_ROOT / "renamed.jpg")
    importer.scan()
    moved = Photo.objects.get()
    assert (moved.pk, moved.rel_path) == (photo.pk, "renamed.jpg")
    (settings.IMPORT_ROOT / "renamed.jpg").unlink()
    importer.scan()
    assert Photo.objects.get().missing   # kept on record, never silently deleted


@pytest.mark.parametrize("path", ["../secret.jpg", "a/../../secret.jpg", "C:/Windows/win.ini", "/etc/passwd"])
def test_paths_cannot_leave_the_import_root(path):
    with pytest.raises(importer.UnsafePath):
        importer.safe_path(path)


def test_links_out_of_the_root_are_not_followed(settings, tmp_path):
    outside = tmp_path / "outside"
    make_image(outside / "private.jpg")
    link = settings.IMPORT_ROOT / "link"
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    else:
        os.symlink(outside, link)
    assert importer.scan()["found"] == 0
    with pytest.raises(importer.UnsafePath):
        importer.safe_path("link/private.jpg")
