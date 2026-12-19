from datetime import UTC, datetime, timedelta

import pytest

from kotoba.models import Card, Grade
from kotoba.scheduler import MIN_EASE, schedule

NOW = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


def review(card: Card, *grades: Grade) -> list[Card]:
    """The card after each grade in turn."""
    history: list[Card] = []
    for grade in grades:
        card = schedule(card, grade, NOW)
        history.append(card)
    return history


def test_good_answers_space_a_card_out():
    history = review(Card("言葉", "word"), *[Grade.GOOD] * 5)
    assert [card.interval_days for card in history] == [1, 6, 15, 38, 95]


def test_good_leaves_the_ease_alone():
    """The first version passed grades 1 to 4 to SM-2's 0 to 5 scale, so every
    good answer made the card harder."""
    assert review(Card("言葉", "word"), *[Grade.GOOD] * 5)[-1].ease == pytest.approx(
        2.5
    )


@pytest.mark.parametrize(
    ("grade", "ease"), [(Grade.HARD, 2.36), (Grade.GOOD, 2.5), (Grade.EASY, 2.6)]
)
def test_ease_after_one_answer(grade: Grade, ease: float):
    assert schedule(Card("言葉", "word"), grade, NOW).ease == pytest.approx(ease)


def test_forgetting_starts_again_and_keeps_the_ease():
    card = Card("言葉", "word", interval_days=38, ease=2.2, repetitions=4)
    forgotten = schedule(card, Grade.AGAIN, NOW)
    assert (forgotten.repetitions, forgotten.interval_days) == (0, 1)
    assert forgotten.ease == 2.2


def test_ease_never_drops_below_the_minimum():
    assert review(Card("言葉", "word"), *[Grade.HARD] * 20)[-1].ease == MIN_EASE


@pytest.mark.parametrize("grade", list(Grade))
def test_due_date_matches_the_interval(grade: Grade):
    card = schedule(Card("言葉", "word", interval_days=6, repetitions=2), grade, NOW)
    assert card.due == NOW + timedelta(days=card.interval_days)


def test_the_original_card_is_not_changed():
    card = Card("言葉", "word", due=NOW)
    schedule(card, Grade.GOOD, NOW)
    assert (card.repetitions, card.interval_days, card.due) == (0, 0, NOW)
