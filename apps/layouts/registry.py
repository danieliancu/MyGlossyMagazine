"""Loads the magazine designs from JSON: editorial_templates/<design>/{design,style}.json and layouts/*.json."""
import time

from django.conf import settings
from pydantic import ValidationError

from apps.rendering.text import font_files

from .schema import Design, StylePack, Template

MAX_TEMPLATE_BYTES = 200_000


class TemplateError(ValueError):
    pass


def _signature(pattern):
    return tuple((str(p), p.stat().st_mtime_ns) for p in sorted(settings.TEMPLATE_LIBRARY.glob(pattern)))


_cache = {}


def _load(kind, pattern, parse):
    """Parsed files, read again when one changes. The folder is looked at once a second at most."""
    cached = _cache.get(kind)
    if cached and time.monotonic() - cached[2] < 1:
        return cached[1]
    signature = _signature(pattern)
    if cached and cached[0] == signature:
        _cache[kind] = (*cached[:2], time.monotonic())
        return cached[1]
    found = {}
    for path, _ in signature:
        with open(path, encoding="utf-8") as handle:
            item = parse(handle.read())
        if item.id in found:
            raise TemplateError(f"Duplicate id {item.id} in {path}")
        found[item.id] = item
    _cache[kind] = (signature, found, time.monotonic())
    return found


def readable(error: ValidationError):
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'template'}: {e['msg']}" for e in error.errors()[:8])


def parse_template(raw):
    if len(raw.encode() if isinstance(raw, str) else raw) > MAX_TEMPLATE_BYTES:
        raise TemplateError("The file is too large to be a template.")
    try:
        template = Template.model_validate_json(raw)
    except ValidationError as exc:
        raise TemplateError(readable(exc)) from exc
    known = set.intersection(*(set(s.text_styles) for s in styles().values()))
    for element in template.elements:
        style = getattr(element, "style", None)
        if style and style not in known:
            raise TemplateError(f"{element.id}: unknown text style {style}")
    return template


def parse_style(raw):
    pack = StylePack.model_validate_json(raw)
    for name, style in pack.text_styles.items():
        if style.font not in font_files():
            raise TemplateError(f"{pack.id}.{name}: font {style.font} is not installed")
    return pack


def parse_design(raw):
    design = Design.model_validate_json(raw)
    get_style(design.id)
    for position in design.front + sum(design.modules, []) + design.back:
        counts = [get_template(i).photo_slots for i in position.layouts]
        if {get_template(i).photo_slots for i in position.layouts if not get_template(i).needs} != set(counts):
            raise TemplateError(f"{design.id}.{position.role}: every number of photographs needs a layout without required text")
        if position.photos not in counts:
            raise TemplateError(f"{design.id}.{position.role}: no layout holds {position.photos} photographs")
        if len({get_template(i).span for i in position.layouts}) > 1:
            raise TemplateError(f"{design.id}.{position.role}: layouts differ in their number of pages")
    for part in [design.front + design.back, *design.modules]:
        if sum(get_template(p.layouts[0]).span for p in part) % 4:
            raise TemplateError(f"{design.id}: pages must come in fours")
    if any(sum(get_template(p.layouts[0]).span for p in module) != 4 for module in design.modules):
        raise TemplateError(f"{design.id}: every module must have exactly four pages")
    return design


def styles():
    return _load("styles", "*/style.json", parse_style)


def templates():
    return _load("templates", "*/layouts/*.json", parse_template)


def designs():
    return _load("designs", "*/design.json", parse_design)


def examples(design_id):
    """Pictures of a finished magazine in this design: editorial_templates/<design>/examples/*.jpg, cover first."""
    return sorted((settings.TEMPLATE_LIBRARY / design_id / "examples").glob("*.jpg")) if design_id in designs() else []


def position_of(design, role):
    """The place in the running order behind a role such as `more3_story`."""
    if role.startswith("more"):
        number, _, role = role.removeprefix("more").partition("_")
        group = design.modules[(int(number) - 1) % len(design.modules)]
    else:
        group = design.front + design.back
    return next((p for p in group if p.role == role), None)


def get_template(template_id):
    try:
        return templates()[template_id]
    except KeyError:
        raise TemplateError(f"Template {template_id} does not exist") from None


def get_style(style_id):
    try:
        return styles()[style_id]
    except KeyError:
        raise TemplateError(f"Style pack {style_id} does not exist") from None


def get_design(design_id):
    try:
        return designs()[design_id]
    except KeyError:
        raise TemplateError(f"Design {design_id} does not exist") from None
