"""The pictures of a look's own example magazine (Wedding), for the window that leafs through it on the first page."""
from django import template
from django.urls import reverse

from apps.layouts import registry

register = template.Library()


@register.simple_tag
def own_pages(design_id, look):
    """The addresses of a look's own example pages, cover first and each with the time it was drawn (so that a browser
    never shows one drawn before); "" when the look shows the design's example."""
    folder = registry.examples(design_id, look)
    if not folder or folder[0].parent.parent.name != look:      # looks/<look>/examples/
        return ""
    return " ".join(f"{reverse('example', args=[design_id, p.name])}?look={look}&v={p.stat().st_mtime_ns // 10**9}" for p in folder)
