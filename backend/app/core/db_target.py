"""Normalised database connection targets.

Two DSNs can look different while pointing at the same server (driver aliases,
credential casing, query parameters) and look identical while pointing at
different ones (``postgresql://db`` defaults to ``localhost:5432``). Comparing
raw strings is therefore unsafe in both directions.

The B3-A review (R2) found a concrete gap: the destructive-test guard validated
``TEST_DATABASE_URL`` while ``alembic/env.py`` migrated whatever
``DATABASE_URL`` happened to contain. A guard decision about one database
cannot authorise a migration of another, so both sides now compare the
*resolved* target through this module.

Only the components that decide *which database* are compared: driver family,
host, port and database name. Credentials and query parameters are excluded so
that a rotated password or an added ``ssl`` flag does not read as a different
target, and are never included in error messages.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

#: Default port per driver family, applied when the DSN omits one. Without this
#: ``postgresql://host/db`` and ``postgresql://host:5432/db`` would compare
#: unequal even though they reach the same server.
DEFAULT_PORTS: Final[dict[str, int]] = {
    "postgresql": 5432,
    "mysql": 3306,
    "mariadb": 3306,
    "sqlite": 0,
    "mssql": 1433,
    "oracle": 1521,
}


class TargetMismatchError(RuntimeError):
    """The two DSNs do not resolve to the same database."""


@dataclass(frozen=True, slots=True)
class ConnectionTarget:
    """The parts of a DSN that decide which database is reached."""

    driver: str
    host: str
    port: int
    database: str

    def describe(self) -> str:
        """Render the target without credentials, for logs and errors."""
        if self.port:
            return f"{self.driver}://{self.host}:{self.port}/{self.database}"
        return f"{self.driver}://{self.host}/{self.database}"

    def differences(self, other: ConnectionTarget) -> tuple[str, ...]:
        """Names of the components that differ, in a stable order."""
        fields = ("driver", "host", "port", "database")
        return tuple(
            name for name in fields if getattr(self, name) != getattr(other, name)
        )


def _driver_family(driver: str) -> str:
    """Collapse ``postgresql+asyncpg`` and friends to their base dialect."""
    return driver.split("+", 1)[0].lower()


def resolve_target(dsn: str) -> ConnectionTarget:
    """Parse a DSN into the components that select a database.

    Raises:
        TargetMismatchError: the DSN cannot be parsed or names no database.
    """
    if not dsn or not dsn.strip():
        raise TargetMismatchError("a database DSN is required")

    # urlsplit needs a scheme it recognises; ``postgresql+asyncpg`` is not a
    # registered scheme for the stdlib, so the split is done on the raw string.
    parts = urlsplit(dsn.strip())
    if not parts.scheme:
        raise TargetMismatchError("the database DSN has no scheme")

    driver = _driver_family(parts.scheme)
    host = (parts.hostname or "").lower()
    database = (parts.path or "").lstrip("/")

    # ``sqlite:///file.db`` carries the database in the path and has no host.
    if driver == "sqlite":
        return ConnectionTarget(
            driver=driver, host="", port=0, database=database or ":memory:"
        )

    if not host:
        # An omitted host means the driver default, which is the local socket.
        host = "localhost"
    if not database:
        raise TargetMismatchError("the database DSN names no database")

    port = parts.port
    if port is None:
        port = DEFAULT_PORTS.get(driver, 0)

    return ConnectionTarget(
        driver=driver, host=host, port=port, database=database
    )


def assert_same_target(reference: str, candidate: str, *, context: str) -> ConnectionTarget:
    """Require two DSNs to resolve to the same database.

    Args:
        reference: the DSN a guard has already verified.
        candidate: the DSN the caller is about to use.
        context: short label naming the candidate, used in the message.

    Raises:
        TargetMismatchError: any of driver, host, port or database differs.
    """
    expected = resolve_target(reference)
    actual = resolve_target(candidate)
    differing = expected.differences(actual)
    if differing:
        raise TargetMismatchError(
            f"{context} does not match the verified test database: "
            f"{', '.join(differing)} differ "
            f"(verified {expected.describe()}, got {actual.describe()})"
        )
    return expected
