"""The browser icon: a C in a circle, in the colours of the site. Makes static/icon.svg, icon-96.png and icon-180.png.

Run inside Docker: docker exec myglossymagazine-web-1 python tools/icon.py
"""
import base64
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

STATIC = Path(__file__).resolve().parent.parent / "static"
CREAM, INK = "#ecdfc6", "#1c2a33"
BIG = 1024                     # drawn large, then made small, so its edges are smooth


def drawn(size):
    picture = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 0))
    draw = ImageDraw.Draw(picture)
    draw.ellipse((0, 0, BIG - 1, BIG - 1), fill=CREAM)
    face = ImageFont.truetype(str(STATIC / "fonts" / "bodonimoda" / "BodoniModa.ttf"), round(BIG * .80))
    face.set_variation_by_axes([28, 500])
    left, top, right, bottom = draw.textbbox((0, 0), "C", font=face)
    draw.text(((BIG - (right - left)) / 2 - left, (BIG - (bottom - top)) / 2 - top), "C", font=face, fill=INK)
    return picture.resize((size, size), Image.LANCZOS)


def png(size):
    out = io.BytesIO()
    drawn(size).save(out, "PNG", optimize=True)
    return out.getvalue()


if __name__ == "__main__":
    for size in (96, 180):
        (STATIC / f"icon-{size}.png").write_bytes(png(size))
    inside = base64.b64encode(png(256)).decode()
    (STATIC / "icon.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><image width="100" height="100" '
                                     f'href="data:image/png;base64,{inside}"/></svg>\n', encoding="utf-8")
    print("icons written")
