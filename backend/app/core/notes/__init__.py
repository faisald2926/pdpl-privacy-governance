"""Notes: people and the AI attach notes to the objects they review (core service).

* `refs`: object references `<module>:<kind>:<id>`;
* `targets`: which objects take notes (declared in `ModuleSpec.note_targets`), their state and
  ready-made declarations for catalog and risk objects;
* `models`, `service`: notes, history, permissions and audit;
* `facts`, `guards`, `templates`, `drafting`: the `notes.draft` AI task with its code guards and
  the deterministic template fallback;
* `jobs`: bulk drafting for every table of a source; `retention`; `seed` (demo notes).

The HTTP API is `app.platform.notes` (docs/api-platform.md, "Notes"). Import the submodules;
this package keeps no imports.
"""
