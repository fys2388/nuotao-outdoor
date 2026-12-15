"""Shared pytest fixtures for the backend test suite."""

import asyncio
import importlib.util
import logging
import os
import sys
import types
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

logger = logging.getLogger(__name__)

# --- Migration 0076 import hook (F-3 test-collection fix) ------------------- #
# ``backend/alembic/versions/0076_first_batch_20_products.py`` starts with a
# digit, so it is not a valid Python module name and cannot be resolved by the
# normal ``from alembic.versions import _0076_first_batch_20_products`` the
# batch-selection tests use. The migration's own ``from alembic import op`` is a
# module-level proxy, so the file loads fine via importlib (verified: PRODUCTS
# loads with 20 entries) as long as the *installed* alembic — not a shadowing
# backend/alembic package — provides ``op``.
#
# Register the real migration module under the underscore alias the tests
# import, loaded from the actual migration source (never stubbed/mocked), so
# the data-integrity assertions run against the genuine PRODUCTS list.
try:  # pragma: no cover - best-effort import hook for the migration tests
    _REAL_ALEMBIC = importlib.import_module("alembic")
    _MIGRATION_FILENAME = "0076_first_batch_20_products.py"
    _MIGRATION_ALIAS = "_0076_first_batch_20_products"
    _MIGRATION_PATH = Path(__file__).resolve().parents[1] / "alembic" / "versions" / _MIGRATION_FILENAME
    if _MIGRATION_PATH.is_file():
        _migration_spec = importlib.util.spec_from_file_location(
            _MIGRATION_ALIAS, _MIGRATION_PATH
        )
        _migration_module = importlib.util.module_from_spec(_migration_spec)
        sys.modules[_MIGRATION_ALIAS] = _migration_module
        _migration_spec.loader.exec_module(_migration_module)
        # Expose as alembic.versions.<alias> so ``from alembic.versions import
        # <alias>`` resolves without creating a shadowing backend/alembic package.
        _versions_pkg = sys.modules.get("alembic.versions")
        if _versions_pkg is None:
            _versions_pkg = types.ModuleType("alembic.versions")
            _versions_pkg.__path__ = []  # mark as package
            sys.modules["alembic.versions"] = _versions_pkg
            _REAL_ALEMBIC.versions = _versions_pkg
        _versions_pkg._0076_first_batch_20_products = _migration_module
except Exception as _hook_error:  # collection must not hard-fail if hook can't set up
    logger.warning(
        "Migration 0076 import hook could not register %s: %s — the "
        "batch-selection migration data-integrity tests will fail collection.",
        _MIGRATION_FILENAME,
        _hook_error,
    )
# --------------------------------------------------------------------------- #

from app.api.v1.endpoints.auth import get_current_user, get_current_workspace_id
from app.core.database import Base, get_db
from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.main import app
from app.models.order_status_history import OrderStatusHistory
from app.models.user import User
from app.schemas.user import UserResponse


