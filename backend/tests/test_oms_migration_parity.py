"""Schema parity: the model set and the migration set must not drift silently.

The ``operation_logs`` gap is the reason this exists: the model was registered
but no migration created the table, so a database built from migrations alone
lacked it while tests (which build from models) stayed green.

These tests do not need a database. They check the parts that can be checked
statically — that the table is registered, that the revision exists and chains
correctly, and that the drift detector reports what it should. The live
comparison is ``scripts/check_schema_parity.py``, run in CI against a real
PostgreSQL database.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
VERSIONS = BACKEND / "alembic" / "versions"


def _load_parity_module():
    spec = importlib.util.spec_from_file_location(
        "check_schema_parity", BACKEND / "scripts" / "check_schema_parity.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


parity = _load_parity_module()


def test_operation_logs_is_registered_on_metadata():
    """A4/A5: the model must reach Base.metadata through the package."""
    import app.models  # noqa: F401
    from app.core.database import Base

    assert "operation_logs" in Base.metadata.tables


def test_operation_log_model_is_exported_from_the_package():
    """A5: importing the model package alone must register the table."""
    import app.models
    from app.core.database import Base

    assert "operation_logs" in Base.metadata.tables
    assert hasattr(app.models, "OperationLog")
    assert "OperationLog" in app.models.__all__


def test_migration_0100_exists_and_chains_onto_0099():
    """A1: the new revision must sit directly on top of 0099."""
    path = VERSIONS / "0100_operation_logs.py"
    assert path.exists(), "migration 0100_operation_logs.py is missing"

    source = path.read_text(encoding="utf-8")
    assert re.search(r'^revision\s*=\s*"0100"', source, re.M)
    assert re.search(r'^down_revision\s*=\s*"0099"', source, re.M)
    assert "operation_logs" in source


def test_migration_0100_creates_the_five_model_indexes():
    """A4: every ``index=True`` on the model needs a matching index."""
    source = (VERSIONS / "0100_operation_logs.py").read_text(encoding="utf-8")
    for column in ("operation_type", "module", "target_id", "status", "created_at"):
        assert f"ix_operation_logs_{column}" in source, column


def test_unknown_model_only_drift_is_reported():
    """B8 negative case: a fabricated gap must not be silently accepted."""
    known, unknown, _, _ = parity.compute_drift(
        {"operation_logs", "brand_new_table"}, {"alembic_version"}
    )
    assert "brand_new_table" in unknown
    assert known == []


def test_unknown_migration_only_drift_is_reported():
    """B8 negative case, other direction."""
    _, _, known, unknown = parity.compute_drift(
        set(), {"alembic_version", "legacy_orphan_table"}
    )
    assert "legacy_orphan_table" in unknown
    assert known == []


def test_known_drift_is_classified_as_known():
    """The allow-list entries are reported as known, not as failures."""
    known, unknown, _, _ = parity.compute_drift(
        set(parity.MODEL_ONLY_ALLOWED), set(parity.MIGRATION_ONLY_ALLOWED)
    )
    assert set(known) == set(parity.MODEL_ONLY_ALLOWED)
    assert unknown == []


def test_bookkeeping_table_is_not_drift():
    """alembic_version is owned by alembic, never an ORM model."""
    known, unknown, known_migration, unknown_migration = parity.compute_drift(
        {"orders"}, {"orders", "alembic_version"}
    )
    assert unknown == [] and unknown_migration == []
    assert known == [] and known_migration == []


def test_every_allow_entry_states_a_reason():
    """An allow-list entry without a reason is a silenced failure."""
    for table, reason in parity.MODEL_ONLY_ALLOWED.items():
        assert reason.strip(), f"{table} has no reason"
    for table, reason in parity.MIGRATION_ONLY_ALLOWED.items():
        assert reason.strip(), f"{table} has no reason"


def test_operation_logs_is_not_in_any_allow_list():
    """B4: the gap is fixed, so it must not be excused by the allow-list."""
    assert "operation_logs" not in parity.MODEL_ONLY_ALLOWED
    assert "operation_logs" not in parity.MIGRATION_ONLY_ALLOWED
