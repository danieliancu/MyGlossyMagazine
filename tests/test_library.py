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
    with Image.open(importer.working_copy(turned.pk)) as copy:
        assert copy.size == (600, 900) and copy.format == "WEBP"         # never enlarged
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


@pytest.mark.parametrize("path", ["../secret.jpg", "a/../../secret.jpg", "C:/Windows/win.ini", "/etc/passwd", "C:secret.jpg", "..\\secret.jpg",
                                  "a\\..\\..\\secret.jpg", "C:\\Windows\\win.ini", "\\\\server\\share\\a.jpg", "\\a.jpg", "//server/share/a.jpg"])
def test_paths_cannot_leave_the_import_root(path, monkeypatch):
    """Refused by the rules of Windows and of Linux, before the disk is asked."""
    monkeypatch.setattr(importer.Path, "resolve", lambda self, *a: pytest.fail("looked at the disk"))
    with pytest.raises(importer.UnsafePath):
        importer.safe_path(path)


def test_ordinary_paths_are_accepted(settings):
    assert importer.safe_path("a/b..c/poză 1.jpg") == settings.IMPORT_ROOT.resolve() / "a" / "b..c" / "poză 1.jpg"


def test_working_copies_are_webp_of_at_most_2000_pixels_and_print_reads_the_original(settings):
    from apps.rendering.images import LibrarySource, load_assets

    make_image(settings.IMPORT_ROOT / "big.jpg", (3600, 2400))
    importer.scan()
    photo = Photo.objects.get()
    copy = importer.derived_path(photo.pk, "proxy")
    with Image.open(copy) as image, Image.open(importer.derived_path(photo.pk, "thumb")) as small:
        assert (image.format, image.size, small.format, max(small.size)) == ("WEBP", (2000, 1333), "JPEG", 480)
    asset = load_assets([str(photo.pk)])[str(photo.pk)]
    assert LibrarySource("proxy").open(asset).size == (2000, 1333) and LibrarySource("source").open(asset).size == (3600, 2400)
    copy.with_suffix(".jpg").write_bytes(b"older")
    make_image(settings.IMPORT_ROOT / "big.jpg", (3000, 2400), seed=5)          # changed: the older copy goes
    importer.scan()
    assert not copy.with_suffix(".jpg").exists() and Image.open(copy).size == (2000, 1600)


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
