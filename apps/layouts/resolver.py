"""Template + style pack + content -> Instance. All adaptive geometry happens here."""
import unicodedata
from dataclasses import dataclass, field

from apps.rendering.images import best_anchor
from apps.rendering.text import block_height, clean, fit, width_pt
from apps.rendering.units import mm

from .registry import get_style, get_template
from .schema import (Anchor, Content, ContentsRow, DrawnContents, DrawnGradient, DrawnImage, DrawnRect, DrawnRule,
                     DrawnText, Frame, Instance)


@dataclass(frozen=True)
class Facts:
    """What is known about a photograph that decides its crop."""
    width: int
    height: int
    focus: tuple = (0.5, 0.45)
    keep: tuple = ()               # (kind, x1, y1, x2, y2) in 0..1


@dataclass
class Setting:
    """Facts about the issue that a page needs but does not own."""
    style_id: str
    bleed_mm: float = 3
    title: str = ""
    contents: list = field(default_factory=list)   # [(title, page)]
    facts: dict = field(default_factory=dict)      # asset id -> Facts
    captions: dict = field(default_factory=dict)   # asset id -> words of the user
    suggested: dict = field(default_factory=dict)  # asset id -> caption proposed by the AI, left out when it does not fit


def _bleed(frame, edges, amount, flip=False):
    if flip:
        edges = [{"left": "right", "right": "left"}.get(edge, edge) for edge in edges]
    x, y, right, bottom = frame.x, frame.y, frame.right, frame.bottom
    x -= amount * ("left" in edges)
    y -= amount * ("top" in edges)
    right += amount * ("right" in edges)
    bottom += amount * ("bottom" in edges)
    return Frame(x=x, y=y, w=right - x, h=bottom - y)


def _accented(value):
    return any(c.isupper() and len(d := unicodedata.normalize("NFD", c)) > 1 and unicodedata.combining(d[1]) == 230
               for c in value)


def _proposed(slot, content, setting):
    if not slot.startswith("caption_") or slot in content.texts:
        return False
    photo = content.photos.get(slot.removeprefix("caption_"))
    return bool(photo) and photo.asset_id not in setting.captions


def text_for(element, content, setting, first_page):
    """A slot's own text, then automatic values, then the placeholder of the preview. Nothing is invented."""
    slot = element.slot
    if content.texts.get(slot) or slot in content.edited:
        return content.texts.get(slot, "")
    if slot.startswith("caption_"):
        photo = content.photos.get(slot.removeprefix("caption_"))
        if photo and photo.asset_id in setting.captions:
            return setting.captions[photo.asset_id]
        if element.own_only:
            return ""
        return setting.suggested.get(photo.asset_id) or content.placeholder.get(slot, "") if photo else ""
    if slot in ("folio", "folio_left"):
        return str(first_page)
    if slot == "folio_right":
        return str(first_page + 1)
    if slot == "running_title":
        return setting.title
    return content.placeholder.get(slot) or element.default_text


