"""The only module that talks to an external model. To change the service, write another class with `complete`."""
import base64
import json
from dataclasses import dataclass

from django.conf import settings

from .schema import portable


class ProviderError(Exception):
    """`billed`: False when the service certainly did not charge for the request."""

    def __init__(self, message, billed=True):
        super().__init__(message)
        self.billed = billed


@dataclass
class Reply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0          # of the input: kept by the service from an earlier request that began the same way


class OpenAIProvider:
    name = "openai"

    def __init__(self):
        if not settings.AI["api_key"]:
            raise ProviderError("OPENAI_API_KEY is not set in .env.", billed=False)
        from openai import OpenAI

        # Attempts are counted and budgeted by the caller, so the client must not repeat anything on its own.
        self.client = OpenAI(api_key=settings.AI["api_key"], max_retries=0, timeout=150)

    def complete(self, system, text, schema, max_output_tokens, image=None, model=None, effort=None):
        import openai

        content = [{"type": "input_text", "text": text}]
        if image:
            url = "data:image/jpeg;base64," + base64.b64encode(image).decode()
            content.append({"type": "input_image", "image_url": url, "detail": "high"})
        effort = effort or settings.AI["reasoning" if image else "reasoning_text"]
        extra = {"reasoning": {"effort": effort}} if effort else {}
        # the instructions come first and are the same for every magazine: the service keeps them, and bills them for less
        extra["prompt_cache_key"] = f"{schema.__name__}-{'photo' if image else 'text'}"
        try:
            response = self.client.responses.create(
                model=model or settings.AI["model"], store=False, max_output_tokens=max_output_tokens,
                input=[{"role": "developer", "content": system}, {"role": "user", "content": content}],
                text={"format": {"type": "json_schema", "name": schema.__name__, "strict": True,
                                 "schema": portable(schema.model_json_schema())}}, **extra)
        except openai.APIStatusError as exc:
            # Messages can echo the request, so only the kind of error is passed on.
            raise ProviderError(f"The outside service answered {exc.status_code}.", billed=exc.status_code >= 500) from exc
        except openai.OpenAIError as exc:
            raise ProviderError(f"The outside service did not answer ({type(exc).__name__}).") from exc
        usage = response.usage
        cached = getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", 0) or 0 if usage else 0
        return Reply(response.output_text or "", usage.input_tokens if usage else 0, usage.output_tokens if usage else 0, cached)


class QwenProvider:
    """Qwen through the OpenAI-compatible endpoint of DashScope. Only for `manage.py compare_ai`, never the default:
    check the processing region and the data terms before any customer's photograph is sent."""
    name = "qwen"

    def __init__(self):
        if not settings.QWEN["api_key"]:
            raise ProviderError("QWEN_API_KEY is not set in .env.", billed=False)
        from openai import OpenAI

        self.client = OpenAI(api_key=settings.QWEN["api_key"], base_url=settings.QWEN["base_url"], max_retries=0, timeout=150)

    def complete(self, system, text, schema, max_output_tokens, image=None, model=None, effort=None):
        import openai

        content = [{"type": "text", "text": text}]
        if image:
            url = "data:image/jpeg;base64," + base64.b64encode(image).decode()
            content.append({"type": "image_url", "image_url": {"url": url}})
        try:
            response = self.client.chat.completions.create(
                model=model or settings.QWEN["model"], max_tokens=max_output_tokens,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
                response_format={"type": "json_schema", "json_schema": {
                    "name": schema.__name__, "strict": True, "schema": portable(schema.model_json_schema())}})
        except openai.APIStatusError as exc:
            raise ProviderError(f"The outside service answered {exc.status_code}.", billed=exc.status_code >= 500) from exc
        except openai.OpenAIError as exc:
            raise ProviderError(f"The outside service did not answer ({type(exc).__name__}).") from exc
        usage = response.usage
        return Reply(response.choices[0].message.content or "" if response.choices else "",
                     usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0)


class SimulatedProvider:
    """Plausible answers without any network, for tests and development. `calls` counts what would have been paid."""
    name = "simulated"
    calls = []

    def complete(self, system, text, schema, max_output_tokens, image=None, model=None, effort=None):
        from .schema import Appeal, Check, Faults, Manuscript, Plan, PhotoReport, Rewrite, Story

        SimulatedProvider.calls.append(schema.__name__)
        n = sum(c == schema.__name__ for c in SimulatedProvider.calls)
        if schema is PhotoReport:
            reply = PhotoReport(
                description=f"A simulated description of picture {'abcdefghij'[n % 10]}.", caption="A simulated caption", details=["a raised hand"],
                subject="shapes", setting=("shore", "hills", "town")[n // 4 % 3], tags=["colour"], focus={"x": 500, "y": 450},
                protect=[{"kind": "object", "x1": 400, "y1": 350, "x2": 600, "y2": 600}], relevance=5 + n % 4, cover_score=n % 10)
        elif schema in (Story, Manuscript):
            def paragraph(p):                       # no sentence twice, and whole sentences only
                name = lambda i: "".join("abcdefghij"[int(d)] for d in f"{n}{p['number']:03d}{i:02d}")
                text = ""
                while len(text) < p["shortest"]:
                    text += f"The light changes slowly as we pass {name(text.count("."))} and stay. "
                return text.strip()

            def line(p):                            # as long as it was asked for
                text = f"{'Colour and shape' if p['longest'] > 20 else 'Shape'} {'abcdefghijklmnopqrstuvwxyz'[p['number'] % 26]}"
                while len(text) < p["shortest"]:
                    text += " and light"[:max(p["longest"] - len(text), 2)].rstrip()
                return text

            data = json.loads(text)
            texts = lambda places: [{"number": p["number"], "text": paragraph(p) if "paragraph" in p["kind"] else line(p)} for p in places]
            reply = Story(texts=texts(data["places"])) if schema is Story else Manuscript(thread="A simulated thread", spreads=[
                {"spread": s["spread"], "sees": "shapes", "subject": f"Subject {s['spread']}", "texts": texts(s["places"])} for s in data["spreads"]])
        elif schema is Faults:
            reply = Faults(faults=[])
        elif schema is Plan:
            reply = Plan(thread="A simulated thread that runs through the whole magazine",
                         angles=[{"page": p["page"], "angle": f"A simulated angle for page {'abcdefghij'[p['page'] % 10]}"} for p in json.loads(text)["pages"]])
        elif schema is Check:
            reply = Check(sentences=[])
        elif schema is Appeal:
            reply = Appeal(sentences=[{"number": s["number"], "names": "a keyboard", "verdict": "wrong"} for s in json.loads(text)["sentences"]])
        else:
            reply = Rewrite(text="A simulated rewrite")
        return Reply(reply.model_dump_json(), 1500, 300)


PROVIDERS = {"openai": OpenAIProvider, "qwen": QwenProvider, "simulated": SimulatedProvider}


def enabled():
    return settings.AI["provider"] in PROVIDERS


def get_provider(name=None):
    return PROVIDERS[name or settings.AI["provider"]]()
