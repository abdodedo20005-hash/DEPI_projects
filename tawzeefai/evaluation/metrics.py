"""Shared evaluation metrics. The definition of "a ranking case passes" lives HERE, in one place."""


def spearman(expected: list[str], actual: list[str]) -> float:
    """Spearman rank correlation between two orderings of the same items (1.0 = identical, -1.0 = reversed)."""
    if sorted(expected) != sorted(actual):
        raise ValueError("both rankings must contain the same items")
    n = len(expected)
    if n < 2:
        return 1.0
    pos = {item: i for i, item in enumerate(actual)}
    d2 = sum((i - pos[item]) ** 2 for i, item in enumerate(expected))
    return 1 - 6 * d2 / (n * (n * n - 1))


def case_passes(expected: list[str], actual: list[str], min_rho: float = 0.8) -> bool:
    """A ranking case passes when the top candidate is right AND Spearman >= min_rho."""
    return actual[0] == expected[0] and spearman(expected, actual) >= min_rho


def hit_at_k(retrieved_pages: list[int], gold_page: int, k: int = 3) -> bool:
    return gold_page in retrieved_pages[:k]
