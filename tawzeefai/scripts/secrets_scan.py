"""Secrets scan: no API key, private key or token may ever be committed.

Run it from the repo root (`python scripts/secrets_scan.py`); tests/test_security_review.py runs the same function so a
leaked key fails the suite, and CI runs the script so it fails the build too.

Only high-signal patterns are matched (provider key shapes and private-key blocks), and placeholders in `.env.example`
are allowed by design. A hit is a finding, not a guess: the output names the file and line, never the value.

The scan covers exactly what git would commit: tracked files plus untracked files that are not ignored. That is the
question the test asks ("is a secret about to be committed?"), and it is why a real key in the local `.env` - which
.gitignore keeps out of every commit - is not a finding. Without a git work tree (a plain unzip of the project) the
scan falls back to walking the directory, so a key pasted into a source file is still caught.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache", ".llm_cache", "uploads", ".idea", ".vscode"}
SKIP_SUFFIXES = {".pyc", ".zip", ".pdf", ".docx", ".png", ".jpg", ".jpeg", ".db", ".sqlite", ".ico", ".woff", ".woff2"}
MAX_BYTES = 1_000_000

PATTERNS = {
    "openai_style_key": re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "github_token": re.compile(r"\b(ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{20,})\b"),
    "slack_token": re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private_key_block": re.compile(r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "groq_key": re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
}
ALLOWED_PLACEHOLDERS = ("your-", "change-me", "example", "xxx", "<", "${", "...")


def _git_files(root: Path) -> list[Path] | None:
    """What git would commit: tracked files plus untracked files that are not ignored.

    `git ls-files --cached --others --exclude-standard` applies the repository's own ignore rules (.gitignore,
    .git/info/exclude, core.excludesFile), so the scan never has to keep a copy of them. Returns None when `root`
    is not a git work tree (or git is not installed), and the caller falls back to walking the directory.
    """
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, check=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return [root / name for name in result.stdout.decode("utf-8", "ignore").split("\0") if name]


def _candidate_files(root: Path = ROOT):
    listed = _git_files(root)
    paths = listed if listed is not None else sorted(root.rglob("*"))
    for path in paths:
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if not path.is_file() or path.suffix.lower() in SKIP_SUFFIXES:
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                continue
        except OSError:
            continue
        yield path


def scan(root: Path = ROOT) -> list[dict]:
    findings = []
    for path in _candidate_files(root):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            for name, pattern in PATTERNS.items():
                match = pattern.search(line)
                if not match:
                    continue
                value = match.group(0)
                if any(marker in line.lower() for marker in ALLOWED_PLACEHOLDERS):
                    continue
                findings.append({"file": str(path.relative_to(root)), "line": number, "kind": name,
                                 "length": len(value)})
    return findings


def main() -> int:
    findings = scan()
    for finding in findings:
        print(f"{finding['file']}:{finding['line']}: {finding['kind']} (a {finding['length']}-character value)")
    print(f"{len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