@pytest.fixture()
async def db_engine():
    """Engine for the test database.

    Defaults to in-memory SQLite so the suite needs no external service. When
    ``TEST_DATABASE_URL`` is set the same fixtures run against that PostgreSQL
    database, which is how the persistence- and concurrency-sensitive cases are
    verified. The schema is recreated per test either way, so the two modes stay
    isolated.
    """
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        engine = create_async_engine(url)
        async with engine.begin() as conn:
            # Recreate the schema rather than dropping tables: several tables
            # carry triggers and cross-table constraints that make a plain
            # drop_all fail, and order_status_history rejects TRUNCATE.
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            # Migration 0098 adds UNIQUE (workspace_id, id) so the composite
            # foreign key from order_status_history resolves, but create_all
            # only emits what the models declare. Create everything except that
            # table, add the constraint, then create the dependent table.
            without_history = [
                table
                for table in Base.metadata.sorted_tables
                if table.name != "order_status_history"
            ]
            await conn.run_sync(
                lambda sync_conn: Base.metadata.create_all(
                    sync_conn, tables=without_history
                )
            )
            await conn.execute(
                text(
                    "ALTER TABLE orders ADD CONSTRAINT "
                    "uq_orders_workspace_id_id UNIQUE (workspace_id, id)"
                )
            )
            await conn.run_sync(
                lambda sync_conn: Base.metadata.create_all(
                    sync_conn, tables=[OrderStatusHistory.__table__]
                )
            )
    else:
        engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            poolclass=StaticPool,
        )
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture()
async def db_session(db_engine):
    """Async session bound to the in-memory SQLite database."""
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest.fixture()
def client() -> TestClient:
    """TestClient for endpoints that do not need the database."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def api_client(db_session):
    """TestClient with get_db overridden to the in-memory SQLite session.

    Seeds a real, active admin User row so the procurement approval choke point
    (M4.2.0-R2) can verify the approver against the users table — the service
    layer independently loads the authenticated user and checks it is active
    with an admin/operator role. The override returns that real user id.
    """
    import hashlib

    def _hash(pw: str) -> str:
        return hashlib.sha256(pw.encode()).hexdigest()

    async def _seed_admin() -> User:
        admin = User(
            id=uuid4(),
            username="admin",
            email="admin@example.com",
            hashed_password=_hash("x"),
            role="admin",
            is_active=True,
        )
        db_session.add(admin)
        await db_session.commit()
        await db_session.refresh(admin)
        return admin

    admin_row = asyncio.run(_seed_admin())

    async def override_get_db():
        yield db_session

    admin = UserResponse(
        id=str(admin_row.id),
        username=admin_row.username,
        email=admin_row.email,
        role=admin_row.role,
        is_active=admin_row.is_active,
        created_at=datetime.now(UTC),
    )

    def override_current_user() -> UserResponse:
        return admin

    def override_workspace_id() -> UUID:
        return DEFAULT_WORKSPACE_ID

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_current_user
    app.dependency_overrides[get_current_workspace_id] = override_workspace_id
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_db, None)
    if app.dependency_overrides.get(get_current_user) is override_current_user:
        app.dependency_overrides.pop(get_current_user, None)
    if app.dependency_overrides.get(get_current_workspace_id) is override_workspace_id:
        app.dependency_overrides.pop(get_current_workspace_id, None)


@pytest.fixture(autouse=True)
def _default_actor_provider_body() -> None:
    """Business tests default to the body actor provider.

    Staging config sets ACTOR_PROVIDER=header in backend/.env; identity
    tests opt into the JWT/header path by explicitly setting
    ``actor_provider=header`` on the settings singleton. This fixture keeps
    the pre-M5.14 business tests (state machines, pilot, supply chain,
    runtime) running under their original body-actor semantics.
    """
    from app.core.config import get_settings

    get_settings().actor_provider = "body"
    yield


@pytest.fixture(autouse=True)
def _memory_queue_backend() -> None:
    """Force the in-memory task queue backend for all tests (no Redis)."""
    from app.core.config import get_settings
    from app.services import task_queue

    get_settings().task_queue_backend = "memory"
    task_queue.reset_queue_backend_cache()
    yield
    task_queue.reset_queue_backend_cache()


@pytest.fixture(autouse=True)
def _restore_runtime_settings() -> None:
    """Restore M5 runtime settings to their configured defaults per test.

    Runtime tests mutate the settings singleton (reclaim idle, heartbeat
    timeout, dedup TTL, ...); without a restore these leak across tests and
    change dedup/health semantics. Defaults come from a fresh Settings
    instance so cross-file leaks are repaired too.
    """
    from app.core.config import Settings, get_settings

    defaults = Settings()
    settings = get_settings()
    keys = (
        "task_queue_reclaim_idle_ms",
        "task_queue_reconcile_idle_seconds",
        "task_queue_dedup_ttl_seconds",
        "worker_heartbeat_timeout_seconds",
        "worker_heartbeat_interval_seconds",
        "worker_registry_ttl_seconds",
        # LLM gateway tests mutate these on the settings singleton; without a
        # restore the fake keys leak into readiness/other checks.
        "openai_api_key",
        "deepseek_api_key",
        "llm_provider",
        "llm_fallback_provider",
        "database_url",
        "redis_url",
    )
    yield
    for key in keys:
        setattr(settings, key, getattr(defaults, key))


@pytest.fixture()
async def _p025a_product(db_session):
    """P0-2.5A: single Product candidate fixture for pipeline verification.

    Seeds one Product candidate (workspace=DEFAULT_WORKSPACE_ID) with
    candidate_status='candidate' — the state CANDIDATE_READY requires to start
    the factory workflow. The human PRODUCT_DECISION approval (which promotes
    candidate_status to approved/winner) is simulated in the test module.
    External writes are mocked; this fixture only creates a local entity — no
    real external connection.
    """
    from app.core.workspace import DEFAULT_WORKSPACE_ID
    from app.models.product import Product

    # Pre-seed a gate-compliant listing_data so LISTING_BUILD sees
    # meta.listing_data already present (idempotent PASS, skipping the real
    # _generate_listing_data whose signature the orchestrator calls with only
    # product_info) and LISTING_GATE evaluates authentic, review-free data.
    # Mirrors the real flow where listing data is prepared before the factory.
    compliant_listing = {
        "name": "P0-2.5A Probe Camping Headlamp Pro - NuotaoTest",
        "title": "P0-2.5A Probe Camping Headlamp Pro - NuotaoTest",
        "sku": None,  # set below once sku is known
        "regular_price": "39.00",
        "price": "39.00",
        "data_source": "1688_open_api",
        "main_image": "https://mock.example/hero.jpg",
        "bullet_points": ["USB rechargeable", "300 lumen output"],
        "description": ("Mock English long description for integration verification. " * 12),
    }
    meta = {
        "regular_price": "39.00",
        "purchase_cost": "10.00",
        "retail_price": "39.00",
        "listing_data": compliant_listing,
    }
    product = Product(
        workspace_id=DEFAULT_WORKSPACE_ID,
        sku=f"NTO-P025A-{uuid4().hex[:6].upper()}",
        name="P0-2.5A Probe Camping Headlamp Pro",
        description="USB rechargeable 300lm headlamp (integration verification)",
        category="outdoor-lighting",
        brand="NuotaoTest",
        candidate_status="candidate",
        source="1688",
        source_url="https://detail.1688.com/offer/999888777.html",
        source_offer_id="999888777",
        target_market="US",
        weight_kg=0.3,
        dimensions={"length": 8, "width": 5, "height": 4},
        meta=meta,
        tags=["test"],
        attributes={},
    )
    # sku is generated above; sync it into the pre-seeded listing_data
    compliant_listing["sku"] = product.sku
    db_session.add(product)
    await db_session.commit()
    await db_session.refresh(product)
    return product
