"""The design `nord` became `editorial_classic`, and the user's words moved from the pages into Issue.edits."""
import uuid

from django.db import migrations

OLD, NEW = "nord", "editorial_classic"


def renamed(value):
    return NEW + value[len(OLD):] if value == OLD or value.startswith(OLD + "_") else value


def convert(units):
    """Rename the layouts in place and collect what the user wrote."""
    edits = {"texts": [], "photos": {}, "pins": []}
    for unit in units:
        content, instance = unit["content"], unit["instance"]
        content["template_id"] = renamed(content["template_id"])
        if instance:
            instance["template_id"] = renamed(instance["template_id"])
            instance["style_id"] = renamed(instance["style_id"])
        photos, applied = content.get("photos", {}), {}
        for slot in content.get("edited", []):
            if slot not in content["texts"] or slot == "masthead":
                continue
            if slot.startswith("caption_"):
                placed = photos.get(slot.removeprefix("caption_"))
                if placed:
                    edits["photos"][placed["asset_id"]] = {"caption": content["texts"].pop(slot)}
                continue
            applied[slot] = uuid.uuid4().hex
            main = photos.get("hero") or next(iter(photos.values()), None)
            edits["texts"].append({"id": applied[slot], "design": NEW, "role": content.get("role", ""), "slot": slot,
                                   "value": content["texts"][slot], "photo": main["asset_id"] if main else None})
        if "edited" in content:
            content["edited"], content["applied"] = sorted(applied), applied
    return edits


def forwards(apps, schema_editor):
    Issue, Unit, Revision = (apps.get_model("magazines", n) for n in ("Issue", "Unit", "Revision"))
    for issue in Issue.objects.filter(style_id=OLD):
        units = list(Unit.objects.filter(issue=issue))
        rows = [{"content": u.content, "instance": u.instance} for u in units]
        edits = convert(rows)
        Unit.objects.bulk_update(units, ["content"]) if units else None
        Unit.objects.bulk_update(units, ["instance"]) if units else None
        Issue.objects.filter(pk=issue.pk).update(style_id=NEW, edits=edits)      # keeps updated_at
        for revision in Revision.objects.filter(issue=issue):
            if revision.data["issue"].get("style_id") == OLD:
                revision.data["issue"]["style_id"] = NEW
                revision.data["issue"]["edits"] = convert(revision.data["units"])
                revision.save(update_fields=["data"])


class Migration(migrations.Migration):
    dependencies = [("magazines", "0003_issue_access_issue_copy_issue_edits_issue_origin_and_more")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
