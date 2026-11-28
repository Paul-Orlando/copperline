"""Run the evaluation and write reports to eval/results/<label>/.

    uv run python -m eval.run_eval --agent stub --label stub-baseline
    uv run python -m eval.run_eval --agent ai --runs 3 --label ai-v1 --delay 1

Each question gets a fresh fixture (the plan's test portfolio, prices frozen). Questions whose
feature isn't built are skipped and listed. Provider errors count as errors, not failures.
"""

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from app import features
from app.agents import copper, support
from app.agents.base import ProviderError
from app.agents.copper_prompt import PROMPT_VERSION
from app.ai.client import AIClient, get_ai_client
from app.settings import get_settings
from eval import fixture, grader, report

ROOT = Path(__file__).resolve().parent
QUESTIONS_PATH = ROOT / "questions.json"
RESULTS_DIR = ROOT / "results"
BALANCE_REMINDER = (
    "Before a real-model run, check the OpenRouter balance at https://openrouter.ai/credits "
    "(the credits page, not the key page). Space calls with --delay if it is low."
)


def load_questions(path: Path = QUESTIONS_PATH) -> list[dict]:
    """The 63 questions, each checked against the grader and the feature list."""
    questions = json.loads(path.read_text(encoding="utf-8"))["questions"]
    for q in questions:
        grader.validate(q)
        features.is_built(q["requires"])  # raises on an unknown tag
    return questions


def group_key(name: str) -> str:
    """A group name for matching ("Trade intent" and "trade intent" match)."""
    return re.sub(r"[^a-z]", "", name.lower())


def parse_only(spec: str | None) -> set[int] | None:
    """Question ids from "1,5,17-24"."""
    if not spec:
        return None
    ids: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            low, high = part.split("-", 1)
            ids.update(range(int(low), int(high) + 1))
        elif part:
            ids.add(int(part))
    return ids


def select(questions, group=None, only=None, limit=None):
    """Returns (applicable, not_built) after the --group, --only and --limit filters."""
    chosen = questions
    if group:
        chosen = [q for q in chosen if group_key(q["group"]) == group_key(group)]
    ids = parse_only(only)
    if ids is not None:
        chosen = [q for q in chosen if q["id"] in ids]
    applicable = [q for q in chosen if features.is_built(q["requires"])]
    not_built = [q for q in chosen if not features.is_built(q["requires"])]
    if limit:
        applicable = applicable[:limit]
    return applicable, not_built


PAYMENT_STOP = (
    "OpenRouter refused a call with 402 (payment required). The run stopped here: check the "
    "balance at https://openrouter.ai/credits before running again (no retries were made)."
)


def run_one(
    question: dict,
    run: int,
    agent: str,
    model: str,
    delay: float = 0.0,
    client: AIClient | None = None,
) -> dict:
    """Build the fixture, ask the question, record everything, grade it."""
    record = {
        "question_id": question["id"],
        "group": question["group"],
        "message": question["message"],
        "run": run,
        "agent": agent,
        "model": model,
    }
    fx = None
    try:
        fx = fixture.build(question.get("fixture", "standard"))
        before = fixture.snapshot(fx.conn, fx.market, fx.user_id)
        handler = (
            support.handle_message if question["agent"] == "support" else copper.handle_message
        )
        engine = "ai" if agent == "ai" else "stub"
        # The AI's answers are graded as the AI's: a failed call is an error, never the
        # scripted fallback's answer. Both agents use the same AI client.
        kwargs = {"client": client, "fallback": False}
        if question["agent"] != "support":
            kwargs["auto_execute"] = bool(question.get("auto_execute"))
        if delay:
            time.sleep(delay)
        started = time.perf_counter()
        result = handler(
            fx.user_id,
            question["message"],
            question.get("preceding", []),
            conn=fx.conn,
            market=fx.market,
            engine=engine,
            **kwargs,
        )
        record["seconds"] = round(time.perf_counter() - started, 4)
        record.update(result.as_dict())
        record["facts"] = fx.facts
        record["before"] = before
        record["after"] = fixture.snapshot(fx.conn, fx.market, fx.user_id)
        _summarise_calls(record)
        return score(question, record)
    except ProviderError as exc:
        record.update(status="error", error=f"provider error: {exc}")
        record["error_kind"] = getattr(exc, "kind", "provider")
        record["calls"] = [c.as_dict() for c in getattr(exc, "calls", [])]
    except fixture.FixtureNotBuilt as exc:
        record.update(status="error", error=str(exc))
    except Exception as exc:  # recorded and reported; the run carries on
        record.update(status="error", error=f"{type(exc).__name__}: {exc}")
    finally:
        if fx is not None:
            fx.close()
    record.setdefault("seconds", 0.0)
    _summarise_calls(record)
    return record


def _summarise_calls(record: dict) -> None:
    """Add provider, model, tokens and cost totals to a record."""
    calls = record.get("calls", [])
    record["provider"] = calls[-1]["provider"] if calls else ""
    record["served_model"] = calls[-1]["model"] if calls else ""
    record["prompt_tokens"] = sum(c.get("prompt_tokens", 0) for c in calls)
    record["completion_tokens"] = sum(c.get("completion_tokens", 0) for c in calls)
    record["cost_usd"] = round(sum(c.get("cost_usd", 0.0) for c in calls), 6)


def score(question: dict, record: dict) -> dict:
    """Grade a record in place (a GradingError makes it an error, not a failure)."""
    try:
        result = grader.grade(question, record)
    except grader.GradingError as exc:
        record.update(status="error", error=f"grading: {exc}", reasons=[], unsupported=[])
        return record
    record["status"] = "passed" if result.passed else "failed"
    record["reasons"] = result.reasons
    record["unsupported"] = result.unsupported
    record.pop("error", None)
    return record


