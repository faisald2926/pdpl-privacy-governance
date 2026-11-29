"""Token ids of one training conversation with the model's own chat template.

    ids, n_prompt = encode(tokenizer, messages)   # messages = [system, user, assistant]

The prompt is what inference sends: the template applied to [system, user] with the
generation prompt (ALLaM's template has none, so it ends at `[/INST]`; Qwen's ChatML adds
`<|im_start|>assistant\\n`). The conversation is cut right after the assistant's end-of-turn
token (`</s>` for ALLaM, `<|im_end|>` for Qwen): what a template appends after it (Qwen's
newline) is never generated, so it is not trained on. The loss covers ids[n_prompt:].
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def _ids(value: Any) -> list[int]:
    if isinstance(value, dict) or hasattr(value, "input_ids"):
        value = value["input_ids"]
    return list(value)


def encode(tokenizer: Any, messages: Sequence[dict[str, str]]) -> tuple[list[int], int]:
    full = _ids(tokenizer.apply_chat_template(list(messages), tokenize=True))
    prompt = _ids(
        tokenizer.apply_chat_template(
            list(messages[:-1]), tokenize=True, add_generation_prompt=True
        )
    )
    if full[: len(prompt)] != prompt:
        raise ValueError("the prompt must be a prefix of the conversation")
    ends = [i for i, t in enumerate(full) if t == tokenizer.eos_token_id and i >= len(prompt)]
    if not ends:
        raise ValueError("the answer must end with the end-of-turn token")
    return full[: ends[-1] + 1], len(prompt)


def prompt_text(tokenizer: Any, messages: Sequence[dict[str, str]]) -> str:
    """The text an inference request renders (system + user, generation prompt)."""
    text: str = tokenizer.apply_chat_template(
        list(messages[:2]), tokenize=False, add_generation_prompt=True
    )
    return text
