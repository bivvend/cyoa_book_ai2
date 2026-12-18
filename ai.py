"""The only module that talks to OpenAI. Import the SDK only on a cache miss."""

from dataclasses import dataclass
import re
from time import sleep

from gamebook.opening import Opening


@dataclass
class Reply:
    text: str
    status: str = "completed"
    detail: str = ""
    tokens: int | None = None
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None


SCENE = {
    "type": "object",
    "properties": {key: {"type": "string"} for key in ("id", "title", "description")},
    "required": ["id", "title", "description"],
    "additionalProperties": False,
}
opening_schema = Opening.model_json_schema()
outline_defs = opening_schema.pop("$defs")
OUTLINE = {
    "type": "json_schema",
    "name": "outline",
    "strict": True,
    "schema": {
        "type": "object",
        "$defs": outline_defs,
        "properties": {
            "scenes": {"type": "array", "items": SCENE}, "opening": opening_schema,
            "cover": {"type": "object", "additionalProperties": False,
                      "properties": {"title": {"type": "string"}, "motif": {"type": "string"}},
                      "required": ["title", "motif"]},
        },
        "required": ["opening", "scenes", "cover"],
        "additionalProperties": False,
    },
}


class Author:
    def __init__(self):
        self.client = None

    def generate(self, model, instructions, prompt, *, structured=False, on_poll=None):
        from openai import OpenAI, OpenAIError

        try:
            if self.client is None:
                self.client = OpenAI(max_retries=0)
            options = {}
            if structured == "outline":
                options = {"text": {"format": OUTLINE}}
            elif structured == "review_plot":
                from plot_review import SCHEMA
                options = {"text": {"format": SCHEMA}}
            elif structured == "front":
                from front_matter import front_schema
                options = {"text": {"format": {"type": "json_schema", "strict": True,
                           "name": "front_matter", "schema": front_schema()}}}
            elif structured == "placements":
                fields = ("passage_id", "reason", "prompt")
                item = {"type": "object", "properties": {k: {"type": "string"} for k in fields},
                        "required": list(fields), "additionalProperties": False}
                options = {"text": {"format": {"type": "json_schema", "strict": True, "name": "placements",
                           "schema": {"type": "object", "properties": {"placements": {"type": "array", "items": item}},
                                      "required": ["placements"], "additionalProperties": False}}}}
            elif structured == "memory":
                from memory import SceneMemory
                options = {"text": {"format": {
                    "type": "json_schema", "name": "scene_memory", "strict": True,
                    "schema": SceneMemory.model_json_schema(),
                }}}
            result = self.client.responses.create(
                model=model, instructions=instructions, input=prompt, background=True, **options
            )
            print(f"OpenAI status: {result.status}", flush=True)
            while result.status in ("queued", "in_progress"):
                sleep(15)
                try:
                    result = self.client.responses.retrieve(result.id)
                except OpenAIError:
                    if on_poll:
                        on_poll("error")
                    raise
                if on_poll:
                    on_poll(result.status)
                print(f"OpenAI status: {result.status}", flush=True)
        except OpenAIError as exc:
            # SDK error bodies can include part of the submitted credential.
            if getattr(exc, "code", None) == "context_length_exceeded":
                raise ValueError("Model context length exceeded") from None
            message = f"OpenAI request failed ({type(exc).__name__})"
            if getattr(exc, "status_code", None) == 400:
                body = getattr(exc, "body", None)
                if isinstance(body, dict):
                    error = body.get("error", body)
                    if isinstance(error, dict) and isinstance(error.get("message"), str):
                        detail = re.sub(r"sk-[\w*-]+", "[redacted]", error["message"])
                        message += ": " + " ".join(detail.split())[:500]
                request_id = getattr(exc, "request_id", None)
                if request_id:
                    message += f" (request {request_id})"
            raise RuntimeError(message) from None
        detail = getattr(result.incomplete_details, "reason", "")
        usage = result.usage
        error = getattr(result, "error", None)
        return Reply(result.output_text, result.status, getattr(error, "code", None) or detail,
                     getattr(usage, "total_tokens", None), getattr(usage, "input_tokens", None),
                     getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", None),
                     getattr(usage, "output_tokens", None))

    def image(self, request):
        from openai import OpenAI, OpenAIError

        try:
            if self.client is None:
                self.client = OpenAI(max_retries=0)
            result = self.client.images.generate(**request)
        except OpenAIError as exc:
            # Report identifiers, not the raw server body (which can echo user input).
            details = [type(exc).__name__]
            for key in ("status_code", "code", "param", "request_id"):
                value = str(getattr(exc, key, "") or "")
                if re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value) and not value.startswith("sk-"):
                    details.append(f"{key}={value}")
            raise RuntimeError(f"Image request failed ({', '.join(details)}); not retried") from None
        usage = result.usage
        return Reply(result.data[0].b64_json if result.data else "", tokens=getattr(usage, "total_tokens", None),
                     input_tokens=getattr(usage, "input_tokens", None), output_tokens=getattr(usage, "output_tokens", None),
                     cached_input_tokens=getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", None))