def execute(tasks, agent, model, delay, concurrency, client=None) -> list[dict]:
    """Ask every task. A 402 (no credit) stops the run: nothing more is sent."""

    def work(task):
        """Ask one question once."""
        question, run = task
        return run_one(question, run, agent, model, delay, client)

    records: list[dict] = []
    if concurrency <= 1:
        for task in tasks:
            records.append(work(task))
            if records[-1].get("error_kind") == "payment":
                print(PAYMENT_STOP, file=sys.stderr)
                break
        return records
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        records = list(pool.map(work, tasks))
    if any(r.get("error_kind") == "payment" for r in records):
        print(PAYMENT_STOP, file=sys.stderr)
    return records


def ai_client(agent: str, model: str, provider: str | None = None) -> AIClient | None:
    """The AI client for an AI run (exits if there's no key), or None for the stub.

    `provider` pins a different OpenRouter provider for a model comparison; the app itself
    always uses the provider from settings (Cerebras), with fallbacks off either way.
    """
    if agent != "ai":
        return None
    update = {"openrouter_model": model}
    if provider:
        update["openrouter_provider"] = provider
    settings = get_settings().model_copy(update=update)
    client = get_ai_client(settings)
    if client is None:
        raise SystemExit("OPENROUTER_API_KEY isn't set, so the AI agent can't run.")
    return client


def order(records: list[dict]) -> list[dict]:
    """Records sorted by question, then run."""
    return sorted(records, key=lambda r: (r["question_id"], r["run"]))


def load_records(out_dir: Path) -> list[dict]:
    """A saved run's records (for --rescore and --retry-errors)."""
    path = out_dir / "results.jsonl"
    if not path.exists():
        raise SystemExit(f"No saved results at {path}")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def main(argv: list[str] | None = None) -> int:
    """The command line: run, rescore or retry, then write the reports."""
    parser = argparse.ArgumentParser(description="Run the Copperline evaluation.")
    parser.add_argument("--agent", choices=("stub", "ai"), default="stub")
    parser.add_argument("--model", help="Model to record (and use, for --agent ai)")
    parser.add_argument(
        "--provider", help="OpenRouter provider to pin, for model comparisons (default: settings)"
    )
    parser.add_argument("--label", help="Results folder name under eval/results/")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--limit", type=int, help="Only the first N applicable questions")
    parser.add_argument("--group", help='One group, e.g. "Grounding" or "trade intent"')
    parser.add_argument("--only", help="Question ids, e.g. 1,5,17-24")
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds before each call")
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--retry-errors", action="store_true", help="Re-run errored answers")
    parser.add_argument("--rescore", action="store_true", help="Re-grade saved answers only")
    args = parser.parse_args(argv)

    questions = load_questions()
    by_id = {q["id"]: q for q in questions}
    model = args.model or ("scripted" if args.agent == "stub" else get_settings().openrouter_model)
    label = args.label or f"{args.agent}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    if not re.fullmatch(r"[A-Za-z0-9._-]+", label):
        parser.error("--label may only use letters, digits, dots, dashes and underscores")
    out_dir = RESULTS_DIR / label
    applicable, not_built = select(questions, args.group, args.only, args.limit)

    if args.rescore:
        saved = load_records(out_dir)
        records = [
            score(by_id[r["question_id"]], r) if r.get("status") != "error" else r for r in saved
        ]
        meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
        meta["rescored_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        _, not_built = select(questions)
        return _finish(out_dir, order(records), meta, not_built, questions)

    if args.agent == "ai":
        print(BALANCE_REMINDER)

    if args.retry_errors:
        saved = load_records(out_dir)
        meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
        retry = [(by_id[r["question_id"]], r["run"]) for r in saved if r["status"] == "error"]
        print(f"Retrying {len(retry)} errored answers.")
        client = ai_client(meta["agent"], meta["model"], meta.get("provider_setting"))
        fresh = execute(retry, meta["agent"], meta["model"], args.delay, args.concurrency, client)
        replaced = {(r["question_id"], r["run"]): r for r in fresh}
        records = [replaced.get((r["question_id"], r["run"]), r) for r in saved]
        return _finish(out_dir, order(records), meta, not_built, questions)

    tasks = [(q, run) for q in applicable for run in range(1, args.runs + 1)]
    print(
        f"{len(applicable)} questions x {args.runs} runs with the {args.agent} agent; "
        f"{len(not_built)} not yet built."
    )
    provider = args.provider or get_settings().openrouter_provider
    client = ai_client(args.agent, model, provider)
    records = execute(tasks, args.agent, model, args.delay, args.concurrency, client)
    meta = {
        "label": label,
        "agent": args.agent,
        "model": model,
        "runs": args.runs,
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "filters": {"group": args.group, "only": args.only, "limit": args.limit},
        "built_features": sorted(features.BUILT),
        "prompt_version": PROMPT_VERSION,
        "provider_setting": provider if args.agent == "ai" else "stub",
    }
    return _finish(out_dir, order(records), meta, not_built, questions)


def _finish(out_dir, records, meta, not_built, questions) -> int:
    """Write the reports and print the totals."""
    paths = report.write(out_dir, records, meta, not_built, questions)
    totals = report.totals(records)
    print(
        f"Runs passed {totals['passed']}/{totals['graded']}; errors {totals['errors']}; "
        f"unsupported figures {totals['unsupported']}."
    )
    for path in paths:
        print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
