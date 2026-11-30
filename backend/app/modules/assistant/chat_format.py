"""Qwen3's tool-calling chat format, rendered and parsed by the assistant itself.

The fine-tuned assistant model (`mizan-assistant-ft:4b-q4km`, Phase 8) was trained on prompts
rendered exactly like Qwen3-4B-Instruct-2507's own Hugging Face chat template with tools. To
send it exactly that text, whatever Ollama version runs it, `RawToolChatModel` (llm.py) renders
the prompt here, sends it to Ollama's `/api/generate` with `raw: true`, and parses the
`<tool_call>` blocks of the answer here. The training pipeline imports this same file
(`ml/eval_tasks/assistant/synth/train_tools.py`), and `check_format.py` checks it against the
tokenizer's `apply_chat_template` string for string. No imports from the app: pure Python.
"""

from __future__ import annotations

import json
import re
from typing import Any

TOOLS_HEAD = (
    "# Tools\n\nYou may call one or more functions to assist with the user query.\n\n"
    "You are provided with function signatures within <tools></tools> XML tags:\n<tools>"
)
TOOLS_TAIL = (
    "\n</tools>\n\nFor each function call, return a json object with function name and "
    'arguments within <tool_call></tool_call> XML tags:\n<tool_call>\n{"name": '
    '<function-name>, "arguments": <args-json-object>}\n</tool_call><|im_end|>\n'
)
END = "<|im_end|>"
_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)


def tojson(value: Any) -> str:
    """The template's `tojson` filter (transformers): json.dumps, non-ASCII kept."""
    return json.dumps(value, ensure_ascii=False)


def _content(message: dict[str, Any]) -> str:
    content = message.get("content")
    return content if isinstance(content, str) else ""


def _call(call: dict[str, Any]) -> tuple[str, Any]:
    function = call.get("function", call)
    return str(function["name"]), function.get("arguments", {})


def assistant_text(message: dict[str, Any]) -> str:
    """One assistant turn as the model writes it (without the end-of-turn token)."""
    text = _content(message)
    for i, call in enumerate(message.get("tool_calls") or []):
        if (i == 0 and text) or i > 0:
            text += "\n"
        name, arguments = _call(call)
        args = arguments if isinstance(arguments, str) else tojson(arguments)
        text += f'<tool_call>\n{{"name": "{name}", "arguments": {args}}}\n</tool_call>'
    return text


def render(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    add_generation_prompt: bool = True,
) -> str:
    """The prompt text of Qwen3-4B-Instruct-2507's chat template (`tokenizer_config.json`)."""
    out: list[str] = []
    first_system = bool(messages) and messages[0]["role"] == "system"
    if tools:
        out.append("<|im_start|>system\n")
        if first_system:
            out.append(_content(messages[0]) + "\n\n")
        out.append(TOOLS_HEAD)
        for tool in tools:
            out.append("\n" + tojson(tool))
        out.append(TOOLS_TAIL)
    elif first_system:
        out.append(f"<|im_start|>system\n{_content(messages[0])}{END}\n")
    for i, message in enumerate(messages):
        role = message["role"]
        if role == "user" or (role == "system" and i > 0):
            out.append(f"<|im_start|>{role}\n{_content(message)}{END}\n")
        elif role == "assistant":
            out.append(f"<|im_start|>assistant\n{assistant_text(message)}{END}\n")
        elif role == "tool":
            if i == 0 or messages[i - 1]["role"] != "tool":
                out.append("<|im_start|>user")
            out.append(f"\n<tool_response>\n{_content(message)}\n</tool_response>")
            if i == len(messages) - 1 or messages[i + 1]["role"] != "tool":
                out.append(f"{END}\n")
    if add_generation_prompt:
        out.append("<|im_start|>assistant\n")
    return "".join(out)


def parse(text: str) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
    """The model's output: (content without the tool-call blocks, [(name, arguments)])."""
    calls: list[tuple[str, dict[str, Any]]] = []
    for match in _CALL.finditer(text):
        try:
            data = json.loads(match.group(1))
        except ValueError:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            continue
        arguments = data.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = {}
        calls.append((data["name"], arguments if isinstance(arguments, dict) else {}))
    content = _CALL.sub("", text).strip() if calls else text.strip()
    return content, calls
