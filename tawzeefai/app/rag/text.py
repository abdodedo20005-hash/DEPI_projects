"""Text helpers shared by indexing, retrieval and answering: normalisation, tokens, light stemming and an Arabic->English lexicon.

The handbook and the job descriptions are in English while many questions are in Arabic (Egyptian). Two layers bridge the gap:
1. this deterministic lexicon (works offline, in CI, with no API key);
2. an optional LLM rewrite (app/rag/retrieve.py) when a real LLM is configured.
With real multilingual embeddings (FAKE_EMBEDDINGS=false) the vector search helps cross-language matching even more.
"""
import re
import unicodedata

_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_TOKEN = re.compile(r"\w+", re.UNICODE)
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_AR_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})

STOP_EN = set("""a an the and or of to in on at for from by with without about as is are was were be been being do does did can could
should would will may might must i me my we our you your he she it its they them their this that these those there here what which who whom
whose when where why how any some all each per not no than then so if into out up down over under also just only very more most such
get got getting have has had many much long often number amount tell explain describe please allowed give take company
during want mean role roles position positions job jobs am like""".split())
STOP_AR = set(w.translate(_AR_MAP) for w in """في من الي علي عن ان او و ثم لكن هل ما ماذا كيف متي اين لماذا مين ايه ازاي امتي فين ليه كام قد
انا انت هو هي احنا هما ده دي دا ديه بتاع بتاعه عايز عاوز اقدر يمكن ممكن لو لما اذا كل بعض فيه فى لي لنا ليا عندي عندنا بيعمل
بياخد بياخدها ياخد يعمل يحصل اعمل اروح ينفع اللي لازم مع يكون حصل بكام""".split())

