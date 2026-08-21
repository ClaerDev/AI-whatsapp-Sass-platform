"""Unit test conftest — patches the DB session engine at import time.

The production ``app/db/session.py`` creates a SQLAlchemy engine at module
level with ``pool_size`` / ``max_overflow`` arguments that are incompatible
with ``NullPool``.  All tests in this directory are fully mocked and do not
need a real database connection, so we replace the problematic module with a
lightweight stub **before** pytest attempts to collect any modules from the
``app`` package.

This conftest is discovered and executed before any test file in
``tests/unit/`` regardless of whether the parent ``tests/conftest.py`` also
runs (pytest loads conftests from innermost to outermost, but *this* stub
is registered in ``sys.modules`` before the parent conftest tries to import
``app.main``).
"""

import sys
import types
from unittest.mock import AsyncMock, MagicMock


def _install_db_session_stub() -> None:
    """Replace ``app.db.session`` with a no-op stub."""
    # Guard: if it was already stubbed (e.g. by the test module itself) skip.
    existing = sys.modules.get("app.db.session")
    if existing is not None and not hasattr(existing, "engine"):
        return  # already a proper stub from the test module

    stub = types.ModuleType("app.db.session")
    stub.engine = MagicMock()
    stub.AsyncSessionLocal = MagicMock()
    stub.get_db = AsyncMock()
    stub.init_db = AsyncMock()
    stub.close_db = AsyncMock()
    sys.modules["app.db.session"] = stub

    db_mod = sys.modules.get("app.db")
    if db_mod is None:
        db_mod = types.ModuleType("app.db")
        sys.modules["app.db"] = db_mod
    db_mod.engine = stub.engine
    db_mod.AsyncSessionLocal = stub.AsyncSessionLocal
    db_mod.get_db = stub.get_db
    db_mod.init_db = stub.init_db
    db_mod.close_db = stub.close_db


_install_db_session_stub()
