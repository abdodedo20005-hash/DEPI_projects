"""Print where the project stands, in plain text, so a human or an AI agent can orient itself in seconds.

Usage: python manage.py status            (fast: git, data, LLM config, roadmap)
       python manage.py status --tests    (also runs the test-suite and lists the specs still waiting for an owner)
Secrets are never printed: only whether a key is configured.
"""
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BRANCH_MODULE = {"ingest": "A", "scoring": "B", "rag": "C", "scheduling": "D"}
TASK = re.compile(r"^- \[(?P<done>[ xX])\] (?P<id>[A-Z]+\d+): (?P<text>.*)$")


def run(cmd: list[str], timeout: int = 600) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def parse_roadmap(text: str) -> dict[str, list[dict]]:
    """Group roadmap tasks by the letter prefix of their id (F, A, B, C, D, X)."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for line in text.splitlines():
        m = TASK.match(line.strip())
        if m:
            groups[re.match(r"[A-Z]+", m["id"]).group(0)].append(
                {"id": m["id"], "done": m["done"] != " ", "text": m["text"].split(" | ")[0]})
    return groups


def module_for_branch(branch: str) -> str:
    for key, letter in BRANCH_MODULE.items():
        if key in branch:
            return letter
    return "F"


def section_git() -> str:
    code, branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    if code != 0:
        return "GIT: not a git repository (or git is missing)"
    _, status = run(["git", "status", "--porcelain"])
    changed = [ln for ln in status.splitlines() if ln.strip()]
    _, log = run(["git", "log", "--oneline", "-5"])
    out = [f"GIT: branch={branch} | module={module_for_branch(branch)} | uncommitted files={len(changed)}"]
    out += [f"  {ln}" for ln in changed[:12]] + (["  ..."] if len(changed) > 12 else [])
    out += ["  last commits:"] + [f"    {ln}" for ln in log.splitlines()]
    return "\n".join(out), branch


def section_env() -> str:
    from app.config import settings

    db = settings.database_url.split(":", 1)[0]
    chain = [n.strip() for n in settings.llm_providers.split(",") if n.strip()]
    keys = {"groq": bool(settings.groq_api_key), "gemini": bool(settings.gemini_api_key), "openrouter": bool(settings.openrouter_api_key),
            "primary(LLM_API_KEY)": bool(settings.llm_api_key)}
    return (f".ENV: file_present={(ROOT / '.env').exists()} | database={db} | llm_provider={settings.llm_provider} | "
            f"llm_chain={chain or 'none'} | keys_configured={[k for k, v in keys.items() if v] or 'none'} | "
            f"embeddings={'fake' if settings.fake_embeddings else settings.embedding_model} | cache={'on' if settings.llm_cache_dir else 'off'}")


def section_data() -> str:
    code, out = run([sys.executable, "scripts/validate_data.py"])
    return f"DATA: {'valid' if code == 0 else 'PROBLEMS'} | " + (out.splitlines()[-1] if out else "")


def section_tests() -> str:
    code, out = run([sys.executable, "-m", "pytest", "-q", "-rx", "-p", "no:cacheprovider"])
    last = out.splitlines()[-1] if out else "no output"
    waiting = Counter(re.match(r"XFAIL (tests/[^/]+/)", ln).group(1) for ln in out.splitlines() if re.match(r"XFAIL (tests/[^/]+/)", ln))
    failed = [ln for ln in out.splitlines() if ln.startswith("FAILED") or ln.startswith("ERROR")]
    lines = [f"TESTS: {'GREEN' if code == 0 else 'RED'} | {last}"]
    lines += [f"  waiting specs: {dict(waiting)}"] if waiting else []
    lines += [f"  {ln}" for ln in failed[:8]]
    return "\n".join(lines)


def section_roadmap(module: str) -> str:
    path = ROOT / "docs/ROADMAP.md"
    if not path.exists():
        return "ROADMAP: docs/ROADMAP.md is missing"
    groups = parse_roadmap(path.read_text(encoding="utf-8"))
    out = ["ROADMAP (done/total): " + " | ".join(f"{k}: {sum(t['done'] for t in v)}/{len(v)}" for k, v in sorted(groups.items()))]
    todo = [t for t in groups.get(module, []) if not t["done"]]
    out.append(f"  next tasks for module {module}:" if todo else f"  module {module}: no open tasks")
    out += [f"    [ ] {t['id']}: {t['text']}" for t in todo[:3]]
    return "\n".join(out)


def main() -> int:
    git = section_git()
    git_text, branch = git if isinstance(git, tuple) else (git, "")
    module = module_for_branch(branch)
    print("=== TawzeefAI status ===")
    print(git_text)
    print(section_env())
    print(section_data())
    print(section_tests() if "--tests" in sys.argv else "TESTS: not run (use `python manage.py status --tests`)")
    print(section_roadmap(module))
    return 0


if __name__ == "__main__":
    sys.exit(main())
