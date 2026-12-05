#!/usr/bin/env python3
"""Refuse to commit a real ``.env`` file (keep the tracked templates).

Why this exists: the ``no-env-commits`` pre-commit hook was configured in
``.pre-commit-config.yaml`` but the referenced script
(``scripts/security/check_no_env_in_commit.py``) was never committed, so the
hook failed on *every* commit with ``FileNotFoundError`` - a project
configuration defect, not a real leak in any file.

Detection policy (default-deny, case-insensitive):

1. Receives the staged filenames from pre-commit (``pass_filenames: true``).
   Only *staged* paths are inspected - unstaged working-tree files are ignored.
2. The "env family" is matched CASE-INSENSITIVELY so that ``.ENV`` / ``.Env``
   cannot slip past a case-sensitive check:
   - ``.env`` and any ``.env.<suffix>`` (e.g. ``.env.local`` / ``.env.dev`` /
     ``.env.production``), and
   - the non-dot variants ``env`` / ``env.<suffix>`` (e.g. ``env.local``) that
     some tooling creates without a leading dot.
   All of these are BLOCKED unless they are a clean tracked template.
3. Template allow-list is PRECISE: a file is allowed only if, after lowering
   case, it ends exactly with a template marker (``.example`` / ``.template`` /
   ``.sample``) AND the stem before that marker is a clean ``.env`` /
   ``.env.<...>`` name free of disguise segments (``.local`` / ``.bak`` /
   ``.orig`` / ``.save`` / ``.old`` / ``.backup`` / ``.tmp``).
   - ALLOWED: ``.env.example`` / ``.env.sample`` / ``.env.production.template``
   - BLOCKED (disguised): ``.env.example.bak`` / ``.env.local.example`` /
     ``.env.template.bak`` / ``.env.sample.bak``
4. PASSES (exit 0) when no real ``.env`` file is staged.

Authorized under NUOTAO-CICD-P1-G2-HOOK-RESTORE / -R2.
"""

from __future__ import annotations

import sys

# Template markers: a file is only allowed if it ends EXACTLY with one of these
# and its stem is a clean ".env" / ".env.<...>" name (see SUSPECT_SEGMENTS).
TEMPLATE_MARKERS = (".example", ".template", ".sample")

# Disguise segments: if a template-candidate stem contains any of these, it is
# treated as a disguised real-secret file and BLOCKED (e.g. ".env.local.example",
# ".env.example.bak" style names). Applied to the lower-cased stem.
SUSPECT_SEGMENTS = (
    ".local",
    ".bak",
    ".orig",
    ".save",
    ".old",
    ".backup",
    ".tmp",
)


def is_real_env(basename: str) -> bool:
    """True if ``basename`` is a real-secret env file (default-deny).

    Matching is case-insensitive (``.ENV`` / ``.Env`` / ``.env`` all match) and
    covers both the dotfile family (``.env`` / ``.env.<suffix>``) and the
    non-dot variants some tools create (``env`` / ``env.<suffix>`` such as
    ``env.local``).

    - BLOCKED (real secrets): ``.env`` / ``.ENV`` / ``.env.local`` /
      ``env.local`` / ``.env.dev`` / ``.env.production`` /
      ``.env.example.bak`` / ``.env.local.example`` / ``backend/.env``
    - ALLOWED (clean tracked templates): ``.env.example`` / ``.env.sample`` /
      ``.env.production.template``
    """
    name = basename.lower()

    # Env family: dotfile form and the non-dot "env." / bare "env" form.
    is_env_family = name.startswith(".env") or name.startswith("env.")
    if not is_env_family and name != "env":
        return False

    # Bare ".env" / "env" (any case) is always a real-secret target.
    if name in (".env", "env"):
        return True

    # Template allow-list: only a clean template stem is allowed through.
    for marker in TEMPLATE_MARKERS:
        if name.endswith(marker):
            stem = name[: -len(marker)]
            clean_template = stem == ".env" or (
                stem.startswith(".env.")
                and not any(s in stem for s in SUSPECT_SEGMENTS)
            )
            return not clean_template

    # No template marker at all -> real-secret env file.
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
