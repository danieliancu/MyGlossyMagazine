from django import template
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from apps.rendering.optical import spacing

register = template.Library()


@register.simple_tag
def heading(tag, text, id=""):
    """A heading with its letters spaced by eye; read aloud and searched as one text."""
    text = "".join(text)          # a plain string: the font library takes no template strings
    letters = format_html_join("", '<span style="letter-spacing:{}em">{}</span>', ((f"{by:.4f}", c) for c, by in zip(text, spacing(text))))
    return format_html('<{0}{1} class="even" aria-label="{2}">{3}</{0}>', mark_safe(tag), format_html(' id="{}"', id) if id else "", text, letters)
