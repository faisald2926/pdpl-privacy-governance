"""Discovery tests reuse the platform fixtures (real Postgres, a database per session).

Imported dynamically so that type checking of `app` does not descend into backend/tests.
"""

import importlib

_platform = importlib.import_module("tests.conftest")
for _name in (
    "admin_client",
    "app",
    "clean_db",
    "client",
    "database_url",
    "db",
    "make_user",
    "registry",
    "seeded",
    "session",
    "settings",
):
    globals()[_name] = getattr(_platform, _name)

PASSWORD = _platform.PASSWORD
