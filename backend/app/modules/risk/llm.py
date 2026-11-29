"""Small helpers for the Risk module's model-backed AI tasks (no model call happens here).

* `LlmOutput`: base class of the JSON contracts sent to Ollama as `format`. Its JSON schema is
  self-contained (no `$ref`, no titles or defaults) so a small local model gets a plain grammar.
* `redact_text`: masks identifiers in free text before it reaches a model.
* `run_messages`: runs a task through the platform's `AiService` with the per-task model.

Another module that needs the same helpers keeps its own copy: modules never import each other.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Literal, TypedDict

from pydantic import BaseModel

from app.core.ai.masking import mask_identifier, mask_value
from app.core.ai.service import AiService
from app.core.ai.tasks import AiTask


class Message(TypedDict):
    role: Literal["system", "user"]
    content: str


_DROP_KEYS = frozenset({"title", "default"})


def _inline(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            return _inline(defs[ref.removeprefix("#/$defs/")], defs)
        return {k: _inline(v, defs) for k, v in node.items() if k not in _DROP_KEYS}
    if isinstance(node, list):
        return [_inline(item, defs) for item in node]
    return node


def self_contained(schema: dict[str, Any]) -> dict[str, Any]:
    """The schema with every local `$ref` inlined and titles/defaults removed."""
    defs = dict(schema.get("$defs", {}))
    out = _inline({k: v for k, v in schema.items() if k != "$defs"}, defs)
    assert isinstance(out, dict)  # noqa: S101 - an object schema stays an object
    return out


class LlmOutput(BaseModel):
    """A model-output contract: its JSON schema is what Ollama's `format` enforces."""

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self_contained(super().model_json_schema(*args, **kwargs))


# ---------------------------------------------------------------------- masking free text
# Identifiers that may appear in a description typed by a person. Counts such as "300,000
# customers" or "1500000 visitors" stay readable (they are facts); long digit runs do not.
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b")
_PHONE = re.compile(r"(?<![\w+])(?:\+|00)?(?:966[\s-]?|0)5\d(?:[\s-]?\d){7}\b")
_LONG_DIGITS = re.compile(r"(?<![\d,.])\d(?:[\s-]?\d){8,}(?![\d,.])")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def redact_text(text: str) -> str:
    """Mask e-mails, IBANs, phone numbers and identifier-like digit runs (>= 9 digits).

    Names cannot be recognised reliably in free text; the UI asks people not to type them.
    """
    out = text.translate(_ARABIC_DIGITS)
    out = _EMAIL.sub(lambda m: mask_value(m.group(0)) or "", out)
    out = _IBAN.sub(lambda m: mask_identifier(m.group(0)) or "", out)
    out = _PHONE.sub(lambda m: mask_identifier(m.group(0)) or "", out)
    return _LONG_DIGITS.sub(lambda m: mask_identifier(m.group(0)) or "", out)


# ---------------------------------------------------------------------- running a task
def split_messages(messages: Sequence[Message]) -> tuple[str | None, str]:
    """(system, user) as the provider takes them; several messages of a role are joined."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system") or None
    user = "\n\n".join(m["content"] for m in messages if m["role"] == "user")
    return system, user


def run_messages[T: BaseModel](
    service: AiService, task: AiTask[T], messages: Sequence[Message]
) -> T:
    """Run `task` with the model the platform settings choose for it (temperature 0, JSON
    schema enforced by the provider). Raises `AiError` subclasses on any failure."""
    system, user = split_messages(messages)
    return service.run(task, user, system=system)


def ai_connected(service: AiService | None) -> bool:
    return service is not None and service.provider.name != "none"
