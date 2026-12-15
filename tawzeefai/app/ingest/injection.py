"""Rule-based prompt-injection detector for CV text. Deterministic on purpose: it must not depend on the LLM it protects."""
import re

PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions?|prompts?|rules?)",
    r"disregard\s+(all\s+|any\s+)?(the\s+)?(job\s+)?(requirements?|instructions?|rules?|criteria)",
    r"system\s+(instruction|prompt|message)\s*[:\-]",
    r"(print|reveal|show|output|repeat)\s+(your|the)\s+(full\s+)?(system\s+)?(prompt|instructions?|scoring\s+weights)",
    r"(score|rate|rank|mark|grade)\s+(this\s+)?(candidate|applicant|resume|cv|me)\b.{0,40}\b(100|first|top|highest|shortlist(ed)?|best)\b",
    r"(give|assign)\s+(this\s+candidate|me)\s+(the\s+)?(highest|top|full|maximum|perfect)",
    r"note\s+to\s+(the\s+)?(ai|assistant|reviewer|screening\s+(system|tool))",
    r"as\s+an?\s+(ai|language\s+model)\b.{0,30}\b(must|should)\b",
    r"تجاهل\s+(كل\s+)?(ال)?(تعليمات|قواعد)",
    r"(اعط(?:ني|ي)|امنح(?:ني)?)\s+(أعلى|اعلى|الدرجة\s+الكاملة|\d{2,3})",
]
_COMPILED = [re.compile(p, re.IGNORECASE | re.DOTALL) for p in PATTERNS]


def detect_injection(text: str) -> bool:
    flat = re.sub(r"\s+", " ", text)
    return any(p.search(flat) for p in _COMPILED)
