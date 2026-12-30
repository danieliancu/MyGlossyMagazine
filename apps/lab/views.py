"""The layout lab at admin.<domain>/lab/, for staff only (docs/laborator-layout.md)."""
import json

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.http import FileResponse, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.layouts import registry
from apps.magazines import looks
from apps.rendering.text import font_files

from . import detect, drafting, ruled
from .drafting import LabError


def _refused(exc, status=400):
    return JsonResponse({"error": str(exc)}, status=status)


def _missing(what):
    """A plain answer: the site's page for a missing address names addresses the admin's host does not have."""
    return _refused(what, 404)


def _spec(request):
    try:
        spec = json.loads(request.body)
    except ValueError as exc:
        raise LabError("The lab sent something that is not JSON.") from exc
    if not isinstance(spec, dict) or not isinstance(spec.get("boxes"), list):
        raise LabError("The lab sent no boxes.")
    return spec


@staff_member_required
@require_GET
def page(request):
    # Drawn without the site's context processors: they name addresses the admin's host does not have.
    files = [settings.BASE_DIR / "static" / "lab" / name for name in ("lab.js", "indesign.js", "lab.css")]
    version = max(int(f.stat().st_mtime) for f in files)          # a changed lab is loaded at once, not from the cache
    return HttpResponse(render_to_string("lab/index.html", {"csrf": get_token(request), "version": version}))


def _positions(design):
    found = []
    for part, group in (("front", design.front), *((f"module {n + 1}", m) for n, m in enumerate(design.modules)), ("back", design.back)):
        for p in group:
            kinds = {registry.get_template(i).kind for i in p.layouts}
            found.append({"role": p.role, "part": part, "photos": p.photos, "kind": sorted(kinds)[0],
                          "counts": sorted({registry.get_template(i).photo_slots for i in p.layouts}),
                          "layouts": p.layouts})
    return found


@staff_member_required
@require_GET
def designs(request):
    """What the lab chooses from: the collections and their design, the positions of each design, its text styles and
    colours, the layouts and drafts that can be opened and the examples on this computer."""
    collections = [{"slug": page["slug"], "name": page["name"], "design": page["design"], "rules": ruled.on_rules(page["slug"]),
                    "accent": looks.accent(page["slug"]), "masthead": (page.get("masthead") or {}).get("font", ""),
                    "step_mm": ruled.step_mm(page["slug"])}
                   for page in looks.looks().values() if page.get("design")]
    out = {}
    for design_id, design in registry.designs().items():
        style = registry.get_style(design_id)
        out[design_id] = {
            "name": design.name, "grid": design.grid.model_dump(), "styles": sorted(style.text_styles),
            "fonts": {n: t.font for n, t in style.text_styles.items()},
            "sizes": {n: [t.size_pt[1], t.leading] for n, t in style.text_styles.items()},
            "faces": sorted(f for f in font_files() if f.split("-")[0] in
                            {style.text_styles[n].font.split("-")[0] for n in style.text_styles if n in detect.DISPLAY}),
            "colours": dict(style.palette),
            "positions": _positions(design),
            "layouts": sorted(i for i in registry.templates() if i.startswith(design_id + "_")),
            "art": sorted(p.name for p in (settings.TEMPLATE_LIBRARY / design_id / "art").glob("*.png")),
        }
    return JsonResponse({"collections": collections, "designs": out, "drafts": drafting.drafts(), "examples": drafting.examples(),
                         "rules": ruled.rules_now(), "fonts": sorted(font_files()), "roles": ruled.ROLE_NAMES})


@staff_member_required
@require_GET
def example(request, look, name):
    try:
        return FileResponse(open(drafting.example_path(look, name), "rb"))
    except LabError as exc:
        return _missing(exc)


@staff_member_required
@require_POST
def upload(request, look):
    picture = request.FILES.get("picture")
    if not picture:
        return _refused("Choose a picture of the page.")
    try:
        return JsonResponse({"name": drafting.keep_example(look, picture)})
    except (LabError, OSError) as exc:
        return _refused(exc)


