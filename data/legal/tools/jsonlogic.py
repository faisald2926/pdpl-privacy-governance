"""Minimal JSON-Logic evaluator with three-valued (Kleene) logic.

Only the operators listed in ALLOWED_OPS are accepted. A `var` whose path is absent or null
evaluates to UNKNOWN (Python None). Unknown propagates:

* ``==``, ``!=``, ``in``, ``<``... with an UNKNOWN operand -> UNKNOWN
* ``!`` UNKNOWN -> UNKNOWN
* ``and``: FALSE if any operand is FALSE, else UNKNOWN if any is UNKNOWN, else TRUE
* ``or``:  TRUE if any operand is TRUE, else UNKNOWN if any is UNKNOWN, else FALSE

``==`` / ``!=`` are strict (no type coercion). Truthiness: empty list / empty string / 0 are FALSE.
``missing`` follows standard JSON-Logic and always returns a definite list.

This is the reference semantics for every condition in data/legal (the risk rules).
"""

from __future__ import annotations

from typing import Any

UNKNOWN = None

ALLOWED_OPS = frozenset({"var", "missing", "==", "!=", "!", "!!", "and", "or", "in", "<", "<=", ">", ">="})


class JsonLogicError(ValueError):
    """Raised for malformed logic or an operator outside the allowed subset."""


def truthy(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (list, str, dict, tuple)):
        return len(value) > 0
    if isinstance(value, (int, float)):
        return value != 0
    return bool(value)


def resolve(data: Any, path: Any) -> Any:
    if path in ("", None):
        return data
    current = data
    for part in str(path).split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


def _kleene_and(values: list[bool | None]) -> bool | None:
    if any(v is False for v in values):
        return False
    if any(v is None for v in values):
        return None
    return True


def _kleene_or(values: list[bool | None]) -> bool | None:
    if any(v is True for v in values):
        return True
    if any(v is None for v in values):
        return None
    return False


def evaluate(logic: Any, data: Any) -> Any:
    """Evaluate `logic` against `data`; returns a value, True/False, or None (UNKNOWN)."""
    if isinstance(logic, list):
        return [evaluate(item, data) for item in logic]
    if not isinstance(logic, dict):
        return logic
    if len(logic) != 1:
        raise JsonLogicError(f"operation object must have exactly one key: {logic!r}")
    op, args = next(iter(logic.items()))
    if op not in ALLOWED_OPS:
        raise JsonLogicError(f"operator not allowed: {op!r}")

    if op == "var":
        if isinstance(args, list):
            path = args[0] if args else ""
            default = args[1] if len(args) > 1 else None
        else:
            path, default = args, None
        value = resolve(data, path)
        return default if value is None else value

    if op == "missing":
        keys = args if isinstance(args, list) else [args]
        return [k for k in keys if resolve(data, k) in (None, "")]

    if not isinstance(args, list):
        args = [args]

    if op == "and":
        return _kleene_and([truthy(evaluate(a, data)) for a in args])
    if op == "or":
        return _kleene_or([truthy(evaluate(a, data)) for a in args])
    if op == "!":
        t = truthy(evaluate(args[0], data))
        return None if t is None else not t
    if op == "!!":
        return truthy(evaluate(args[0], data))

    values = [evaluate(a, data) for a in args]
    if len(values) != 2:
        raise JsonLogicError(f"operator {op!r} needs exactly two operands: {logic!r}")
    left, right = values
    if left is None or right is None:
        return None
    if op == "==":
        return left == right
    if op == "!=":
        return left != right
    if op == "in":
        if isinstance(right, (list, tuple)):
            return left in right
        if isinstance(right, str):
            return str(left) in right
        raise JsonLogicError(f"'in' needs a list or string as second operand: {logic!r}")
    try:
        if op == "<":
            return left < right
        if op == "<=":
            return left <= right
        if op == ">":
            return left > right
        if op == ">=":
            return left >= right
    except TypeError as exc:  # pragma: no cover - defensive
        raise JsonLogicError(f"cannot compare {left!r} and {right!r}") from exc
    raise JsonLogicError(f"unhandled operator {op!r}")  # pragma: no cover


def validate(logic: Any) -> list[str]:
    """Return a list of structural problems (empty when valid)."""
    problems: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        if len(node) != 1:
            problems.append(f"operation object must have exactly one key: {node!r}")
            return
        op, args = next(iter(node.items()))
        if op not in ALLOWED_OPS:
            problems.append(f"operator not allowed: {op!r}")
            return
        if op == "var":
            path = args[0] if isinstance(args, list) and args else args
            if not isinstance(path, str):
                problems.append(f"var path must be a string: {node!r}")
            return
        if op == "missing":
            keys = args if isinstance(args, list) else [args]
            if not all(isinstance(k, str) for k in keys):
                problems.append(f"missing keys must be strings: {node!r}")
            return
        walk(args)

    walk(logic)
    return problems


def var_paths(logic: Any) -> set[str]:
    """All field paths referenced by `var` and `missing` operations."""
    paths: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict) or len(node) != 1:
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
