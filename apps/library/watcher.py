"""Notices new or changed folders of photographs, so that nobody has to press anything."""
import hashlib

from django.conf import settings

from .importer import SUPPORTED, walk


def magazine_folders():
    """Every folder directly under the import root is one magazine. Names starting with _ or . are ignored."""
    root = settings.IMPORT_ROOT.resolve()
    return [p for p in sorted(root.iterdir(), key=lambda p: p.name.lower())
            if p.is_dir() and p.name[0] not in "._" and not (p.is_symlink() or p.is_junction())]


def loose_photos():
    return sum(p.is_file() and p.suffix.lower() in SUPPORTED for p in settings.IMPORT_ROOT.iterdir())


def signature(folder):
    """Changes when a photograph or a captions file is added, removed or replaced. Empty when there are none."""
    rows, photos = [], 0
    for path in walk(folder):
        picture = path.suffix.lower() in SUPPORTED
        if picture or path.name.lower() == "captions.json":
            try:
                stat = path.stat()
            except OSError:
                return None     # being written or removed at this moment
            rows.append(f"{path.relative_to(folder).as_posix()}|{stat.st_size}|{stat.st_mtime_ns}")
            photos += picture
    return hashlib.sha256("\n".join(sorted(rows)).encode()).hexdigest() if photos else ""


class Watcher:
    def __init__(self):
        self.seen = {}

    def look(self):
        """Queue a magazine for each folder that differs from its last version and has stopped changing."""
        from apps.jobs.runner import enqueue
        from apps.magazines.models import TITLE_LENGTH, Issue

        if not settings.LOCAL_FOLDERS:
            return
        folders = magazine_folders()
        names = {f.name for f in folders}
        issues = {i.folder: i for i in Issue.objects.filter(origin="folder").order_by("created_at")}
        for folder in folders:
            now = signature(folder)
            settled = now and self.seen.get(folder.name) == now
            self.seen[folder.name] = now
            issue = issues.get(folder.name)
            if not settled or (issue and issue.signature == now):
                continue
            if issue is None:
                # A renamed folder keeps its magazine, with the words already written in it.
                issue = next((i for i in issues.values() if i.folder not in names and i.signature == now), None)
                if issue:
                    issue.folder = folder.name
                    issue.save(update_fields=["folder"])
                else:
                    title = " ".join(folder.name.replace("_", " ").replace("-", " ").split())
                    if len(title) > TITLE_LENGTH:      # whole words, when the first one is not too long by itself
                        title = title[:TITLE_LENGTH + 1].rpartition(" ")[0] or title[:TITLE_LENGTH]
                    issue = Issue.objects.create(folder=folder.name, title=title)
            if issue.hidden:                        # something new in it: back on the first page
                Issue.objects.filter(pk=issue.pk).update(hidden=False)
            enqueue("build", issue, signature=now)
