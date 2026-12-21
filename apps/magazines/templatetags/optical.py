from django import template
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from apps.rendering.optical import spacing

register = template.Library()


def _letters(text, font="BodoniModa", weight=500, tracking=0.0, upper=False):
    """Every letter in its own span, with the space after it measured by eye (apps/rendering/optical.py)."""
    text = "".join(text)          # a plain string: the font library takes no template strings
    changes = spacing(text.upper() if upper else text, weight, font, tracking)
    return format_html_join("", '<span style="letter-spacing:{}em">{}</span>', ((f"{by + tracking:.4f}", c) for c, by in zip(text, changes)))


@register.simple_tag
def heading(tag, text, id=""):
    """A heading with its letters spaced by eye; read aloud and searched as one text."""
    text = "".join(text)
    return format_html('<{0}{1} class="even" aria-label="{2}">{3}</{0}>', mark_safe(tag), format_html(' id="{}"', id) if id else "", text, _letters(text))


@register.simple_tag
def spaced(tag, text, font, weight=500, tracking=0.0):
    """Words inside a line, in another font, spaced by eye like a heading. The page shows them in capitals (text-transform),
    so they are measured in capitals. `tracking`, in em, is what the page adds to every letter."""
    text = "".join(text)
    return format_html('<{0} class="even">{1}</{0}>', mark_safe(tag), _letters(text, font, weight, tracking, upper=True))
