"""The server through a real MCP client, connected in memory."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from kotoba.server import create_server
from kotoba.store import CardStore

pytestmark = pytest.mark.anyio


class Clock:
    def __init__(self) -> None:
        self.time = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.time


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def client(tmp_path: Path, clock: Clock) -> AsyncIterator[Client]:
    async with Client(
        create_server(CardStore(tmp_path / "kotoba.db"), clock)
    ) as client:
        yield client


async def call(client: Client, tool: str, **arguments: Any) -> Any:
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    return result.structured_content


async def error(client: Client, tool: str, **arguments: Any) -> str:
    result = await client.call_tool(tool, arguments)
    assert result.is_error
    return str(result.content)


async def test_a_study_session(client: Client, clock: Clock):
    card = await call(client, "add_card", front="言葉", back="word", reading="ことば")

    due = await call(client, "due_cards")
    assert due == {"total_due": 1, "cards": [{"id": card["id"], "front": "言葉"}]}

    revealed = await call(client, "reveal_card", card_id=card["id"])
    assert (revealed["reading"], revealed["back"]) == ("ことば", "word")

    graded = await call(client, "grade_card", card_id=card["id"], grade="good")
    assert graded["interval_days"] == 1
    assert (await call(client, "due_cards"))["total_due"] == 0

    clock.time += timedelta(days=1)
    assert (await call(client, "due_cards"))["total_due"] == 1


async def test_due_cards_never_gives_the_answer_away(client: Client):
    await call(client, "add_card", front="猫", back="cat", reading="ねこ")
    due = str(await call(client, "due_cards"))
    assert "cat" not in due and "ねこ" not in due


async def test_the_model_is_told_why_a_call_failed(client: Client):
    await call(client, "add_card", front="猫", back="cat")
    assert "already a card for 猫" in await error(
        client, "add_card", front="猫", back="cat"
    )
    assert "no card with id 99" in await error(client, "reveal_card", card_id=99)
    await call(client, "grade_card", card_id=1, grade="easy")
    assert "not due until" in await error(client, "grade_card", card_id=1, grade="easy")


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("add_card", {"front": "  ", "back": "word"}),
        ("add_card", {"front": "言" * 501, "back": "word"}),
        ("grade_card", {"card_id": 1, "grade": "perfect"}),
        ("due_cards", {"limit": 0}),
    ],
)
async def test_bad_input_is_refused(
    client: Client, tool: str, arguments: dict[str, Any]
):
    await error(client, tool, **arguments)


async def test_find_then_delete(client: Client):
    await call(client, "add_card", front="猫", back="cat")
    found = (await call(client, "find_cards", text="cat"))["result"]
    await call(client, "delete_card", card_id=found[0]["id"])
    assert (await call(client, "find_cards", text="cat"))["result"] == []


async def test_only_delete_is_marked_destructive(client: Client):
    tools = (await client.list_tools()).tools
    destructive = [
        tool.name
        for tool in tools
        if tool.annotations and tool.annotations.destructive_hint
    ]
    assert len(tools) == 6
    assert destructive == ["delete_card"]
