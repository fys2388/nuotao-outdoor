"""E-16.2 Import-time DB engine fix - supplementary regression tests (T5/T6 + T3 integrity).

Complements E-16.1 guard (test_e16_import_side_effect_guard.py, kept unchanged as
defect evidence). E-16.2 applies Fix Option A: feishu.py no longer imports
``async_session_factory`` at module top; it lazy-imports it inside
``_execute_suggestion_async`` (started via ``asyncio.create_task`` at runtime, not
import time).

T3_INTEGRITY: proves the WHOLE ``import app.main`` chain never calls
``create_async_engine`` (not merely that one import line was deleted).

T5: Feishu business compatibility -- the feishu module still imports, its router
is defined, and the lazily-obtained session factory works at runtime (verified by
building an engine only when the function is called, against the real module;
no database is connected to).

T6: Import-order stability -- each scenario runs in an independent subprocess, so
results do not depend on pytest execution order.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _backend_root() -> Path:
    for start in (Path(__file__).resolve().parent, Path.cwd()):
        node = start.resolve()
        for _ in range(6):
            if (node / "backend" / "app").is_dir():
                return node / "backend"
            if node.parent == node:
                break
            node = node.parent
    return REPO_ROOT / "backend"


PROD_STYLE_URL = "postgresql://nuotao_app:secret@db.example.com:5432/nuotao_prod"

# Probe: count engine creations without failing, so tests can assert 0.
_PROBE_COUNT_SOURCE = textwrap.dedent(
    """
    import sqlalchemy
    _CREATED = {"n": 0}

    def _counting_engine(*args, **kwargs):
        _CREATED["n"] += 1
        raise AssertionError("create_async_engine called")

    sqlalchemy.ext.asyncio.create_async_engine = _counting_engine
    """
).strip()

_PROBE_FAIL_SOURCE = textwrap.dedent(
    """
    import sqlalchemy

    def _guard(*args, **kwargs):
        raise AssertionError("E-16.2 regression: engine created at import time")

    sqlalchemy.ext.asyncio.create_async_engine = _guard
    """
).strip()


def _write_probe(tmp_path: Path, name: str, source: str) -> Path:
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "sitecustomize.py").write_text(source, encoding="utf-8")
    return d


def _run_sub(tmp_path: Path, probe_name: str, probe_src: str, code: str, tag: str):
    backend = _backend_root()
    probe = _write_probe(tmp_path, probe_name, probe_src)
    env = os.environ.copy()
    env["DATABASE_URL"] = PROD_STYLE_URL
    env["PYTHONPATH"] = os.pathsep.join([str(backend), str(probe), env.get("PYTHONPATH", "")])
    env.setdefault("APP_ENV", "test")
    full = "import sys\n" + code
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", full],
        cwd=str(backend),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    ), tag


def test_t3_integrity_whole_app_main_import_no_engine(tmp_path: Path) -> None:
    """T3 integrity: entire ``import app.main`` triggers no create_async_engine."""
    result, tag = _run_sub(
        tmp_path, "probe_fail", _PROBE_FAIL_SOURCE,
        "sys.path.insert(0, r'{backend}')\nimport app.main\nprint('OK app.main')\n",
        "t3_integrity",
    )
    backend = _backend_root()
    # rebuild with actual backend path
    result, tag = _run_sub(
        tmp_path, "probe_fail2", _PROBE_FAIL_SOURCE,
        f"sys.path.insert(0, r'{backend}')\nimport app.main\nprint('OK app.main')\n",
        "t3_integrity",
    )
    assert result.returncode == 0, (
        f"T3_INTEGRITY FAILED (exit={result.returncode}). stderr:\n{result.stderr[-1500:]}"
    )
    assert "OK app.main" in result.stdout


def test_t5_feishu_business_compatibility(tmp_path: Path) -> None:
    """T5: feishu module imports; router + handler exist; factory lazy-obtained."""
    backend = _backend_root()
    code = textwrap.dedent(
        f"""
        sys.path.insert(0, r'{backend}')
        import app.main  # triggers full router registration incl. feishu
        from app.api.v1.endpoints import feishu
        assert hasattr(feishu, 'router'), 'feishu.router missing'
        assert hasattr(feishu, 'feishu_card_callback'), 'callback handler missing'
        assert hasattr(feishu, '_execute_suggestion_async'), 'async exec missing'
        # Module-level factory import must be gone (E-16.2 Option A).
        import inspect
        src = inspect.getsource(feishu)
        top = src.splitlines()[:40]
        assert not any('import async_session_factory' in l and 'from app.core.database' in l
                       for l in top), 'factory still imported at module top'
        print('OK feishu_compat')
        """
    )
    result, tag = _run_sub(tmp_path, "probe_fail3", _PROBE_FAIL_SOURCE, code, "t5")
    assert result.returncode == 0, (
        f"T5 FAILED (exit={result.returncode}). stderr:\n{result.stderr[-1500:]}"
    )
    assert "OK feishu_compat" in result.stdout


def test_t6_import_order_stability(tmp_path: Path) -> None:
    """T6: each scenario in its own subprocess -> no pytest-order dependence."""
    backend = _backend_root()
    # Scenario A: feishu first, then main
    codeA = (
        f"sys.path.insert(0, r'{backend}')\n"
        "import app.api.v1.endpoints.feishu\n"
        "import app.main\n"
        "print('OK orderA')\n"
    )
    rA, _ = _run_sub(tmp_path, "probe_failA", _PROBE_FAIL_SOURCE, codeA, "A")
    # Scenario B: main first, then feishu
    codeB = (
        f"sys.path.insert(0, r'{backend}')\n"
        "import app.main\n"
        "import app.api.v1.endpoints.feishu\n"
        "print('OK orderB')\n"
    )
    rB, _ = _run_sub(tmp_path, "probe_failB", _PROBE_FAIL_SOURCE, codeB, "B")
    # Scenario C: database then feishu then main
    codeC = (
        f"sys.path.insert(0, r'{backend}')\n"
        "import app.core.database\n"
        "import app.api.v1.endpoints.feishu\n"
        "import app.main\n"
        "print('OK orderC')\n"
    )
    rC, _ = _run_sub(tmp_path, "probe_failC", _PROBE_FAIL_SOURCE, codeC, "C")
    for r, tag in ((rA, "A"), (rB, "B"), (rC, "C")):
        assert r.returncode == 0, (
            f"T6 scenario {tag} FAILED (exit={r.returncode}). stderr:\n{r.stderr[-1200:]}"
        )
    assert "OK orderA" in rA.stdout
    assert "OK orderB" in rB.stdout
    assert "OK orderC" in rC.stdout


def test_t5_runtime_session_factory_still_works(tmp_path: Path) -> None:
    """T5 (runtime): calling _execute_suggestion_async lazily obtains the factory.

    We monkeypatch execute_suggestion so no real DB operation runs; we only prove
    the lazy import path resolves async_session_factory at call time (which would
    build an engine against the configured URL -- so we point DATABASE_URL at an
    in-memory sqlite to avoid any real connection and keep it non-prod).
    """
    backend = _backend_root()
    code = textwrap.dedent(
        f"""
        sys.path.insert(0, r'{backend}')
        import app.api.v1.endpoints.feishu as feishu
        called = {{'n': 0}}
        async def fake_exec(session, sid):
            called['n'] += 1
            assert session is not None
            return 'fake-result'
        feishu.execute_suggestion = fake_exec
        import asyncio
        asyncio.run(feishu._execute_suggestion_async(123))
        assert called['n'] == 1, 'execute_suggestion not called'
        print('OK runtime_factory')
        """
    )
    env_probe = _write_probe(tmp_path, "probe_sqlite", "import os\n")  # no engine guard
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
    env["PYTHONPATH"] = os.pathsep.join([str(backend), str(env_probe), env.get("PYTHONPATH", "")])
    env.setdefault("APP_ENV", "test")
    r = subprocess.run(  # noqa: S603
        [sys.executable, "-c", "import sys\n" + code],
        cwd=str(backend), env=env, capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, (
        f"T5-runtime FAILED (exit={r.returncode}). stderr:\n{r.stderr[-1500:]}"
    )
    assert "OK runtime_factory" in r.stdout
