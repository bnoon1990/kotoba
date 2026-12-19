"""When to show a card again, based on SM-2.

https://super-memory.org/english/ol/sm2.htm
"""

from dataclasses import replace
from datetime import datetime, timedelta

from .models import Card, Grade

MIN_EASE = 1.3

# SM-2 scores an answer from 0 to 5 and counts 3 or more as remembered. Four
# buttons are easier to use than six, so each one maps to an SM-2 score. The
# scores matter: a 4 leaves the ease alone, and only a 5 raises it.
SM2_QUALITY = {
    Grade.AGAIN: 1,
    Grade.HARD: 3,
    Grade.GOOD: 4,
    Grade.EASY: 5,
}


def schedule(card: Card, grade: Grade, now: datetime) -> Card:
    """Return a copy of the card with its next due date worked out."""
    if grade is Grade.AGAIN:
        # Forgotten: start again from one day. SM-2 leaves the ease as it was.
        return replace(
            card, repetitions=0, interval_days=1, due=now + timedelta(days=1)
        )

    match card.repetitions:
        case 0:
            interval_days = 1
        case 1:
            interval_days = 6
        case _:
            interval_days = round(card.interval_days * card.ease)

    missed_by = 5 - SM2_QUALITY[grade]
    ease = card.ease + 0.1 - missed_by * (0.08 + missed_by * 0.02)

    return replace(
        card,
        ease=max(ease, MIN_EASE),
        repetitions=card.repetitions + 1,
        interval_days=interval_days,
        due=now + timedelta(days=interval_days),
    )
