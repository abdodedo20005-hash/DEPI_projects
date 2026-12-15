"""Lightweight duplicate/fake-CV signals for human review."""
import re

from app.contracts import ParsedCV


def detect_fake_cv(text: str, parsed: ParsedCV) -> list[str]:
    flags = []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines:
        unique_ratio = len(set(lines)) / len(lines)
        if len(lines) >= 6 and unique_ratio < 0.5:
            flags.append("repeated_content")
    words = re.findall(r"\w+", text)
    if len(words) > 20:
        unique_words = len(set(word.lower() for word in words))
        if unique_words / len(words) < 0.25:
            flags.append("low_content_diversity")
    if not parsed.skills and not parsed.experience:
        flags.append("fake_cv")
    return flags