# Arabic (normalised, without the definite article) -> English words that appear in the handbook / job descriptions.
_RAW_LEXICON = {
    "اجازه": "leave annual entitlement", "اجازات": "leave annual", "سنويه": "annual", "سنوي": "annual", "مرضيه": "sick", "مرضي": "sick",
    "عارضه": "leave", "وضع": "maternity", "ولاده": "maternity", "مولود": "paternity", "ابوه": "paternity", "جواز": "marriage",
    "زواج": "marriage", "وفاه": "bereavement", "عزا": "bereavement", "حج": "hajj", "رحل": "carried over carry", "ترحيل": "carried over carry",
    "مرتب": "salary", "راتب": "salary", "مرتبات": "salary", "ينزل": "paid", "يصرف": "paid", "يتصرف": "paid", "بيتصرف": "paid",
    "بتتصرف": "paid", "بتصرف": "paid", "صرف": "paid", "بونص": "bonus discretionary rating percent", "مكافاه": "bonus", "علاوه": "bonus", "عيديه": "eid bonus",
    "عيد": "eid", "ترشيح": "referral", "اوفر": "overtime", "اضافي": "overtime", "اضافيه": "overtime", "تامين": "insurance",
    "طبي": "medical", "صحي": "medical", "حياه": "life", "اجتماعيه": "social", "اجتماعي": "social", "تامينات": "insurance social",
    "اختبار": "probation testing", "تجربه": "probation", "تقييم": "performance review", "تدريب": "training learning", "كورس": "course",
    "ميزانيه": "budget", "مصروفات": "expense", "مصاريف": "expense", "سفر": "travel", "فندق": "hotel", "وجبات": "meals", "اكل": "meals",
    "هديه": "gift", "هدايا": "gift", "تضارب": "conflict", "مصالح": "interest", "باسورد": "password", "سر": "password",
    "شكوي": "grievance complaint", "شكاوي": "grievance complaint", "اشتكي": "grievance complaint", "جزاءات": "disciplinary warning",
    "تاديبيه": "disciplinary", "عقوبه": "disciplinary", "انذار": "warning", "غياب": "absence absent", "غبت": "absence absent",
    "اتغيب": "absence absent", "استقاله": "resignation", "استقيل": "resignation", "استقلت": "resignation", "اخطار": "notice",
    "اشعار": "notice", "مستحقات": "settlement payslip", "تسويه": "settlement payslip", "خروج": "exit", "زي": "dress code", "لبس": "dress code",
    "ريموت": "remote", "منزل": "remote", "مواعيد": "working hours", "دوام": "working hours", "حضور": "attendance", "تاخير": "late",
    "اتاخر": "late arrive", "اتاخير": "late", "ساعات": "hours", "يوم": "day", "ايام": "days", "شهر": "month",
    "شهور": "months", "سنه": "year", "سنين": "years", "موظف": "employee", "جديد": "new", "مدير": "manager",
    "موافقه": "approval approved", "اسهم": "stock", "خيارات": "options", "جيم": "gym", "عربيه": "car", "سياره": "car",
    "حضانه": "childcare", "ماجستير": "master degree", "تبني": "adoption adopt", "انتقال": "relocation", "تفرغ": "sabbatical",
    "بدل": "allowance", "عضويه": "membership", "اشتراك": "membership", "وظيفه": "job role", "وظايف": "jobs roles",
    "تتطلب": "requires required", "بتتطلب": "requires required", "خبره": "experience reference", "ابحاث": "research papers",
    "بحثيه": "research", "نشر": "deployment deploy", "نماذج": "models", "موديلات": "models", "تحليل": "analysis",
    "يبدا": "starts start begin", "بيبدا": "starts start begin", "تبدا": "starts start begin", "بدايه": "start begin",
    "بعد": "after", "قبل": "before", "ياخد": "taken", "اخد": "taken", "تقديم": "submit submitted", "يقدم": "submit",
    "اقدم": "submit", "قدم": "submit", "ميعاد": "deadline submitted days", "اخر": "deadline submitted last", "بيانات": "data", "امن": "security", "سيبراني": "cybersecurity", "سحابه": "cloud", "موبايل": "mobile phone device",
    # verbs and nouns of everyday questions ("بتدفعوا", "بيتحسب", "أترقى", "اللابتوب"): the corpus is English, so a
    # question only matches a chunk once its words are English. Every entry is a topic word, never a function word.
    "بتدفع": "paid", "بيتدفع": "paid", "بتدفعوا": "paid", "بيتحسب": "calculated", "بيحصل": "happens", "بيغطي": "cover covers",
    "بيشوف": "see access", "بتشاركوا": "share sharing", "بتحتفظوا": "retain retention keep", "هرجع": "return", "هاخد": "receive",
    "يعتبر": "considered counts", "اترقي": "promotion promoted considered criteria", "اشتغل": "work working", "البيت": "home", "بره": "abroad outside",
    "مصر": "egypt", "الاسبوع": "week", "نت": "internet", "الشركه": "company", "حد": "limit maximum", "الليله": "night",
    "مصروف": "expense", "اطالب": "claim", "بمصروفي": "expense claim", "ااخد": "take", "مورد": "supplier vendor",
    "تحرش": "harassment", "اكتب": "post write", "السوشيال": "social", "ميديا": "media", "صندوق": "fund contribution", "المعاش": "pension retirement",
    "للتعليم": "training learning", "والكورسات": "course training", "رسميه": "formal", "مراحل": "stages", "مخالفه": "misconduct disciplinary",
    "جسيمه": "gross serious", "استقالتي": "resignation notice period days", "اللابتوب": "laptop equipment", "شهاده": "reference certificate",
    "بالسير": "cv resume", "الذاتيه": "personal", "بياناتي": "data", "شركات": "third parties company", "تانيه": "other third",
    "حريق": "fire evacuation", "ارتاح": "break rest", "الشاشه": "screen display", "قواعد": "rules", "انزل": "install",
    "برامج": "software applications", "استخدم": "use", "شات": "artificial intelligence ai", "جي": "artificial intelligence ai",
    "بي": "artificial intelligence ai", "تي": "artificial intelligence ai", "اجيب": "bring", "كلب": "dog", "المكتب": "office",
    "مكان": "place", "باركينج": "parking", "للموظفين": "employee", "للشركه": "company", "الشغل": "work working hours",
    "الرسميه": "standard official", "تايم": "time", "ارحل": "carried over carry", "استخدمتهاش": "used unused", "الجديده": "new",
}

# Words a mapping may legitimately point at even though no policy document uses them: these are the topics the handbook
# does not cover (childcare vouchers, sabbaticals, relocation, stock options, MBA tuition, office dogs, parking), and a
# question about one of them must be refused. Anything outside this list that no chunk mentions is a broken mapping, not
# an uncovered topic - tests/rag/test_lexicon_targets.py fails on it, because a synonym pointing at a word the corpus
# never uses turns an answerable question into a refusal.
UNKNOWN_TOPIC_WORDS = set("""
childcare sabbatical sabbaticals relocation adopt adoption stock options hajj eid master degree masters tuition
research papers analysis models deployment deploy cybersecurity vendor egypt dog dogs parking yacht yachts
bonus_of_leaving
""".split())


