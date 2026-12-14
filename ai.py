"""The only module that talks to OpenAI. Import the SDK only on a cache miss."""

from dataclasses import dataclass
from time import sleep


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
OUTLINE = {
    "type": "json_schema",
    "name": "outline",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {"scenes": {"type": "array", "items": SCENE}},
        "required": ["scenes"],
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
            raise RuntimeError(f"OpenAI request failed ({type(exc).__name__})") from None
        detail = getattr(result.incomplete_details, "reason", "")
        usage = result.usage
        error = getattr(result, "error", None)
        return Reply(result.output_text, result.status, getattr(error, "code", None) or detail,
                     getattr(usage, "total_tokens", None), getattr(usage, "input_tokens", None),
                     getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", None),
                     getattr(usage, "output_tokens", None))
