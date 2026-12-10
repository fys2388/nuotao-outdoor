#!/usr/bin/env python3
"""Pre-commit guard: refuse to commit environment files or obvious secrets.

Complements gitleaks. Gitleaks catches real secret VALUES; this hook catches
the FILE TYPES that must never leave the machine even when they contain only
placeholders - because the next developer will paste real values in.

Usage: pre-commit passes the staged filenames as arguments.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Files that must never be committed.
DENY_EXACT = {
    ".env",
    ".env.local",
    ".env.staging",
    ".env.production",
    "_local_dev.env",
}

DENY_SUFFIX = (".env",)

# .env.example and *.example are the documented templates and are allowed.
ALLOW_EXACT = {".env.example", ".env.production.example"}

# Audited prose documents (Markdown etc.) are documentation, not credential
# file types. A security/acceptance report may legitimately reference
# "credential"/"secret" in its filename (e.g. HISTORICAL_CREDENTIAL_CLOSURE_
# MATRIX.md) while containing only cross-references - never real secret
# values. Real secret VALUES are caught by gitleaks + detect-secrets, so the
# DENY_NAME_GLOBS patterns must not block these documentation formats.
DOC_TEXT_EXEMPT_SUFFIX = (".md", ".mdx", ".rst", ".adoc")

# File names that look like secret dumps.
DENY_NAME_GLOBS = (
    "*secret*.txt",
    "*token*.txt",
    "*credential*",
    "server_credentials.txt",
    "webhook_secret.txt",
    "feishu_config.txt",
    "*.pem",
    "*.p12",
    "*.key",
    "id_rsa",
    "id_ed25519",
)


def _matches_name(path: Path) -> bool:
    import fnmatch

    name = path.name
    # Pure-text documentation formats are audited prose, not credential file
    # types. Skip the DENY_NAME_GLOBS check for them (content safety is still
    # enforced by gitleaks + detect-secrets).
    if name.lower().endswith(DOC_TEXT_EXEMPT_SUFFIX):
        return False
    for pattern in DENY_NAME_GLOBS:
        if fnmatch.fnmatch(name.lower(), pattern.lower()):
            return True
    return False


def main(argv: list[str]) -> int:
    offenders: list[str] = []
    for raw in argv:
        path = Path(raw)
        try:
            rel = str(path.relative_to(Path.cwd()))
        except ValueError:
            rel = str(path)

        if rel in ALLOW_EXACT:
            continue  # documented template, safe to commit

        if rel in DENY_EXACT:
            offenders.append(rel)
            continue

        if _matches_name(path):
            offenders.append(rel)
            continue

        # Any file whose name ends in .env (e.g. backend/.env, frontend/.env).
        if path.name.endswith(DENY_SUFFIX) and rel not in ALLOW_EXACT:
            offenders.append(rel)

    if not offenders:
        return 0

    print("ERROR: the following environment/secret files must never be committed:")
    for rel in offenders:
        print(f"  - {rel}")
    print(
        "\nPut real values in a local .env (see .env.example) and add it to "
        ".gitignore. If you really need a new template, name it *.example."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
