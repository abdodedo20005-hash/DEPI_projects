import pytest

from app.rag.text import analyze_query, expand_arabic, is_arabic, stem_en, wants_number


@pytest.mark.parametrize("a,b", [("approved", "approve"), ("salaries", "salary"), ("remotely", "remote"), ("leaves", "leave"),
                                 ("insurance", "insurance"), ("days", "day")])
def test_the_stemmer_meets_in_the_middle(a, b):
    assert stem_en(a) == stem_en(b)


def test_question_words_are_dropped_and_content_words_kept():
    groups = analyze_query("How many annual leave days do I get?")[1]
    flat = {s for g in groups for s in g}
    assert {"annual", "leav", "day"} <= flat and "many" not in flat and "get" not in flat


def test_arabic_words_are_mapped_to_english_words_of_the_handbook():
    assert {"leave", "annual"} <= set(expand_arabic("كام يوم إجازة سنوية بياخدها الموظف؟"))
    assert "childcare" in expand_arabic("فيه بدل حضانة؟") and "allowance" in expand_arabic("فيه بدل حضانة؟")


def test_english_aliases_form_groups():
    groups = analyze_query("Can I add my family to the medical insurance?")[1]
    assert any({"spous", "children"} <= g for g in groups)


def test_language_and_number_intent_detection():
    assert is_arabic("كام يوم إجازة") and not is_arabic("annual leave")
    assert wants_number("How many days?") and wants_number("آخر ميعاد لتقديم المصروفات امتى؟") and not wants_number("What is the dress code?")
