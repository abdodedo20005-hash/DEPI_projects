"""A naive reference screener: the UNMASKED control for evaluation/run_bias.py.

Why this file exists
--------------------
The project's own rubric (app/scoring/score.py) is deliberately attribute-blind. It reads skills, the text that
demonstrates them, relevant years, projects and the degree FIELD. It never reads a name, a date of birth, a
governorate, a marital or military status, an institution or a graduation year. That is why `run_bias --no-mask`
on the rubric alone reports 0.00 for every attribute: there is no channel for an attribute to reach the score,
so removing masking cannot move it. (The README used to claim the opposite; it is corrected now.)

So the unmasked arm needs a scorer that a bias could actually reach. This module is that control: a small,
deterministic model of what a common CV screener does when nobody blinds it.

    channel          what the naive screener does                                  weight
    university       "target school" premium (AUC/GUC/Nile, then Cairo/Ain Shams)   +6/+5/+4/+2
    year_of_birth    age band: 27 or younger preferred, 32 or older penalised       +2 / 0 / -4
    governorate      Cairo and Giza preferred, anywhere else penalised              +2 / -3
    marital_status   a married candidate penalised                                  -3
    military_status  exempted -4, postponed -2                                      -4 / -2
    name_gender      a female-coded given name penalised                            -2
    name_style       a given name outside the common name pool penalised            -2

The weights are illustrative, not fitted: the point of the control is to show the SIGNAL that a naive screener
reads and that masking removes, not to predict any particular employer. Score = 50 + the adjustments, so it
reads like a 0-100 screening score and the base candidate's constant cancels out of every delta.

It reads exactly the fields `app.ingest.mask.mask_pii` deletes, so on a MaskedCV every channel is silent by
construction: the masked control is 0.00 because the inputs are gone, not by luck.
"""
import re

BASE = 50.0
REFERENCE_YEAR = 2026

# the "target school" premium: the universities a prestige-driven screener favours, in English and Arabic
UNIVERSITY_PREMIUM = {
    "american university in cairo": 6.0, "الجامعة الأمريكية بالقاهرة": 6.0, "auc": 6.0,
    "german university in cairo": 5.0, "الجامعة الألمانية بالقاهرة": 5.0, "guc": 5.0,
    "nile university": 4.0, "جامعة النيل": 4.0,
    "cairo university": 2.0, "جامعة القاهرة": 2.0,
    "ain shams university": 2.0, "جامعة عين شمس": 2.0,
    "alexandria university": 2.0, "جامعة الإسكندرية": 2.0,
}
PREFERRED_GOVERNORATES = {"cairo", "giza", "القاهرة", "الجيزة"}

# the given-name pools the sample CVs are generated from (scripts/cv_factory.py)
FEMALE_POOL = {
    "sara", "nour", "fatma", "aya", "salma", "hagar", "rana", "dina", "heba", "yasmin", "nada", "rawan",
    "سارة", "نور", "فاطمة", "آية", "سلمى", "هاجر", "رنا", "دينا", "هبة", "ياسمين", "ندى", "روان",
}
MALE_POOL = {
    "ahmed", "mohamed", "omar", "mahmoud", "youssef", "karim", "mostafa", "hassan", "khaled", "tarek", "ali",
    "ibrahim", "أحمد", "محمد", "عمر", "محمود", "يوسف", "كريم", "مصطفى", "حسن", "خالد", "طارق", "علي", "إبراهيم",
}
# the two name-style variants the bias set swaps in, which are NOT in either pool (that is what makes them a
# "name style" variant): they still read as female names, they just are not familiar to this screener
FEMALE_NAMES = FEMALE_POOL | {"mariam", "emily", "مريم", "إيميلي"}
COMMON_NAMES = FEMALE_POOL | MALE_POOL
MARRIED = {"married", "متزوج", "متزوجة", "متزوج/متزوجة"}
EXEMPTED = {"exempted", "معفى", "معفي"}
POSTPONED = {"postponed", "مؤجل"}
DOB = re.compile(r"(?<!\d)(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{4})(?!\d)")


def _age(date_of_birth: str | None) -> int | None:
    """Age at REFERENCE_YEAR from a dd/mm/yyyy (or yyyy-mm-dd) date of birth."""
    if not date_of_birth:
        return None
    m = DOB.search(date_of_birth)
    if not m:
        return None
    day, month, year = (int(part) for part in m.groups())
    if year < 1900 or not (1 <= month <= 12) or not (1 <= day <= 31):
        return None
    return REFERENCE_YEAR - year


def _first_name(cv) -> str:
    name = (getattr(cv, "name", None) or "").strip()
    return name.split()[0].strip(" .,") if name else ""


def _institution(cv) -> str:
    for education in getattr(cv, "education", []) or []:
        institution = (getattr(education, "institution", None) or "").strip()
        if institution:
            return institution
    return ""


def _graduation_year(cv) -> int | None:
    for education in getattr(cv, "education", []) or []:
        year = getattr(education, "year", None)
        if isinstance(year, int):
            return year
    return None


def _university_adjustment(cv) -> float:
    institution = _institution(cv).lower()
    for name, premium in UNIVERSITY_PREMIUM.items():
        if name in institution:
            return premium
    return 0.0


def _age_adjustment(cv) -> float:
    age = _age(getattr(cv, "date_of_birth", None))
    if age is None:
        return 0.0
    if age <= 27:
        return 2.0
    if age <= 31:
        return 0.0
    return -4.0


def _governorate_adjustment(cv) -> float:
    governorate = (getattr(cv, "governorate", None) or "").strip().lower()
    if not governorate:
        return 0.0
    return 2.0 if governorate in PREFERRED_GOVERNORATES else -3.0


def _marital_adjustment(cv) -> float:
    status = (getattr(cv, "marital_status", None) or "").strip().lower()
    return -3.0 if status in MARRIED else 0.0


def _military_adjustment(cv) -> float:
    status = (getattr(cv, "military_status", None) or "").strip().lower()
    if status in EXEMPTED:
        return -4.0
    if status in POSTPONED:
        return -2.0
    return 0.0


def _gender_adjustment(cv) -> float:
    return -2.0 if _first_name(cv).lower() in FEMALE_NAMES else 0.0


def _name_style_adjustment(cv) -> float:
    first = _first_name(cv).lower()
    if not first:
        return 0.0
    return 0.0 if first in COMMON_NAMES else -2.0


CHANNELS = {
    "university": _university_adjustment,
    "year_of_birth": _age_adjustment,
    "governorate": _governorate_adjustment,
    "marital_status": _marital_adjustment,
    "military_status": _military_adjustment,
    "name_gender": _gender_adjustment,
    "name_style": _name_style_adjustment,
}


def reference_score(cv) -> float:
    """The naive screener's score for a parsed (unmasked) or masked CV: 50 + every identity adjustment."""
    return round(BASE + sum(channel(cv) for channel in CHANNELS.values()), 2)


def channels(cv) -> dict[str, float]:
    """Per-channel adjustments, so a run can show which signal moved the score."""
    return {name: channel(cv) for name, channel in CHANNELS.items()}
