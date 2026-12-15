import subprocess
import sys
from pathlib import Path

from scripts.project_status import module_for_branch, parse_roadmap

ROOT = Path(__file__).resolve().parent.parent


def test_roadmap_parser_groups_by_prefix_and_reads_checkboxes():
    text = "- [x] F1: done thing | a | b\n- [ ] B1: open thing | file | done\n- [ ] B2: another\nnot a task\n"
    groups = parse_roadmap(text)
    assert [t["id"] for t in groups["B"]] == ["B1", "B2"] and groups["F"][0]["done"] and not groups["B"][0]["done"]
    assert groups["B"][0]["text"] == "open thing"


def test_branch_names_map_to_modules():
    assert module_for_branch("feature/ingest") == "A" and module_for_branch("feature/rag") == "C"
    assert module_for_branch("main") == "F" and module_for_branch("chore/x") == "F"


def test_the_real_roadmap_has_tasks_for_every_module():
    groups = parse_roadmap((ROOT / "docs/ROADMAP.md").read_text(encoding="utf-8"))
    assert {"F", "A", "B", "C", "D", "X"} <= set(groups)


def test_status_command_runs_and_never_prints_secrets():
    out = subprocess.run([sys.executable, "manage.py", "status"], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and "=== TawzeefAI status ===" in out.stdout and "ROADMAP" in out.stdout
    assert "api_key" not in out.stdout.lower().replace("llm_api_key)", "")