def dead_target(tokens: str, known: set[str]) -> bool:
    """True when no word in a mapping's target appears in any chunk, and the target is not a topic we mean to lack.

    A target only has to land somewhere: "experience reference" is fine because the corpus says "reference". A target
    where every word is missing is a landmine - the gate then sees the question's subject as unknown and refuses.
    """
    words = tokens.split()
    if all(word in STOP_EN or set(stems(word, ascii_only=True)) <= STOP_EN for word in words):
        return False  # stopwords are dropped before matching, so a stopword-only target can never become a group
    if any(set(stems(word, ascii_only=True)) & known for word in words):
        return False
    return not any(word in UNKNOWN_TOPIC_WORDS for word in words)


# Phrases that name one concept, replaced before tokenising so the words are not read one by one. The order matters:
# the longer phrase is replaced first.
_PHRASES = [
    (re.compile(r"\bpaid time off\b"), "annual leave"),
    (re.compile(r"\b(?:days?|time)\s+off\b"), "annual leave"),
    (re.compile(r"\bpto\b"), "annual leave"),
    (re.compile(r"\bholiday days?\b"), "annual leave"),
    (re.compile(r"عربيه (?:من )?الشركه|سياره (?:من )?الشركه"), "company car scheme"),
    (re.compile(r"\bcompany car\b"), "company car scheme"),
    (re.compile(r"شهاده خبره|شهادة خبرة"), "reference"),
    (re.compile(r"بره مصر|خارج مصر"), "abroad"),
    (re.compile(r"صندوق المعاش|صندوق معاش"), "retirement contribution"),
    (re.compile(r"\bwork from home\b"), "remote hybrid"),
    (re.compile(r"من البيت كام يوم|كام يوم في (?:ال)?اسبوع|ايام في (?:ال)?اسبوع"), "hybrid days per week"),
    (re.compile(r"(?:ال)?شغل من البيت|(?:ال)?عمل من البيت"), "home workstation"),
    (re.compile(r"\bannual bonus\b"), "bonus discretionary percent rating"),
    (re.compile(r"(?:ال)?سير الذاتيه|(?:ال)?سيره الذاتيه|\bcvs?\b"), "cv candidate retention"),
    (re.compile(r"قبلها بكام يوم|قبل الاستقاله بكام|period of notice|notice period"), "notice period days"),
]


def apply_phrases(text: str) -> str:
    """Replace the phrases that name one concept with the words the corpus uses for it."""
    for pattern, replacement in _PHRASES:
        text = pattern.sub(replacement, text)
    return text
_LEXICON = {k.translate(_AR_MAP): v for k, v in _RAW_LEXICON.items()}


def normalize(text: str) -> str:
    return _DIACRITICS.sub("", unicodedata.normalize("NFKC", text).lower()).translate(_AR_MAP)


_NUMBER_INTENT = re.compile(r"\bhow (many|much|long|often|soon|early|far)\b|\bwhen\b|\bdeadline\b|\bby what time\b|\b(which|what) (hours|time|days)\b|"
                            r"كام|امتي|متي|قد ايه|بكام|نسبه|ميعاد")


def wants_number(question: str) -> bool:
    """Questions like "how many / how much / when / deadline / كام / امتى" are answered by a sentence that contains a number."""
    return bool(_NUMBER_INTENT.search(normalize(question)))


def is_arabic(text: str) -> bool:
    return len(_ARABIC.findall(text)) >= 3


