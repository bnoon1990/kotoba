"""The MCP server: six tools for studying a deck of Japanese words."""

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import AfterValidator, BaseModel, Field

from .models import Card, Grade, get_current_time
from .store import CardNotDueError, CardNotFoundError, CardStore, DuplicateCardError

INSTRUCTIONS = """\
Quiz the user on their Japanese flashcards.

For each card from due_cards: show the front, wait for the user's answer, then
call reveal_card and compare. Let the user choose the grade, or suggest one and
ask. Never grade a card the user has not answered.
"""


def _strip(text: str) -> str:
    text = text.strip()
    if not text:
        raise ValueError("must not be blank")
    return text


Text = Annotated[str, Field(max_length=500), AfterValidator(_strip)]
Limit = Annotated[int, Field(ge=1, le=50)]
GradeName = Literal["again", "hard", "good", "easy"]


class Question(BaseModel):
    """A card without its answer."""

    id: int
    front: str


class DueCards(BaseModel):
    total_due: int
    cards: list[Question]


class FullCard(BaseModel):
    id: int
    front: str
    reading: str | None
    back: str
    due: datetime
    interval_days: int

    @classmethod
    def of(cls, card: Card) -> FullCard:
        assert card.id is not None, "only a stored card can be shown"
        return cls(
            id=card.id,
            front=card.front,
            reading=card.reading,
            back=card.back,
            due=card.due,
            interval_days=card.interval_days,
        )


def create_server(
    store: CardStore, now: Callable[[], datetime] = get_current_time
) -> MCPServer:
    """Build the server. Tests pass in their own clock."""
    server = MCPServer("kotoba", instructions=INSTRUCTIONS)

    @server.tool()
    def add_card(front: Text, back: Text, reading: Text | None = None) -> FullCard:
        """Add a word to the deck. It is due straight away.

        front is the word as written (言葉), reading is its kana (ことば) and
        back is the meaning (word).
        """
        created = now()
        card = Card(
            front=front, back=back, reading=reading, due=created, created_at=created
        )
        with _expected_errors():
            return FullCard.of(store.add(card))

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def due_cards(limit: Limit = 10) -> DueCards:
        """List the cards to study now, longest overdue first, without answers."""
        moment = now()
        return DueCards(
            total_due=store.count_due(moment),
            cards=[
                Question(id=card.id, front=card.front)
                for card in store.due(moment, limit)
                if card.id is not None
            ],
        )

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def reveal_card(card_id: int) -> FullCard:
        """Show a card's reading and meaning. Call this after the user answers."""
        with _expected_errors():
            return FullCard.of(store.get(card_id))

    @server.tool()
    def grade_card(card_id: int, grade: GradeName) -> FullCard:
        """Record how well the user knew a due card, and schedule it again.

        again: forgotten. hard: remembered with a struggle. good: remembered.
        easy: instant.
        """
        with _expected_errors():
            return FullCard.of(store.grade(card_id, Grade[grade.upper()], now()))

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def find_cards(text: Text, limit: Limit = 10) -> list[FullCard]:
        """Find cards by any part of the word, reading or meaning."""
        return [FullCard.of(card) for card in store.find(text, limit)]

    @server.tool(annotations=ToolAnnotations(destructive_hint=True))
    def delete_card(card_id: int) -> FullCard:
        """Delete a card and its review history for good. Ask the user first."""
        with _expected_errors():
            return FullCard.of(store.delete(card_id))

    return server


@contextmanager
def _expected_errors() -> Iterator[None]:
    """Pass on the reason for a failure the model can do something about.

    Anything else reaches the client as a plain "Error executing tool".
    """
    try:
        yield
    except (CardNotFoundError, CardNotDueError, DuplicateCardError) as error:
        raise ToolError(str(error)) from error


def main() -> None:
    path = os.environ.get("KOTOBA_DB") or Path.home() / ".kotoba" / "kotoba.db"
    create_server(CardStore(Path(path))).run()
