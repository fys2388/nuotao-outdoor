#!/usr/bin/env python3
"""Refuse to commit a real ``.env`` file (keep the template ones).

Why this exists: the ``no-env-commits`` pre-commit hook was configured in
``.pre-commit-config.yaml`` but the referenced script
(``scripts/security/check_no_env_in_commit.py``) was never committed, so the
hook failed on *every* commit with ``FileNotFoundError`` - a project
configuration defect, not a real leak in any file.

This minimal implementation restores the intended detection capability without
disabling the security gate:

1. Receives the staged filenames from pre-commit (``pass_filenames: true``).
2. FAILS (exit 1) if any staged file is a real ``.env`` - i.e. a file whose
   basename is exactly ``.env`` (real secrets), which must never be committed.
3. PASSES (exit 0) for the legitimate templates the repo tracks
   (``.env.example``, ``backend/.env.production.template``, and any
   ``.env.<suffix>`` such as ``.env.production``), which are intentionally
   committed as configuration references.
4. PASSES when no ``.env`` file is staged.

The real-secret target is the exact basename ``.env``.  Templates keep a
distinguishing suffix (``.example`` / ``.template`` / ``.production``) and are
allowed through.  If a project later wants a stricter allowlist, tighten
ALLOWED_BASENAMES here.
"""

from __future__ import annotations

import sys

# Default-deny: block .env / .env.<suffix> unless it carries an explicit
# template marker.  Variants like ".env.local" carry real secrets and must be
# blocked, while ".env.example" / ".env.<x>.template" are tracked references.
TEMPLATE_MARKERS = (".example", ".template", ".sample")


def is_real_env(basename: str) -> bool:
    """True if ``basename`` is a real-secret ``.env`` file (block by default).

    Default-deny policy: any ``.env`` / ``.env.<suffix>`` basename is treated as
    a real environment file and BLOCKED, because variants like ``.env.local``
    carry real secrets.  Only files with an explicitly TEMPLATE suffix are
    allowed through:

    - BLOCKED (real secrets): ``.env`` / ``.env.local`` / ``.env.dev`` /
      ``.env.production`` (no ``.template`` marker) / ``backend/.env``
    - ALLOWED (templates): ``.env.example`` / ``.env.<x>.template`` /
      ``.env.sample``
    """
    if not basename.startswith(".env"):
        return False
    # Bare ".env" and ".env.<anything>" are candidates; only allow the ones
    # carrying an explicit template marker.
    for marker in TEMPLATE_MARKERS:
        if basename == ".env" + marker or basename.endswith(marker):
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        # No staged filenames passed -> nothing to check.
        return 0
    blocked = []
    for path in args:
        basename = path.replace("\\", "/").rsplit("/", 1)[-1]
        if is_real_env(basename):
            blocked.append(path)
    if blocked:
        print(
            "no-env-commits: refusing to commit real .env file(s):\n  "
            + "\n  ".join(blocked)
            + "\nReal-secret .env files must not be committed.  Use the tracked "
            "templates (.env.example / .env.production.template / .env.<suffix>) "
            "for configuration references."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
