from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from kotoba.models import Card, Grade, Review
from kotoba.store import (
    CardNotDueError,
    CardNotFoundError,
    CardStore,
    DuplicateCardError,
)

NOW = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> CardStore:
    return CardStore(tmp_path / "deck" / "kotoba.db")


def add(store: CardStore, front: str = "言葉", **fields) -> int:
    card = store.add(Card(**{"front": front, "back": "word", "due": NOW} | fields))
    assert card.id is not None
    return card.id


def test_a_card_survives_reopening_the_file(tmp_path: Path):
    path = tmp_path / "kotoba.db"
    added = CardStore(path).add(Card("言葉", "word", reading="ことば"))
    assert added.id is not None
    assert CardStore(path).get(added.id) == added


def test_the_same_word_cannot_be_added_twice(store: CardStore):
    add(store)
    with pytest.raises(DuplicateCardError, match="言葉"):
        add(store)


def test_one_spelling_can_have_two_readings(store: CardStore):
    add(store, "今日", reading="きょう")
    add(store, "今日", reading="こんにち")
    assert len(store.find("今日", 10)) == 2


def test_due_is_longest_overdue_first_and_leaves_out_the_future(store: CardStore):
    add(store, "三", due=NOW + timedelta(microseconds=1))
    second = add(store, "二", due=NOW)
    first = add(store, "一", due=NOW - timedelta(days=3))
    assert [card.id for card in store.due(NOW, 10)] == [first, second]
    assert [card.id for card in store.due(NOW, 1)] == [first]
    assert store.count_due(NOW) == 2


def test_due_dates_in_other_time_zones_sort_correctly(store: CardStore):
    tokyo = timezone(timedelta(hours=9))
    add(store, due=datetime(2026, 1, 1, 17, 0, tzinfo=tokyo))  # 08:00 UTC
    assert store.count_due(NOW) == 1


def test_grading_moves_the_card_and_records_the_review(store: CardStore):
    card_id = add(store)
    graded = store.grade(card_id, Grade.GOOD, NOW)
    assert graded.due == NOW + timedelta(days=1)
    assert store.get(card_id) == graded
    assert store.reviews(card_id) == [Review(card_id, Grade.GOOD, NOW)]


def test_a_card_cannot_be_graded_before_it_is_due(store: CardStore):
    card_id = add(store)
    store.grade(card_id, Grade.GOOD, NOW)
    with pytest.raises(CardNotDueError, match="2026-01-02"):
        store.grade(card_id, Grade.GOOD, NOW)
    assert len(store.reviews(card_id)) == 1


def test_simultaneous_answers_count_once(store: CardStore):
    card_id = add(store)

    def answer(_: int) -> bool:
        try:
            store.grade(card_id, Grade.GOOD, NOW)
        except CardNotDueError:
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(answer, range(8))) == 1
    assert store.get(card_id).repetitions == 1


@pytest.mark.parametrize("text", ["言", "ことば", "WORD"])
def test_find_looks_at_the_word_reading_and_meaning(store: CardStore, text: str):
    card_id = add(store, reading="ことば")
    add(store, "猫", back="cat")
    assert [card.id for card in store.find(text, 10)] == [card_id]


def test_find_treats_wildcards_as_ordinary_text(store: CardStore):
    add(store)
    assert store.find("%", 10) == []


def test_delete_takes_the_reviews_too(store: CardStore):
    card_id = add(store)
    store.grade(card_id, Grade.GOOD, NOW)
    store.delete(card_id)
    assert store.reviews(card_id) == []
    with pytest.raises(CardNotFoundError):
        store.get(card_id)
