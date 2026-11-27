# Copperline

An AI trading-practice demo: practise trading with a virtual portfolio and an AI assistant that proposes trades for you to approve.

**Demo only.** Prices are simulated, money is virtual, and nothing here is investment advice. Copperline Markets, Inc. is fictional.

**Status:** in development.

## Run locally

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run uvicorn app.main:app --reload
```

Then open http://localhost:8000.

```sh
uv run pytest                        # unit and API tests
uv run playwright install chromium   # once
uv run pytest -m browser             # browser tests of the trade screen
```

The evaluation harness is described in [eval/README.md](eval/README.md).

## Licence

MIT, see [LICENSE](LICENSE).
