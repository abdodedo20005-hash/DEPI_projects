"""Module A, step 4: blind screening (R5). Remove everything that identifies a person or could drive bias.

Contract: app.contracts.mask_pii(ParsedCV) -> MaskedCV.
Removed from fields AND from the free text (raw_text, bullets, projects): name, email, phone, date of birth / age,
gender, marital and military status, nationality, religion, governorate / city, links, and the institution NAME
(education keeps degree + field only; graduation years are removed everywhere; for jobs the structured
fields keep only `years`, while the free text keeps the job date ranges because experience is job-relevant).
Strategy: (1) delete label lines ("Date of birth: ..."), (2) replace the values the parser found, (3) regex and
gazetteers (emails, phones, dates, Egyptian universities and governorates in English and Arabic) as a safety net.
"""
import re

from app.contracts import Education, Experience, MaskedCV, ParsedCV

GOVERNORATES = [
    "Cairo", "Giza", "Alexandria", "Qalyubia", "Qalubia", "Gharbia", "Dakahlia", "Daqahlia", "Sharqia", "Sharkia",
    "Monufia", "Menoufia", "Beheira", "Kafr El Sheikh", "Kafr El-Sheikh", "Damietta", "Port Said", "Ismailia", "Suez",
    "North Sinai", "South Sinai", "Fayoum", "Faiyum", "Beni Suef", "Minya", "Minia", "Assiut", "Asyut", "Sohag", "Suhag",
    "Qena", "Luxor", "Aswan", "Red Sea", "New Valley", "Matrouh",
    "القاهرة", "الجيزة", "الإسكندرية", "الاسكندرية", "القليوبية", "الغربية", "الدقهلية", "الشرقية", "المنوفية", "البحيرة",
    "كفر الشيخ", "دمياط", "بورسعيد", "الإسماعيلية", "الاسماعيلية", "السويس", "شمال سيناء", "جنوب سيناء", "الفيوم",
    "بني سويف", "المنيا", "أسيوط", "اسيوط", "سوهاج", "قنا", "الأقصر", "الاقصر", "أسوان", "اسوان", "البحر الأحمر",
    "الوادي الجديد", "مطروح",
]
UNI_NAMES = [
    "AUC", "GUC", "BUE", "MSA", "MIU", "Nile University", "Al-Azhar", "Al Azhar", "Arab Academy",
    "الأزهر", "الازهر", "الأكاديمية العربية",
]
LABELS_EN = (r"date of birth|d\.?o\.?b\.?|birth ?date|birthday|born|age|gender|sex|marital status|military service|military status|"
             r"nationality|religion|governorate|address|location|city|phone|mobile|tel|email|e-mail|linkedin|github|photo")
LABELS_AR = (r"تاريخ الميلاد|الميلاد|السن|العمر|النوع|الجنس|الحالة الاجتماعية|الموقف من التجنيد|التجنيد|الجنسية|الديانة|"
             r"المحافظة|العنوان|الهاتف|التليفون|موبايل|المحمول|الايميل|الإيميل|البريد الإلكتروني|البريد الالكتروني")
LABEL_LINE = re.compile(rf"^\s*[•\-\*]?\s*(?:{LABELS_EN}|{LABELS_AR})\s*[:：\-–].*$", re.IGNORECASE | re.MULTILINE)
EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
URL = re.compile(r"(?:https?://|www\.)\S+|(?:linkedin|github)\.com/\S*", re.IGNORECASE)
PHONE = re.compile(r"(?<![\w.])(?:\+|00)?\d[\d\s().\-]{7,}\d(?![\w])")
DATE_NUM = re.compile(r"\b\d{1,2}\s*[/\-.]\s*\d{1,2}\s*[/\-.]\s*\d{2,4}\b|\b\d{4}\s*[/\-.]\s*\d{1,2}\s*[/\-.]\s*\d{1,2}\b")
MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
DATE_TEXT = re.compile(rf"\b\d{{1,2}}\s+{MONTHS}\.?,?\s+\d{{4}}\b|\b{MONTHS}\.?\s+\d{{1,2}},?\s+\d{{4}}\b", re.IGNORECASE)
AGE_TEXT = re.compile(r"\b(?:age|aged)\s*:?\s*\d{2}\b|\b\d{2}\s*(?:years?\s+old|y/o|yo)\b|\b\d{2}\s*سنة\b", re.IGNORECASE)
UNI_EN = re.compile(r"\b(?:[A-Z][\w'&\-]*\s+){0,4}University(?:\s+(?:of|in)\s+[A-Z][\w\-]*(?:\s+[A-Z][\w\-]*)?)?|"
                    r"\bUniversity\s+of\s+[A-Z][\w\-]*(?:\s+[A-Z][\w\-]*)?|\b(?:[A-Z][\w'&\-]*\s+){0,3}(?:Institute|Academy|College)\b(?:\s+of\s+[A-Z][\w\-]*)?")
