# Kotoba

Japanese flashcards with spaced repetition, as an [MCP](https://modelcontextprotocol.io/) server. You add words and get quizzed on them in a chat with Claude, and each word comes back when you're about to forget it.

Kotoba (言葉) means "word".

## Use it

You need [uv](https://docs.astral.sh/uv/), which fetches the right Python for you. With Claude Code:

```sh
claude mcp add kotoba -- uvx --from git+https://github.com/bnoon1990/kotoba kotoba
```

For Claude Desktop, add this to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "kotoba": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/bnoon1990/kotoba", "kotoba"]
    }
  }
}
```

Then say something like "add 猫, ねこ, cat to my deck" or "quiz me on my Japanese".

Your cards are in one SQLite file, `~/.kotoba/kotoba.db`. Set `KOTOBA_DB` to keep it somewhere else.

## Tools

| Tool | What it does |
|---|---|
| `add_card` | Adds a word, with its reading and meaning |
| `due_cards` | Lists the words to study now, without their answers |
| `reveal_card` | Shows the reading and meaning |
| `grade_card` | Records `again`, `hard`, `good` or `easy`, and sets the next date |
| `find_cards` | Searches words, readings and meanings |
| `delete_card` | Deletes a card and its history |

## Design decisions

**The model doesn't see the answer until it asks.** `due_cards` returns only the front of each card. If it returned everything, the answer would already be in the conversation, and it's easy for a model to let it slip.

**The model doesn't work out dates.** It passes on a grade and the server does the arithmetic, so the schedule is the same every time and can be tested.

**A card can only be graded when it's due.** Models sometimes repeat a tool call. The second call gets an error, not a second, longer interval. The check and the update share one database transaction, so two calls at the same moment can't both get through.

**Errors say what went wrong, if the model can act on it.** "Card 3 is not due until 2026-01-02" is useful to it. Anything unexpected stays in the server log.

## The scheduler

It follows [SM-2](https://super-memory.org/english/ol/sm2.htm): one day, then six, then the last interval multiplied by the card's ease. With `good` every time, that's 1, 6, 15, 38 and 95 days.

SM-2 scores answers from 0 to 5, and Kotoba has four grades, so each grade maps to a score. My first version fed the grades 1 to 4 straight into the formula. Nothing crashed, but every `good` answer quietly made the word harder, and it would have shown up more and more often. There's a test for that now.

One part of SM-2 is left out: it repeats weak answers again on the same day, and Kotoba waits until tomorrow.

## Work on it

```sh
uv sync
uv run pytest
uv run ruff check .
uv run pyright src tests
```

The tests use a real MCP client connected in memory, a temporary database and a fake clock.

I started this as Python practice and wrote the card models and the first scheduler by hand. I finished the rest with Claude Code.

## Licence

MIT
