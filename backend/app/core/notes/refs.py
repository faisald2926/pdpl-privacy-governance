"""Namespaced object references: `<module>:<kind>:<id>`, e.g. `discovery:table:6f1c…`.

The module part is the key of the module that owns the object, the kind one of the note
targets that module declares (`ModuleSpec.note_targets`), and the id the object's own id
(anything after the second colon, so ids may themselves contain colons).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

REF_PATTERN = re.compile(
    r"^(?P<module>[a-z][a-z0-9_]{1,31}):(?P<kind>[a-z][a-z0-9_]{0,31}):(?P<id>[A-Za-z0-9._:\-]{1,160})$"
)
MAX_REF_LENGTH = 230


class InvalidRefError(ValueError):
    """Not a `<module>:<kind>:<id>` reference."""


@dataclass(frozen=True, order=True)
class ObjectRef:
    module: str
    kind: str
    object_id: str

    def __str__(self) -> str:
        return f"{self.module}:{self.kind}:{self.object_id}"

    @property
    def target_type(self) -> str:
        """`<module>:<kind>`: the declared target this object belongs to."""
        return f"{self.module}:{self.kind}"

    @classmethod
    def parse(cls, value: str) -> ObjectRef:
        if len(value) > MAX_REF_LENGTH:
            raise InvalidRefError(value[:40])
        match = REF_PATTERN.match(value)
        if match is None:
            raise InvalidRefError(value[:40])
        return cls(match["module"], match["kind"], match["id"])


def make_ref(module: str, kind: str, object_id: str) -> ObjectRef:
    """Build (and validate) a reference from its parts."""
    return ObjectRef.parse(f"{module}:{kind}:{object_id}")
