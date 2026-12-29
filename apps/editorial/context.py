"""The Editorial Context Builder: the instructions every role of the newsroom gets from the editorial guides, chosen for
the magazine (its language, its collection, its voice) and kept to the room the prompts had before.

    global guide + the collection's (or none) + the language's (or none) + the voice + the rules of the role

The facts come first whatever a guide says: the sources, the owner's words and the room of a place are the code's
(apps/analysis/writer.py) and stand above these rules in every prompt."""
import hashlib
from dataclasses import dataclass
from functools import lru_cache

from django.conf import settings

from . import guides as library

PRECEDENCE = ("Where two rules below seem to disagree, the more particular wins: the kind of magazine, then the language, "
              "then the general rules; none goes before the facts in the data, the owner's words or the room of a place.")
KINDS_HEAD = 'Every place has a "kind" that names its role on the page. Write each role as such:'


@dataclass(frozen=True)
class Context:
    editor: str         # the editor's rules: global, the collection's and the language's, for this role
    tone: str           # the voice
    kinds: str          # how each kind of text is written ("" for a role that writes none)
    version: str        # editorial_guides/VERSION
    digest: str         # sha256 of all three, as they are sent
    rule_ids: tuple

    @property
    def text(self):
        return "\n".join(part for part in (self.editor, self.tone, self.kinds) if part)


def enabled():
    return bool(settings.AI.get("editorial_context"))


def _rendered(rule, lean, examples=True):
    text = rule.short if lean and rule.short is not None else rule.text
    if not text:
        return ""
    if examples and rule.bad:
        text += " " + " ".join(f'Not "{b}", but "{g}".' for b, g in zip(rule.bad, rule.good))
    elif examples and rule.good:
        text += " For example: " + "; ".join(f'"{g}"' for g in rule.good) + "."
    return text


def build(role, language="en", look="", voice="editorial", limit=None, lean=None):
    lean = settings.AI.get("lean") if lean is None else lean
    found = library.load()
    return _build(found.digest, role, language or "en", look or "", voice if voice in library.VOICES else "editorial", limit, bool(lean))


@lru_cache(maxsize=512)
def _build(_digest, role, language, look, voice, limit, lean):
    found = library.load()
    mine = lambda rule: role in rule.applies_to and (not rule.voices or voice in rule.voices)
    general = [r for r in found.global_.rules if mine(r) and r.id.split(".")[1] not in ("voice", "kind")]
    voiced = [r for r in found.global_.rules if mine(r) and r.id.split(".")[1] == "voice"]
    kinds = [r for r in found.global_.rules if mine(r) and r.id.split(".")[1] == "kind"]
    collection = found.collections.get(look)
    language_guide = found.languages.get(language)
    own = [r for r in collection.rules if mine(r)] if collection else []
    spoken = [r for r in language_guide.rules if mine(r)] if language_guide else []

    def editor(examples):
        """examples: which levels keep theirs ("global", "language", "collection")."""
        parts = [PRECEDENCE] if general and (own or spoken) else []      # nothing to weigh without general rules
        parts += [t for r in general if (t := _rendered(r, lean, "global" in examples))]
        if own:
            parts.append(f"For a {collection.title} magazine: " + " ".join(t for r in own if (t := _rendered(r, lean, "collection" in examples))))
        if spoken:
            parts.append(f"Writing in {language_guide.title}: " + " ".join(t for r in spoken if (t := _rendered(r, lean, "language" in examples))))
        return "\n".join(parts)

    tone = " ".join(t for r in voiced if (t := _rendered(r, lean)))
    kinds_text = "\n".join([KINDS_HEAD, *(t for r in kinds if (t := _rendered(r, lean)))]) if kinds else ""
    # Over the room: the examples go first where they matter least (the general rules', then the language's, then the
    # collection's); the rules themselves always stay, and a guide too long for its room fails its test.
    for keep in (("global", "language", "collection"), ("language", "collection"), ("collection",), ()):
        text = editor(keep)
        if limit is None or len(text) + len(tone) + len(kinds_text) + 2 <= limit:     # with the line breaks between them
            break
    ids = tuple(r.id for r in [*general, *own, *spoken, *voiced, *kinds])
    digest = hashlib.sha256("\x1e".join((text, tone, kinds_text)).encode()).hexdigest()
    return Context(text, tone, kinds_text, found.version, digest, ids)


# --- the edition a magazine is written with ----------------------------------------------------------------------------

def legacy_key():
    from apps.analysis import writer
    return f"v{writer.PROMPT_VERSION}"


def flags():
    return {k: bool(settings.AI.get(k)) for k in ("editorial_context", "lean", "native_examples", "line_edit")}


def current(issue):
    """The edition the prompts have now for this magazine: {"key", "version", "digest", "flags", "pinned"}. With the guides
    the key names their version and the digest of the four prompts this magazine's roles are sent; without, the prompts'
    version."""
    if not enabled():
        return {"key": legacy_key(), "version": legacy_key(), "digest": "", "flags": flags(), "pinned": False}
    from apps.analysis import writer
    sent = [prompt(issue.voice, issue.language, issue.look)
            for prompt in (writer.plan_prompt, writer.write_prompt, writer.rewrite_prompt, writer.line_edit_prompt)]   # as they go out
    digest, version = hashlib.sha256("\x1e".join(sent).encode()).hexdigest(), library.load().version
    return {"key": f"ctx-{version}-{digest[:12]}", "version": version, "digest": digest, "flags": flags(), "pinned": True}


def kept(issue):
    """The edition this magazine's texts are kept under: the one it was pinned to, else the prompts' version (a magazine
    written before the guides keeps its words until it is written again on purpose)."""
    record = (issue.newsroom or {}).get("edition") or {}
    return record.get("key") if record.get("pinned") and record.get("key") else legacy_key()


def chosen(issue, again=False):
    """(the key its texts are written under in this run, the record to keep in issue.newsroom["edition"]).
    A new edition is taken only when it is asked for: the magazine written again (again) or for the first time. A guide
    published meanwhile never writes a magazine again by itself."""
    now = current(issue)
    record = (issue.newsroom or {}).get("edition") or {}
    if now["pinned"] and (again or not issue.copy):
        return now["key"], now
    if record.get("pinned") and not (again and not now["pinned"]):
        return record["key"], {**record, "written_with": now["key"]}
    return legacy_key(), {**now, "key": legacy_key(), "pinned": False, "written_with": now["key"]}
