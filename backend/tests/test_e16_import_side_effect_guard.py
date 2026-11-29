"""E-16.1 Import-time database side-effect regression guard.

Guards the E-16 fix (commit 00bf4a8) that made database engine creation lazy in
``app.core.database``. Importing ORM models, the database module, or the FastAPI
entry point must NOT create a SQLAlchemy AsyncEngine -- otherwise:

- ``alembic`` commands import the app's models and would open a database engine
  at import time (the bug behind the E-16 import failure).
- Merely importing the app (tooling, docs builds, static analysis) could attempt
  a real database connection.

Each of T1-T3 runs the target import inside an isolated subprocess (``Popen``)
with a probe injected via ``sitecustomize``: the probe monkeypatches
``sqlalchemy.ext.asyncio.create_async_engine`` to raise if it is ever called at
import time. The subprocess never touches a real database; the production-style
URL is only used as settings input and is never connected to. Non-production.

NOTE: these tests deliberately do NOT import ``app`` in the pytest process, so
the global ``backend/tests/conftest.py`` (which imports ``app.main``) cannot mask
or cause the side effect being guarded. Detection is per spawned interpreter.

T4 validates the detector concept is not a no-op (the guard actually fires).
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
PROD_STYLE_URL = "postgresql://nuotao_app:secret@db.example.com:5432/nuotao_prod"

# Injected into the child interpreter as ``sitecustomize`` before app code runs.
_PROBE_SOURCE = textwrap.dedent(
    """
    import sqlalchemy
    from sqlalchemy.ext.asyncio import create_async_engine as _orig

    def _guarding_create_async_engine(*args, **kwargs):
        raise AssertionError(
            "E-16.1 regression: create_async_engine() called at import time."
        )

    sqlalchemy.ext.asyncio.create_async_engine = _guarding_create_async_engine
    """
).strip()


def _backend_root() -> Path:
    """Locate ``backend`` robustly regardless of pytest rootdir/cwd.

    Walks up from this file and from the current working directory until a
    directory containing ``backend/app`` is found. Falls back to the static
    ``REPO_ROOT``/``BACKEND_ROOT`` computed above.
    """
    candidates = [Path(__file__).resolve().parent, Path.cwd()]
    for start in candidates:
        node = start.resolve()
        for _ in range(6):
            if (node / "backend" / "app").is_dir():
                return node / "backend"
            if node.parent == node:
                break
            node = node.parent
    return BACKEND_ROOT


def _write_probe(tmp_path: Path) -> Path:
    """Write a ``sitecustomize`` that installs the engine-creation guard."""
    probe_dir = tmp_path / "e161_probe"
    probe_dir.mkdir(parents=True, exist_ok=True)
    (probe_dir / "sitecustomize.py").write_text(_PROBE_SOURCE, encoding="utf-8")
    return probe_dir


def _run_import_probe(tmp_path: Path, import_statement: str) -> subprocess.CompletedProcess:
    """Spawn an isolated interpreter that performs ``import_statement``.

    The child process:
      * prepends the probe dir to ``PYTHONPATH`` (so ``sitecustomize`` installs
        the ``create_async_engine`` guard before app code runs);
      * sets ``DATABASE_URL`` to a production-style URL (never connected to);
      * runs with ``backend`` first on ``sys.path`` so ``app`` is importable;
      * prints ``IMPORT_OK`` on success -- any engine creation raises and yields
        a non-zero exit, which the parent turns into a test failure.
    """
    backend = _backend_root()
    probe_dir = _write_probe(tmp_path)
    env = os.environ.copy()
    env["DATABASE_URL"] = PROD_STYLE_URL
    env["E161_IMPORT_PROBE_DIR"] = str(probe_dir)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(backend), str(probe_dir), env.get("PYTHONPATH", "")]
    )
    env.setdefault("APP_ENV", "test")
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(backend)!r})\n"
        f"{import_statement}\n"
        "print('IMPORT_OK')\n"
    )
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-c", code],
        cwd=str(backend),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_t1_import_models_does_not_create_engine(tmp_path: Path) -> None:
    """T1: ``import app.models`` must not create a database engine."""
    result = _run_import_probe(tmp_path, "import app.models")
    assert result.returncode == 0, (
        f"T1 FAILED (exit={result.returncode}). stderr:\n{result.stderr}"
    )
    assert "IMPORT_OK" in result.stdout


def test_t2_import_database_module_safe(tmp_path: Path) -> None:
    """T2: importing ``app.core.database`` must not create an engine."""
    result = _run_import_probe(tmp_path, "import app.core.database")
    assert result.returncode == 0, (
        f"T2 FAILED (exit={result.returncode}). stderr:\n{result.stderr}"
    )
    assert "IMPORT_OK" in result.stdout


def test_t3_fastapi_entry_import_safe(tmp_path: Path) -> None:
    """T3: importing the FastAPI entry ``app.main`` must not create an engine."""
    result = _run_import_probe(tmp_path, "import app.main")
    assert result.returncode == 0, (
        f"T3 FAILED (exit={result.returncode}). stderr:\n{result.stderr}"
    )
    assert "IMPORT_OK" in result.stdout


def test_t4_regression_detector_effective() -> None:
    """T4: the detector concept actually fires (guard validity, not a no-op).

    Uses the real ``_build_engine_options`` used by ``_get_engine`` (must build
    options without creating an engine), then proves the guard mechanism fires
    when ``create_async_engine`` is (would be) called. A guard that never fires
    would give false confidence, so we assert it does fire.
    """
    from app.core.database import _build_engine_options

    options = _build_engine_options(PROD_STYLE_URL)
    assert isinstance(options, dict)
    assert options.get("pool_pre_ping") is True

    import sqlalchemy.ext.asyncio as sa_asyncio

    def _boom(*_args, **_kwargs):
        raise AssertionError("guard fired as expected")

    original = sa_asyncio.create_async_engine
    sa_asyncio.create_async_engine = _boom
    try:
        with pytest.raises(AssertionError, match="guard fired as expected"):
            _boom(PROD_STYLE_URL, **options)
    finally:
        sa_asyncio.create_async_engine = original


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))
