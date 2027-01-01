"""Word-by-word caption timing helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence


@dataclass(frozen=True)
class CaptionWord:
    """One caption word with its on-screen time window (seconds)."""

    word: str
    start: float
    end: float

    def __post_init__(self) -> None:
        if not self.word.strip():
            raise ValueError("caption word must not be empty")
        if self.end <= self.start:
            raise ValueError(
                f"caption word {self.word!r} ends at or before it starts"
            )


def parse_caption_words(raw: Sequence[dict]) -> List[CaptionWord]:
    """Parse ``[{"word": ..., "start": ..., "end": ...}]`` config entries."""
    words: List[CaptionWord] = []
    for entry in raw:
        try:
            words.append(
                CaptionWord(
                    word=str(entry["word"]),
                    start=float(entry["start"]),
                    end=float(entry["end"]),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid caption word entry {entry!r}: {exc}") from exc
    words.sort(key=lambda w: w.start)
    return words


def auto_time_captions(
    text: str, duration: float, start_at: float = 0.0
) -> List[CaptionWord]:
    """Spread plain caption text evenly across ``duration`` seconds.

    Longer words get proportionally more time, which reads more naturally
    than a fixed per-word slot.
    """
    tokens = text.split()
    if not tokens:
        return []
    if duration <= 0:
        raise ValueError("duration must be positive")
    weights = [max(2, len(token)) for token in tokens]
    total = sum(weights)
    words: List[CaptionWord] = []
    cursor = start_at
    for token, weight in zip(tokens, weights):
        span = duration * weight / total
        words.append(CaptionWord(token, cursor, cursor + span))
        cursor += span
    return words


def active_word_index(words: Sequence[CaptionWord], time_s: float) -> Optional[int]:
    """Index of the word active at ``time_s`` (last started word wins)."""
    active: Optional[int] = None
    for index, word in enumerate(words):
        if word.start <= time_s:
            active = index
        else:
            break
    if active is not None and time_s > words[-1].end + 0.6:
        return None
    return active


def group_into_lines(
    words: Sequence[CaptionWord], max_words: int = 4
) -> List[List[int]]:
    """Group word indices into display lines of at most ``max_words``.

    A line also breaks early after sentence-ending punctuation so captions
    never straddle two sentences.
    """
    if max_words < 1:
        raise ValueError("max_words must be at least 1")
    lines: List[List[int]] = []
    current: List[int] = []
    for index, word in enumerate(words):
        current.append(index)
        ends_sentence = word.word.rstrip("\"'”’").endswith((".", "!", "?"))
        if len(current) >= max_words or ends_sentence:
            lines.append(current)
            current = []
    if current:
        lines.append(current)
    return lines


def line_for_word(lines: Sequence[Sequence[int]], word_index: int) -> List[int]:
    """Return the line (list of word indices) containing ``word_index``."""
    for line in lines:
        if word_index in line:
            return list(line)
    return [word_index]
