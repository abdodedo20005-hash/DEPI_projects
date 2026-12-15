"""Every synonym must point at a word the corpus actually uses.

A mapping that points at a word no chunk mentions is not a neutral no-op: the answerability gate sees the question's
rarest word as unknown to the whole collection and refuses, so an answerable question gets "I could not find this in the
HR handbook". That is how "هاخد شهادة خبرة؟" (will I get a reference letter) was refused while 09-resignation-and-
offboarding.md > 5. References answers it: خبرة was mapped to "experience" and the corpus says "reference".

The topics the handbook genuinely does not cover (childcare vouchers, sabbaticals, relocation, stock options, MBA
tuition) are listed in UNKNOWN_TOPIC_WORDS and are allowed to be missing; everything else must resolve.
"""
from app.rag.corpus import load_corpus
from app.rag.text import EN_ALIASES, _LEXICON, _PHRASES, dead_target, stems


def _known() -> set[str]:
    return {s for chunk in load_corpus() for s in stems(f"{chunk.section or ''} {chunk.content}", ascii_only=True)}


def test_arabic_lexicon_points_at_corpus_words():
    known = _known()
    broken = {ar: en for ar, en in _LEXICON.items() if dead_target(en, known)}
    assert not broken, f"these Arabic mappings point at words no policy chunk uses: {broken}"


def test_english_aliases_point_at_corpus_words():
    known = _known()
    broken = {en: target for en, target in EN_ALIASES.items() if dead_target(target, known)}
    assert not broken, f"these English aliases point at words no policy chunk uses: {broken}"


def test_phrase_replacements_point_at_corpus_words():
    known = _known()
    broken = {replacement for _, replacement in _PHRASES if dead_target(replacement, known)}
    assert not broken, f"these phrase replacements point at words no policy chunk uses: {broken}"


def test_reference_letter_question_is_reachable():
    """The exact question that regressed: its words must reach the references section, not vanish."""
    known = _known()
    assert not dead_target("reference", known)
    assert set(stems("reference", ascii_only=True)) & known
