import shutil

import numpy as np
import pytest
from PIL import Image

from apps.analysis.providers import SimulatedProvider
from apps.orders.printer import Simulated


@pytest.fixture(autouse=True)
def every_collection_can_be_begun(monkeypatch, request):
    """The pages of the other collections are tested too, though the site says of them Coming soon."""
    if "as_on_the_site" not in request.keywords:
        monkeypatch.setattr("apps.magazines.views.startable", lambda look, design: True)


@pytest.fixture(autouse=True)
def folders(settings, tmp_path):
    """Every test gets its own folders: the real photographs and output are never touched."""
    settings.ALLOWED_HOSTS = ["testserver", "admin.localhost", ".ngrok-free.dev"]
    for name in ("IMPORT_ROOT", "WORKING_DIR", "OUTPUT_DIR", "UPLOAD_ROOT", "ORDERS_DIR"):
        folder = tmp_path / name.lower()
        folder.mkdir()
        setattr(settings, name, folder)
    settings.AI = settings.AI | {"provider": "simulated", "api_key": "", "workers": 1}
    settings.LOCAL_FOLDERS = settings.SIMULATED_PAYMENTS = True
    settings.CHALLENGE_BITS = 6
    # nothing in .env may reach a real service from here
    settings.STRIPE = settings.STRIPE | {"key": "", "webhook_secret": "", "fee_percent": "", "fee_fixed_pence": None}
    settings.BOOKVAULT = settings.BOOKVAULT | {"key": "", "provider": "simulated", "webhook_secrets": []}
    settings.PRINT_LIVE, settings.RESEND_API_KEY, settings.EMAIL_READY, settings.PUBLIC_SITE_URL = False, "", False, ""
    settings.PRINT_VAT_PERCENT = settings.PRINT_COST_VAT_PERCENT = ""
    settings.PRINT_MIN_MARGIN_PENCE = None
    Simulated.problems, Simulated.down = [], ""
    SimulatedProvider.calls.clear()
    return tmp_path


def make_image(path, size=(1800, 1200), seed=0, **save):
    rng = np.random.default_rng(seed)
    coarse = Image.fromarray(rng.integers(30, 226, (9, 12, 3), dtype=np.uint8)).resize(size, Image.Resampling.BICUBIC)
    fine = Image.fromarray(rng.integers(0, 60, (size[1] // 4, size[0] // 4), dtype=np.uint8)).resize(size)
    image = Image.blend(coarse, Image.merge("RGB", [fine] * 3), 0.2)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, **save)
    return path


@pytest.fixture(scope="session")
def picture_files(tmp_path_factory):
    """Sixteen pictures, a third of them upright."""
    folder = tmp_path_factory.mktemp("pictures")
    for i in range(16):
        make_image(folder / f"img_{i:02d}.jpg", (1200, 800) if i % 3 else (900, 1200), seed=i)
    return folder


def work(looks=2):
    """What the worker does: look at the folders, then empty the queue."""
    from apps.jobs.runner import claim, run
    from apps.library.watcher import Watcher

    watcher, done = Watcher(), []
    for _ in range(looks):
        watcher.look()
    while job := claim():
        done.append(run(job, heartbeat=False))
    return done


@pytest.fixture
def issue(db, settings, picture_files):
    from apps.magazines.models import Issue

    shutil.copytree(picture_files, settings.IMPORT_ROOT / "Țărm")
    (job,) = work()
    assert job.status == "done", job.error
    return Issue.objects.get()