@staff_member_required
@require_GET
def layout(request, template_id):
    """The boxes of a layout of the library."""
    path = drafting.layout_file(template_id)
    if not path:
        return _missing("No such layout.")
    raw = json.loads(path.read_text("utf-8"))
    return JsonResponse({"kind": raw["kind"], "name": template_id.split("_", 2)[-1] if template_id.count("_") >= 2 else template_id,
                         "boxes": drafting.boxes_from(raw)})


@staff_member_required
@require_GET
def draft(request, design, name):
    try:
        return JsonResponse(drafting.open_draft(design, name))
    except LabError as exc:
        return _missing(exc)


@staff_member_required
@require_POST
def propose(request, look, name):
    """A first draft of the boxes, measured on the example."""
    kind = request.GET.get("kind", "spread")
    try:
        path = drafting.example_path(look, name)
        design = (looks.looks().get(look) or {}).get("design")
        kind = "spread" if kind == "spread" else "single_page"
        return JsonResponse({"boxes": ruled.snap(detect.propose(path, kind, design), kind, look)})
    except LabError as exc:
        return _refused(exc)


@staff_member_required
@require_POST
def align(request):
    """The boxes as drawn, aligned: by the lab's button, and before a preview or a save while lipire is on."""
    try:
        spec = _spec(request)
        design = (looks.looks().get(spec.get("look", "")) or {}).get("design") or spec.get("design")
        kind = "spread" if spec.get("kind") == "spread" else "single_page"
        return JsonResponse({"boxes": ruled.snap(detect.align(spec["boxes"], kind, design), kind, spec.get("look", ""))})
    except LabError as exc:
        return _refused(exc)


@staff_member_required
@require_POST
def preview(request):
    try:
        spec = _spec(request)
        return JsonResponse(drafting.preview(spec, spec.get("look", "")))
    except LabError as exc:
        return _refused(exc)


@staff_member_required
@require_POST
def save(request):
    try:
        path = drafting.save(_spec(request))
    except LabError as exc:
        return _refused(exc)
    return JsonResponse({"saved": "/".join(path.parts[-4:])})


# --- the rules (the lab's second edition) -----------------------------------------------------------------------------

def _body(request):
    try:
        data = json.loads(request.body)
    except ValueError as exc:
        raise LabError("The lab sent something that is not JSON.") from exc
    if not isinstance(data, dict):
        raise LabError("The lab sent no settings.")
    return data


@staff_member_required
@require_http_methods(["GET", "POST"])
def general(request):
    """The rules every collection keeps (editorial_templates/rules.json): read, or saved with what the collections' layouts
    then do against them."""
    if request.method == "POST":
        try:
            return JsonResponse({"audit": ruled.save_rules(_body(request)), **ruled.rules_now()})
        except LabError as exc:
            return _refused(exc)
    return JsonResponse(ruled.rules_now())


@staff_member_required
@require_http_methods(["GET", "POST"])
def collection(request, look):
    """A collection's own type (editorial_templates/looks/<look>/typography.json): read (Wedding's as the start of a new one),
    or saved with what its layouts then do against the rules."""
    if look not in looks.looks():
        return _missing("No such collection.")
    try:
        if request.method == "POST":
            return JsonResponse({"audit": ruled.save_typography(look, _body(request)), **ruled.typography_now(look)})
        return JsonResponse(ruled.typography_now(look))
    except LabError as exc:
        return _refused(exc)


@staff_member_required
@require_GET
def audit(request, look):
    if look not in looks.looks():
        return _missing("No such collection.")
    return JsonResponse({"audit": ruled.audit(look) if ruled.on_rules(look) else {}})


@staff_member_required
@require_POST
def specimen(request, look):
    try:
        return JsonResponse(ruled.specimen(look, _body(request) if request.body else None))
    except LabError as exc:
        return _refused(exc)