def resolve(content: Content, setting: Setting, first_page: int) -> Instance:
    template = get_template(content.template_id)
    style = get_style(setting.style_id)
    width = template.canvas_width
    mirrored = template.span == 1 and first_page % 2 == 0
    boxes, drawn, missing = {}, [], []

    texts = {e.slot: clean(text_for(e, content, setting, first_page)).strip() for e in template.texts}
    filled = {slot for slot, value in texts.items() if value} | set(content.photos)

    for e in template.elements:
        if e.shown_with and e.shown_with not in filled:
            continue
        frame = e.frame_mm
        flip = e.outer and mirrored
        if flip:
            frame = Frame(x=width - frame.right, y=frame.y, w=frame.w, h=frame.h)
        base = {"id": e.id, "overlaps": e.overlaps}

        link = getattr(e, "below", None)
        if link and link.id in boxes:
            # Keep the designed bottom edge and let the top follow the neighbour.
            top, bottom = boxes[link.id].bottom + link.gap_mm, frame.bottom
            frame = Frame(x=frame.x, y=top, w=frame.w, h=frame.h if e.type == "rule" else max(bottom - top, 1))
        link = getattr(e, "above", None)
        if link and link.id in boxes:
            bottom = boxes[link.id].y - link.gap_mm
            frame = Frame(x=frame.x, y=min(frame.y, bottom - 1), w=frame.w, h=max(bottom - frame.y, 1))

        if e.type == "image":
            placement = content.photos.get(e.slot)
            if placement is None and e.optional:
                continue
            crop = (placement and placement.crop) or e.crop_anchor
            if crop is None:
                facts = setting.facts.get(placement.asset_id) if placement else None
                crop = Anchor()
                if facts:
                    place = _bleed(frame, e.bleed_edges, setting.bleed_mm, flip)
                    x, y = best_anchor(facts.width, facts.height, place.w / place.h, facts.focus,
                                       facts.keep if e.crop.protect else (), placement.zoom)
                    crop = Anchor(x=min(max(x, 0), 1), y=min(max(y, 0), 1))
            drawn.append(DrawnImage(
                type="image", slot=e.slot, asset_id=placement.asset_id if placement else None, fit=e.fit,
                crop=crop, zoom=placement.zoom if placement else 1,
                frame_mm=_bleed(frame, e.bleed_edges, setting.bleed_mm, flip), **base))
            continue

        if e.type == "text":
            spec = style.text_styles[e.style]
            value = texts[e.slot]
            if not value:
                if not e.optional and e.slot not in content.edited:     # removing a text is the user's right
                    missing.append(e.slot)
                # Absent text takes no room, so whatever follows closes up.
                boxes[e.id] = Frame(x=frame.x, y=max(frame.bottom if e.valign == "bottom" else frame.y, -50),
                                    w=frame.w, h=0.001)
                previous = e.below or e.above
                if previous and previous.id in boxes:
                    boxes[e.id] = boxes[previous.id]
                continue
            if spec.uppercase:
                value = value.upper()
            align = e.align or spec.align
            if flip:
                align = {"left": "right", "right": "left"}.get(align, align)
            sizes = e.size_pt or spec.size_pt
            # Display type sits tight to its cap height, unless a capital carries an accent.
            ascent = 0.95 if _accented(value) else spec.ascent
            options = dict(ascent=ascent, descent=spec.descent, columns=e.columns, gap_mm=e.column_gap_mm, max_lines=e.max_lines)
            size, layout = fit(value, spec.font, sizes, spec.leading, spec.tracking, frame.w, frame.h, **options)
            if not layout.fits and _proposed(e.slot, content, setting):
                boxes[e.id] = Frame(x=frame.x, y=frame.y, w=frame.w, h=0.001)
                continue
            if layout.fits:  # shrink to the real text, so checks and neighbours see true geometry
                height = min(layout.height_mm + 0.02, frame.h)
                y = frame.bottom - height if e.valign == "bottom" else frame.y
                frame = Frame(x=frame.x, y=y, w=frame.w, h=height)
            drawn.append(DrawnText(
                type="text", slot=e.slot, text=value, font=spec.font, size_pt=size, leading_pt=size * spec.leading,
                tracking=spec.tracking, color=style.colour(e.color or spec.color), align=align, valign=e.valign,
                overflow=not layout.fits, frame_mm=frame,
                columns=e.columns, column_gap_mm=e.column_gap_mm, max_lines=e.max_lines, ascent=ascent,
                descent=spec.descent, **base))
            boxes[e.id] = frame
        elif e.type == "contents":
            spec = style.text_styles[e.style]
            rows = [ContentsRow(title=clean(t).strip(), page=p) for t, p in setting.contents]
            row = min(e.row_mm, frame.h / max(len(rows), 1))
            size = min(spec.size_pt[1], row * 2.1)
            number = mm(width_pt("000", spec.font, size)) + 6
            while size > spec.size_pt[0] and any(
                    mm(width_pt(r.title, spec.font, size)) > frame.w - number for r in rows):
                size -= 0.5
            overflow = any(mm(width_pt(r.title, spec.font, size)) > frame.w - number for r in rows)
            overflow = overflow or block_height(1, size, size) > row + 0.5
            drawn.append(DrawnContents(
                type="contents", rows=rows, font=spec.font, size_pt=size, row_mm=row, color=style.colour(e.color),
                rule_color=style.colour(e.rule_color), overflow=overflow, frame_mm=frame, **base))
        elif e.type == "rect":
            drawn.append(DrawnRect(type="rect", color=style.colour(e.color), opacity=e.opacity,
                                   frame_mm=_bleed(frame, e.bleed_edges, setting.bleed_mm, flip), **base))
        elif e.type == "gradient":
            drawn.append(DrawnGradient(
                type="gradient", color=style.colour(e.color),
                top_opacity=e.top_opacity, bottom_opacity=e.bottom_opacity,
                frame_mm=_bleed(frame, e.bleed_edges, setting.bleed_mm), **base))
        elif e.type == "rule":
            boxes[e.id] = frame
            drawn.append(DrawnRule(type="rule", color=style.colour(e.color), frame_mm=frame, **base))

    return Instance(
        template_id=template.id, template_version=template.version, style_id=style.id, kind=template.kind,
        trim_mm=template.trim_mm, bleed_mm=setting.bleed_mm, safe_margin_mm=template.safe_margin_mm,
        gutter_mm=template.gutter_mm, background=style.colour(template.background),
        missing_text=missing, elements=drawn)
