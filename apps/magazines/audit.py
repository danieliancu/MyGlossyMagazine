"""The layouts a collection's magazine can be made of, all of them, against the magazine's rules (apps/layouts/rules.py):
its own, and any it would borrow from its design. A page that is not the collection's own is told too, so that an older
page never stands in a collection on the rules without anyone knowing (Birthday, December 2026)."""
from django.conf import settings

from apps.layouts import registry, rules
from apps.layouts.schema import Template

from . import looks

SHARED = {"plate"}          # places every collection keeps the design's page for: one photograph, edge to edge, no words


def reachable(look):
    """{layout id: the places it may stand at} for a magazine of this collection, whatever its photographs and its size."""
    from .composer import for_look

    design = for_look(registry.get_design(looks.looks()[look]["design"]), look, strict=True)
    covers, found = looks.own_covers(look), {}
    for position in [*design.front, *sum(design.modules, []), *design.back]:
        ids = position.layouts
        if position.role == "cover":        # its own covers, always, where it has them (composer.compose)
            ids = covers or [i for i in ids if i not in looks.kept_covers()]
        for i in ids:
            found.setdefault(i, set()).add(position.role)
    for i in looks.own_layouts(look):       # dealt only when a photograph shows its subject (Wedding: the music)
        found.setdefault(i, set())
    return found


def audit(look):
    """{layout: [(element, rule, what is wrong)]}: the files in the collection's folder, by their names, then every other
    layout its magazines may take, by its id."""
    out, seen = {}, set()
    for path in sorted((settings.TEMPLATE_LIBRARY / "looks" / look / "layouts").glob("*.json")):
        template = Template.model_validate_json(path.read_text(encoding="utf-8"))
        seen.add(template.id)
        out[path.stem] = rules.audit(template, look)
    for i, roles in sorted(reachable(look).items()):
        if i not in seen:
            borrowed = [] if roles <= SHARED else [("page", "borrowed", f"an older page of the design, not the collection's own ({', '.join(sorted(roles))})")]
            out[i] = borrowed + rules.audit(registry.get_template(i), look)
    return out
