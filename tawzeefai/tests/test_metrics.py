import pytest

from evaluation.metrics import case_passes, hit_at_k, spearman

E = ["a", "b", "c", "d", "e"]


def test_spearman_extremes():
    assert spearman(E, E) == 1.0
    assert spearman(E, list(reversed(E))) == -1.0


def test_one_swap_still_passes():
    actual = ["a", "b", "c", "e", "d"]
    assert spearman(E, actual) == pytest.approx(0.9)
    assert case_passes(E, actual)


def test_wrong_top_candidate_fails_even_with_high_correlation():
    assert not case_passes(E, ["b", "a", "c", "d", "e"])


def test_scrambled_fails():
    assert not case_passes(E, ["a", "e", "d", "c", "b"])


def test_rankings_must_match_items():
    with pytest.raises(ValueError):
        spearman(["a", "b"], ["a", "c"])


def test_hit_at_k():
    assert hit_at_k([4, 9, 2], 2, k=3) and not hit_at_k([4, 9, 2], 2, k=2)
