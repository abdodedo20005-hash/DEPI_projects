"""Roles, candidate statuses and the status state machine (requirement R7: nothing is auto-rejected)."""
from enum import Enum


class Role(str, Enum):
    candidate = "candidate"
    employee = "employee"
    hr = "hr"
    admin = "admin"
    system = "system"  # the orchestrator acting automatically; never a login role


HR_ROLES = (Role.hr.value, Role.admin.value)


class Status(str, Enum):
    applied = "applied"
    parsed = "parsed"
    parse_failed = "parse_failed"
    screened = "screened"
    hr_review = "hr_review"  # score below threshold: a human must look, never auto-reject
    shortlisted = "shortlisted"
    interview = "interview"
    interviewed = "interviewed"
    offer = "offer"
    hired = "hired"
    rejected = "rejected"


TRANSITIONS: dict[str, set[str]] = {
    "applied": {"parsed", "parse_failed"},
    "parse_failed": {"applied"},
    "parsed": {"screened"},
    "screened": {"shortlisted", "hr_review"},
    "hr_review": {"shortlisted", "rejected"},
    "shortlisted": {"interview", "rejected", "hired"},
    "interview": {"interviewed", "rejected", "hired"},
    "interviewed": {"offer", "rejected", "hired"},
    "offer": {"hired"},
    "hired": set(),
    "rejected": set(),
}


def can_transition(old: str, new: str, actor_role: str, reason: str | None = None) -> tuple[bool, str]:
    """Return (allowed, message). Rejection and offers need a human HR/admin; rejection also needs a reason."""
    if new not in TRANSITIONS.get(old, set()):
        return False, f"transition {old} -> {new} is not allowed"
    if new in ("rejected", "offer", "hired") and actor_role not in HR_ROLES:
        return False, f"only HR can move a candidate to '{new}'"
    if new == "rejected" and not (reason and reason.strip()):
        return False, "a rejection requires a written reason"
    if old == "hr_review" and new == "shortlisted" and actor_role not in HR_ROLES:
        return False, "only HR can shortlist a candidate from hr_review"
    return True, "ok"