UNI_AR = re.compile(r"(?:ال)?(?:جامعة|أكاديمية|اكاديمية|كلية|معهد)(?:\s+[\u0600-\u06FF]+){1,4}")


DEGREE_LINE = re.compile(r"(?i)\b(bachelor|master|diploma|b\.?sc|m\.?sc|ph\.?d|bs|ba|ma)\b|بكالوريوس|ماجستير|دبلوم|دكتوراه|ليسانس")
# a line that belongs to the education block even when it does not spell out the degree
EDU_LINE = re.compile(r"(?i)university|college|institute|faculty|school of|academy|جامعة|كلية|معهد|أكاديمية|اكاديمية")
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
HEADER_SPLIT = re.compile(r"\s*[|•·–—/]\s*|\s+-\s+")


def _drop_graduation_years(s: str) -> str:
    """A graduation year reveals age: remove years on education lines (degree word OR institution keyword).
    Job date ranges stay, because experience is job-relevant."""
    def is_education_line(line: str) -> bool:
        # "[INSTITUTION]" is what the institution name was replaced with earlier, so it still marks an education line
        return bool(DEGREE_LINE.search(line) or EDU_LINE.search(line) or "[INSTITUTION]" in line)

    return "\n".join(YEAR.sub("[YEAR]", line) if is_education_line(line) else line for line in s.split("\n"))


def _header_name(first_line: str) -> str | None:
    """A name written as the first segment of a header line: "Ahmed Mohamed | Data Analyst | Cairo"."""
    candidate = HEADER_SPLIT.split(first_line.strip(), maxsplit=1)[0].strip(" .,:;-")
    if not candidate or len(candidate) > 40:
        return None
    if re.search(r"[\d@:]", candidate) or DEGREE_LINE.search(candidate) or EDU_LINE.search(candidate):
        return None
    words = candidate.split()
    if not 1 <= len(words) <= 5:
        return None
    return candidate


def _boundary(token: str) -> re.Pattern:
    return re.compile(rf"(?<![\w]){re.escape(token)}(?![\w])", re.IGNORECASE)


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


class _Masker:
    def __init__(self, cv: ParsedCV):
        values: list[str] = []
        fallback_name = None
        if not cv.name:
            first_line = next((line.strip() for line in cv.raw_text.splitlines() if line.strip()), "")
            if first_line:
                fallback_name = _header_name(first_line)
        for v in (cv.name, cv.email, cv.phone, cv.governorate, cv.date_of_birth, cv.marital_status, cv.military_status):
            if v and v.strip():
                values.append(v.strip())
        name = cv.name or fallback_name
        if name:
            values += [t for t in re.split(r"\s+", name.strip()) if len(t) >= 3]
        values += [e.institution for e in cv.education if e.institution]
        self.values = sorted(set(values), key=len, reverse=True)
        self.phone_digits = _digits(cv.phone) if cv.phone else ""
        self.extra = sorted(set(GOVERNORATES + UNI_NAMES), key=len, reverse=True)

    def text(self, s: str) -> str:
        if not s:
            return s
        s = LABEL_LINE.sub("", s)
        s = EMAIL.sub("[EMAIL]", s)
        s = URL.sub("[LINK]", s)
        for v in self.values:
            s = _boundary(v).sub("[REDACTED]", s)
        s = UNI_EN.sub("[INSTITUTION]", s)
        s = UNI_AR.sub("[INSTITUTION]", s)
        for g in self.extra:
            s = _boundary(g).sub("[LOCATION]", s) if g.isascii() else s.replace(g, "[LOCATION]")
        s = DATE_NUM.sub("[DATE]", s)
        s = DATE_TEXT.sub("[DATE]", s)
        s = AGE_TEXT.sub("[AGE]", s)
        s = PHONE.sub("[PHONE]", s)
        if self.phone_digits and self.phone_digits in _digits(s):
            s = re.sub(r"\d[\d\s\-]{6,}\d", lambda m: "[PHONE]" if _digits(m.group()) == self.phone_digits else m.group(), s)
        s = _drop_graduation_years(s)
        return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", s)).strip()


def mask_pii(cv: ParsedCV) -> MaskedCV:
    m = _Masker(cv)
    experience = []
    for e in cv.experience:
        years = e.years
        if years is None and e.start_year:
            years = max(0, (e.end_year or 2026) - e.start_year)
        experience.append(Experience(title=m.text(e.title), company=m.text(e.company), years=years,
                                     bullets=[m.text(b) for b in e.bullets if m.text(b)]))
    education = [Education(degree=m.text(ed.degree), field=m.text(ed.field)) for ed in cv.education]
    return MaskedCV(skills=cv.skills, experience=experience, education=education,
                    projects=[m.text(p) for p in cv.projects], languages=cv.languages,
                    raw_text=m.text(cv.raw_text), flags=list(cv.flags))
