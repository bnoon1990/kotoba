"""Cards and reviews in a single SQLite file."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from .models import Card, Grade, Review
from .scheduler import schedule

SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    id            INTEGER PRIMARY KEY,
    front         TEXT NOT NULL,
    back          TEXT NOT NULL,
    reading       TEXT,
    interval_days INTEGER NOT NULL,
    ease          REAL NOT NULL,
    repetitions   INTEGER NOT NULL,
    due           TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_card_per_word
    ON cards (front, COALESCE(reading, ''));
CREATE INDEX IF NOT EXISTS cards_by_due ON cards (due);
CREATE TABLE IF NOT EXISTS reviews (
    id         INTEGER PRIMARY KEY,
    card_id    INTEGER NOT NULL REFERENCES cards (id) ON DELETE CASCADE,
    grade      INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
"""


class CardNotFoundError(LookupError):
    def __init__(self, card_id: int) -> None:
        super().__init__(f"There is no card with id {card_id}.")


class DuplicateCardError(ValueError):
    def __init__(self, card: Card) -> None:
        reading = f" ({card.reading})" if card.reading else ""
        super().__init__(f"There is already a card for {card.front}{reading}.")


class CardNotDueError(ValueError):
    def __init__(self, card: Card) -> None:
        super().__init__(
            f"Card {card.id} is not due until {card.due:%Y-%m-%d %H:%M} UTC."
        )


class CardStore:
    """Opens a connection per operation.

    The MCP server runs tools in worker threads, and a SQLite connection can
    only be used in the thread that opened it.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction() as db:
            for statement in SCHEMA.split(";"):
                db.execute(statement)

    def add(self, card: Card) -> Card:
        with self._transaction() as db:
            try:
                cursor = db.execute(
                    "INSERT INTO cards (front, back, reading, interval_days, ease,"
                    " repetitions, due, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        card.front,
                        card.back,
                        card.reading,
                        card.interval_days,
                        card.ease,
                        card.repetitions,
                        _to_text(card.due),
                        _to_text(card.created_at),
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise DuplicateCardError(card) from error
            return replace(card, id=cursor.lastrowid)

    def get(self, card_id: int) -> Card:
        with self._transaction() as db:
            return _get(db, card_id)

    def due(self, now: datetime, limit: int) -> list[Card]:
        """Cards due by now, the longest overdue first."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM cards WHERE due <= ? ORDER BY due, id LIMIT ?",
                (_to_text(now), limit),
            )
            return [_to_card(row) for row in rows]

    def count_due(self, now: datetime) -> int:
        with self._transaction() as db:
            row = db.execute(
                "SELECT COUNT(*) FROM cards WHERE due <= ?", (_to_text(now),)
            ).fetchone()
            return row[0]

    def find(self, text: str, limit: int) -> list[Card]:
        """Cards with the text anywhere in the word, its reading or its meaning."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM cards WHERE instr(lower(front), lower(:text))"
                " OR instr(lower(back), lower(:text))"
                " OR instr(lower(COALESCE(reading, '')), lower(:text))"
                " ORDER BY id LIMIT :limit",
                {"text": text, "limit": limit},
            )
            return [_to_card(row) for row in rows]

    def grade(self, card_id: int, grade: Grade, now: datetime) -> Card:
        """Record an answer and move the card to its next due date.

        Only a due card can be graded. A client that sends the same answer
        twice gets an error, not a second, longer interval.
        """
        with self._transaction() as db:
            card = _get(db, card_id)
            if card.due > now:
                raise CardNotDueError(card)
            updated = schedule(card, grade, now)
            db.execute(
                "UPDATE cards SET interval_days = ?, ease = ?, repetitions = ?,"
                " due = ? WHERE id = ?",
                (
                    updated.interval_days,
                    updated.ease,
                    updated.repetitions,
                    _to_text(updated.due),
                    card_id,
                ),
            )
            db.execute(
                "INSERT INTO reviews (card_id, grade, created_at) VALUES (?, ?, ?)",
                (card_id, int(grade), _to_text(now)),
            )
            return updated

    def reviews(self, card_id: int) -> list[Review]:
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM reviews WHERE card_id = ? ORDER BY id", (card_id,)
            )
            return [
                Review(
                    card_id=row["card_id"],
                    grade=Grade(row["grade"]),
                    created_at=datetime.fromisoformat(row["created_at"]),
                )
                for row in rows
            ]

    def delete(self, card_id: int) -> Card:
        """Delete a card and its reviews, and return what was deleted."""
        with self._transaction() as db:
            card = _get(db, card_id)
            db.execute("DELETE FROM cards WHERE id = ?", (card_id,))
            return card

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            # Take the write lock before reading, so two answers to the same
            # card cannot both see it as due.
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()


def _get(db: sqlite3.Connection, card_id: int) -> Card:
    row = db.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
    if row is None:
        raise CardNotFoundError(card_id)
    return _to_card(row)


def _to_card(row: sqlite3.Row) -> Card:
    return Card(
        id=row["id"],
        front=row["front"],
        back=row["back"],
        reading=row["reading"],
        interval_days=row["interval_days"],
        ease=row["ease"],
        repetitions=row["repetitions"],
        due=datetime.fromisoformat(row["due"]),
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _to_text(moment: datetime) -> str:
    """One fixed-width UTC format, so that text order is time order."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")
