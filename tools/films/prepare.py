"""Makes the example magazine that is filmed, in the box of make.py, with the words and places of magazine.json."""
import json
import os
import sys
import uuid
from pathlib import Path

HERE, BOX = Path(__file__).resolve().parent, Path(sys.argv[1]).resolve()
sys.path.insert(0, str(HERE.parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import Client  # noqa: E402
from PIL import Image  # noqa: E402

from apps.jobs.runner import claim, run  # noqa: E402
from apps.magazines.models import Issue  # noqa: E402

for place in (settings.DATABASES["default"]["NAME"], settings.UPLOAD_ROOT):
    if not Path(place).resolve().is_relative_to(BOX):
        sys.exit("This is not the box of make.py. Nothing was changed.")
if settings.AI["provider"] != "simulated":
    sys.exit("The AI is not simulated. Nothing was changed.")
settings.ALLOWED_HOSTS.append("testserver")
settings.CHALLENGE_BITS = 0

plan = json.loads((HERE / "magazine.json").read_text("utf-8"))
design, client, photos = plan["design"], Client(), {}
OWN = "wedding"                                      # a collection that is open, and its design
pk = client.post("/new/create/", {"title": plan["title"], "design": OWN, "look": OWN, "product": "standard", "story": "1", "occasion": "A trip"}).json()["id"]
Issue.objects.filter(pk=pk).update(style_id=design, look="")      # the magazine of these films is on a starter, which nobody can choose on the site
for file in sorted((HERE / "photos").glob("*.webp")):
    reply = client.post(f"/magazine/{pk}/upload/", {"photo": SimpleUploadedFile(file.name, file.read_bytes(), "image/webp"), "text": plan["captions"][file.stem]})
    if reply.status_code != 201:
        sys.exit(f"{file.name} was refused: {reply.content.decode()}")
    photos[file.stem] = reply.json()["id"]
issue = Issue.objects.get(pk=pk)
issue.edits = issue.edits | {
    "pins": [{"design": design, "role": role, "slot": slot, "asset": photos[name]} for role, slot, name in plan["photos"]],
    "texts": [{"id": uuid.uuid4().hex, "design": design, "role": role, "slot": slot, "value": words, "photo": None} for role, slot, words in plan["texts"]]}
issue.save(update_fields=["edits"])
client.post(f"/magazine/{pk}/build/")
while job := claim():
    if (done := run(job, heartbeat=False)).status != "done":
        sys.exit(f"The example magazine could not be made: {done.error}")

# a Wedding magazine, for the one film that needs a look with pages of its own (Choose another layout): free Pexels photos
# (tools/films/wedding) and the words of magazine.json, no story (the AI here is simulated, and its words would not read well)
wedding = client.post("/new/create/", {"title": "Ana & Dan", "design": OWN, "look": OWN, "product": "standard", "story": "0"}).json()["id"]
day = plan["wedding"]
for file in sorted((HERE / "wedding").glob("*.webp")):
    reply = client.post(f"/magazine/{wedding}/upload/", {"photo": SimpleUploadedFile(file.name, file.read_bytes(), "image/webp"), "text": day["captions"].get(file.stem, "")})
    if reply.status_code != 201:
        sys.exit(f"{file.name} was refused: {reply.content.decode()}")
issue = Issue.objects.get(pk=wedding)                # its words, as the owner's: every page reads as a real wedding, in any layout
issue.edits = issue.edits | {"texts": [{"id": uuid.uuid4().hex, "design": OWN, "role": role, "slot": slot, "value": words, "photo": None}
                                       for role, slot, words in day["texts"]]}
issue.save(update_fields=["edits"])
client.post(f"/magazine/{wedding}/build/")
while job := claim():
    if (done := run(job, heartbeat=False)).status != "done":
        sys.exit(f"The Wedding magazine could not be made: {done.error}")
# the standfirsts typed once the pages are there, as the owner would: they stay when another layout is chosen
from apps.layouts import registry  # noqa: E402
from apps.layouts.schema import Content  # noqa: E402

standfirsts = {role: words for role, slot, words in day["texts"] if slot == "standfirst"}
for unit in Issue.objects.get(pk=wedding).units.all():
    content = Content.model_validate(unit.content)
    if (words := standfirsts.get(content.role)) and "standfirst" in registry.get_template(content.template_id).text_slots:
        client.post(f"/magazine/{wedding}/text/{unit.pk}/", {"slot": "standfirst", "value": words})

# the three photos that are added later in a film, cut out of pictures of the site
static = settings.BASE_DIR / "static"
(BOX / "added").mkdir()
for name, source, box in (("harbour", "covers/starter_classic/blank/luxury.webp", (0, 65, 720, 815)), ("cliff", "landscape-travel.webp", (0, 0, 1400, 900)),
                          ("window", "covers/starter_classic/blank/travel.webp", (0, 65, 720, 820))):
    picture = Image.open(static / source).convert("RGB").crop(box)
    k = max(1, 1900 / max(picture.size))
    picture.resize((round(picture.width * k), round(picture.height * k)), Image.Resampling.LANCZOS).save(BOX / "added" / f"{name}.jpg", quality=92)

cookie = settings.SESSION_COOKIE_NAME
(BOX / "magazine.json").write_text(json.dumps({"pk": pk, "wedding": wedding, "cookie": cookie, "value": client.cookies[cookie].value, "dock": photos["14_1051"]}), "utf-8")
