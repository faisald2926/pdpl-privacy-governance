"""JSON-Logic subset with three-valued (Kleene) logic, as used by `risk-rules.yaml`.

Port of `data/legal/tools/jsonlogic.py` (the reference semantics). A `var` whose path is absent
or null evaluates to UNKNOWN (`None`), and unknown propagates:

* `==`, `!=`, `in`, `<` ... with an UNKNOWN operand -> UNKNOWN
* `!` UNKNOWN -> UNKNOWN
* `and`: FALSE if any operand is FALSE, else UNKNOWN if any is UNKNOWN, else TRUE
* `or`: TRUE if any operand is TRUE, else UNKNOWN if any is UNKNOWN, else FALSE

`==` / `!=` are strict (no coercion). Truthiness: an empty list / string / 0 is FALSE.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

ALLOWED_OPS = frozenset(
    {"var", "missing", "==", "!=", "!", "!!", "and", "or", "in", "<", "<=", ">", ">="}
)
_COMPARISONS = frozenset({"<", "<=", ">", ">="})


class JsonLogicError(ValueError):
    """Malformed logic, or an operator outside the allowed subset."""


def truthy(value: Any) -> bool | None:
    """JSON-Logic truthiness; `None` (unknown) stays unknown."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, list | str | dict | tuple):
        return len(value) > 0
    if isinstance(value, int | float):
        return value != 0
    return bool(value)


def resolve(data: Any, path: Any) -> Any:
    """Value at a dotted path (`derived.cross_border`), or None when absent."""
    if path in ("", None):
        return data
    current = data
    for part in str(path).split("."):
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


def kleene_and(values: list[bool | None]) -> bool | None:
    if any(v is False for v in values):
        return False
    if any(v is None for v in values):
        return None
    return True


def kleene_or(values: list[bool | None]) -> bool | None:
    if any(v is True for v in values):
        return True
    if any(v is None for v in values):
        return None
    return False


def _operation(logic: Mapping[str, Any]) -> tuple[str, Any]:
    if len(logic) != 1:
        raise JsonLogicError(f"operation object must have exactly one key: {dict(logic)!r}")
    op, args = next(iter(logic.items()))
    if op not in ALLOWED_OPS:
        raise JsonLogicError(f"operator not allowed: {op!r}")
    return str(op), args


def _compare(op: str, left: Any, right: Any) -> bool:
    try:
        if op == "<":
            return bool(left < right)
        if op == "<=":
            return bool(left <= right)
        if op == ">":
            return bool(left > right)
        return bool(left >= right)
    except TypeError as exc:
        raise JsonLogicError(f"cannot compare {left!r} and {right!r}") from exc


def _evaluate_var(args: Any, data: Any) -> Any:
    if isinstance(args, list):
        path = args[0] if args else ""
        default = args[1] if len(args) > 1 else None
    else:
        path, default = args, None
    value = resolve(data, path)
    return default if value is None else value


def _evaluate_binary(op: str, values: list[Any]) -> Any:
    if len(values) != 2:
        raise JsonLogicError(f"operator {op!r} needs exactly two operands")
    left, right = values
    if left is None or right is None:
        return None
    if op == "==":
        return left == right
    if op == "!=":
        return left != right
    if op == "in":
        if isinstance(right, list | tuple):
            return left in right
        if isinstance(right, str):
            return str(left) in right
        raise JsonLogicError("'in' needs a list or string as second operand")
    if op in _COMPARISONS:
        return _compare(op, left, right)
    raise JsonLogicError(f"unhandled operator {op!r}")  # pragma: no cover - guarded by ALLOWED_OPS


def evaluate(logic: Any, data: Any) -> Any:  # noqa: PLR0911 - one return per operator
    """Evaluate `logic` against `data`; returns a value, True/False, or None (UNKNOWN)."""
    if isinstance(logic, list):
        return [evaluate(item, data) for item in logic]
    if not isinstance(logic, Mapping):
        return logic
    op, args = _operation(logic)
    if op == "var":
        return _evaluate_var(args, data)
    if op == "missing":
        keys = args if isinstance(args, list) else [args]
        return [k for k in keys if resolve(data, k) in (None, "")]
    operands = args if isinstance(args, list) else [args]
    if op == "and":
        return kleene_and([truthy(evaluate(a, data)) for a in operands])
    if op == "or":
        return kleene_or([truthy(evaluate(a, data)) for a in operands])
    if op == "!":
        value = truthy(evaluate(operands[0], data))
        return None if value is None else not value
    if op == "!!":
        return truthy(evaluate(operands[0], data))
    return _evaluate_binary(op, [evaluate(a, data) for a in operands])


def validate(logic: Any) -> list[str]:
    """Structural problems of a condition (empty list when valid)."""
    problems: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, Mapping):
            return
        if len(node) != 1:
            problems.append(f"operation object must have exactly one key: {dict(node)!r}")
            return
        op, args = next(iter(node.items()))
        if op not in ALLOWED_OPS:
            problems.append(f"operator not allowed: {op!r}")
            return
        if op == "var":
            path = args[0] if isinstance(args, list) and args else args
            if not isinstance(path, str):
                problems.append(f"var path must be a string: {dict(node)!r}")
            return
        if op == "missing":
            keys = args if isinstance(args, list) else [args]
            if not all(isinstance(k, str) for k in keys):
                problems.append(f"missing keys must be strings: {dict(node)!r}")
            return
        walk(args)

    walk(logic)
    return problems


def var_paths(logic: Any) -> set[str]:
    """Every field path referenced by `var` and `missing`."""
    paths: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, Mapping) or len(node) != 1:
            return
        op, args = next(iter(node.items()))
        if op == "var":
            path = args[0] if isinstance(args, list) and args else args
            if isinstance(path, str) and path:
                paths.add(path)
            return
        if op == "missing":
            keys = args if isinstance(args, list) else [args]
            paths.update(k for k in keys if isinstance(k, str))
            return
        walk(args)

    walk(logic)
    return paths
