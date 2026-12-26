"""The eye of a text is gone (Leave it empty does its work): its marks come out of the pages, their history and the edits.
A text that was hidden keeps its words and shows again."""
from django.db import migrations


def _page(content, instance):
    content.pop("hidden", None)
    for element in (instance or {}).get("elements", []):
        element.pop("hidden", None)


def forwards(apps, schema_editor):
    Issue, Unit, Revision = (apps.get_model("magazines", name) for name in ("Issue", "Unit", "Revision"))
    for unit in Unit.objects.all().iterator():
        if "hidden" in unit.content or any("hidden" in e for e in (unit.instance or {}).get("elements", [])):
            _page(unit.content, unit.instance)
            unit.save(update_fields=["content", "instance"])
    for revision in Revision.objects.all().iterator():
        units = (revision.data or {}).get("units", [])
        edits = (revision.data or {}).get("issue", {}).get("edits") or {}
        if "hidden" in edits or any("hidden" in u.get("content", {}) for u in units):
            edits.pop("hidden", None)
            for u in units:
                _page(u.get("content", {}), u.get("instance"))
            revision.save(update_fields=["data"])
    for issue in Issue.objects.filter(edits__has_key="hidden").iterator():
        issue.edits.pop("hidden")
        issue.save(update_fields=["edits"])


class Migration(migrations.Migration):
    dependencies = [("magazines", "0020_issue_left_out")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