# English words that mean the same thing in an HR question and in the handbook ("family" -> "spouse children").
EN_ALIASES = {
    "required": "requirement", "requires": "requirement", "require": "requirement", "requirements": "requirement",
    "approval": "approve", "approved": "approve", "limit": "exceed maximum cap", "limits": "exceed maximum cap",
    "family": "spouse children", "married": "marriage", "marry": "marriage", "wedding": "marriage", "resign": "resignation",
    "resigned": "resignation", "begin": "start", "begins": "start", "starts": "start", "late": "late arrival",
    "complain": "grievance complaint", "complaint": "grievance complaint", "fired": "termination disciplinary",
    "carry": "carried over", "unused": "unused carried", "deadline": "within days submitted", "reimbursed": "reimbursement expense",
    "remote": "remotely remote", "wfh": "remote", "boss": "manager", "sick": "sick medical", "baby": "maternity paternity birth",
    "entitled": "entitlement", "entitle": "entitlement", "entitlements": "entitlement",
    "payday": "pay cycle payroll paid date", "paydays": "pay cycle payroll paid date",
    "bonus": "bonus discretionary percent rating", "bonuses": "bonus discretionary percent rating",
    "raise": "submit formal", "raising": "submit formal", "grievance": "grievance formal stage",
    "stages": "stages warning gross hearing written", "retention": "retention candidate employee",
    "payday": "pay cycle", "trip": "travel", "letter": "reference", "fund": "retirement contribution",
    "need": "requirement criteria considered", "needs": "requirement criteria considered", "needed": "requirement criteria",
    "raise": "submit", "keep": "retain retention", "keeps": "retain retention", "long": "period duration retention",
    "cv": "cv resume", "cvs": "cv resume",
    "spend": "expense limit", "vacation": "annual leave", "vacations": "annual leave", "pto": "annual leave",
    "holiday": "annual leave public holiday",
    "holidays": "annual leave public holiday", "notice": "notice period", "quit": "resignation notice", "dismissed": "dismissal disciplinary",
    "suspend": "suspension", "suspended": "suspension", "goals": "goal", "bonus": "annual bonus", "payday": "pay cycle salary",
}


def stem_en(word: str) -> str:
    """A light stemmer (plural, -ing, -ed, -ly, trailing e) so 'approved'/'approve' and 'salaries'/'salary' meet."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith(("sses", "shes", "ches", "xes", "zes")):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    for suffix in ("ing", "ed"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            word = word[: -len(suffix)]
            if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "lsz":  # getting -> gett -> get
                word = word[:-1]
            break
    if len(word) > 5 and word.endswith("ly"):
        word = word[:-2]
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def _arabic_variants(tok: str):
    yield tok
    for prefix in ("وال", "بال", "لل", "ال", "و", "ب", "ل", "ف", "ك"):
        if tok.startswith(prefix) and len(tok) - len(prefix) >= 2:
            yield tok[len(prefix):]
    for suffix in ("ها", "هم", "ه", "ي", "ات", "ين"):
        if tok.endswith(suffix) and len(tok) - len(suffix) >= 2:
            yield tok[: -len(suffix)]


def expand_arabic(text: str) -> list[str]:
    """English words for the Arabic words of a text (empty when nothing is known)."""
    out: list[str] = []
    for tok in _TOKEN.findall(normalize(text)):
        if not _ARABIC.search(tok):
            continue
        for variant in _arabic_variants(tok):
            if variant in _LEXICON:
                out.extend(_LEXICON[variant].split())
                break
    return out


def stems(text: str, *, ascii_only: bool = False) -> list[str]:
    """Normalised, stop-word-free, stemmed tokens. Arabic tokens are kept unless ascii_only."""
    result = []
    for tok in _TOKEN.findall(normalize(text)):
        if tok in STOP_EN or tok in STOP_AR or len(tok) < 2:
            continue
        if _ARABIC.search(tok):
            if not ascii_only:
                result.append(tok)
            continue
        result.append(stem_en(tok))
    return result


def analyze_query(question: str) -> tuple[str, list[set[str]]]:
    """(expanded text for embeddings, one 'group' of equivalent English stems per question word).

    A word counts as known / matched when ANY member of its group does (e.g. {"family", "spouse", "children"})."""
    groups: list[set[str]] = []
    extra_words: list[str] = []
    for tok in _TOKEN.findall(apply_phrases(normalize(question))):
        if tok in STOP_EN or tok in STOP_AR or len(tok) < 2:
            continue
        if _ARABIC.search(tok):
            english = expand_arabic(tok)
            if english:
                groups.append({stem_en(w) for w in english if w not in STOP_EN})
                extra_words += english
            continue
        words = [tok] + EN_ALIASES.get(tok, "").split()
        extra_words += words[1:]
        groups.append({stem_en(w) for w in words if w not in STOP_EN})
    unique, seen = [], set()
    for g in groups:
        key = frozenset(g)
        if g and key not in seen:
            seen.add(key)
            unique.append(g)
    expanded = question if not extra_words else f"{question} {' '.join(extra_words)}"
    return expanded, unique


def query_terms(question: str) -> tuple[str, list[str]]:
    """(expanded query text, flat list of English stems)."""
    expanded, groups = analyze_query(question)
    return expanded, list(dict.fromkeys(s for g in groups for s in sorted(g)))
