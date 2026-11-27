import csv
import json

import pytest

from app.agents import copper
from app.agents.base import ProviderError
from eval import run_eval


@pytest.fixture
def results_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    return tmp_path


def test_stub_run_end_to_end(results_dir):
    assert run_eval.main(["--agent", "stub", "--runs", "1", "--label", "t"]) == 0
    out = results_dir / "t"
    applicable, not_built = run_eval.select(run_eval.load_questions())

    with (out / "runs.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == len(applicable)
    assert {r["status"] for r in rows} <= {"passed", "failed"}
    assert all(r["provider"] == "stub" for r in rows)

    summary = (out / "summary.md").read_text(encoding="utf-8")
    for heading in (
        "Runs passed",
        "Questions passed on every run",
        "## By group",
        "Unsupported figures",
        "95th percentile",
        "## Providers",
        "## Errors",
        "## Not yet built",
        "## Failures",
    ):
        assert heading in summary
    assert f"{len(not_built)} not yet built" in summary


def test_rescore_regrades_saved_answers(results_dir):
    run_eval.main(["--agent", "stub", "--runs", "1", "--only", "17-18", "--label", "r"])
    path = results_dir / "r" / "results.jsonl"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    records[0]["reply"] = "No idea."  # pretend the saved answer was different
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")

    assert run_eval.main(["--rescore", "--label", "r"]) == 0
    rescored = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r["status"] for r in rescored] == ["failed", "passed"]


def test_provider_error_counts_as_error_not_failure(monkeypatch):
    def refuse(*args, **kwargs):
        raise ProviderError("402 insufficient credits")

    monkeypatch.setattr(copper, "handle_message", refuse)
    question = run_eval.load_questions()[0]
    record = run_eval.run_one(question, 1, "stub", "scripted")
    assert record["status"] == "error"
    assert "provider error" in record["error"]


def test_retry_errors(results_dir, monkeypatch):
    real = copper.handle_message

    def refuse(*args, **kwargs):
        raise ProviderError("timed out")

    monkeypatch.setattr(copper, "handle_message", refuse)
    run_eval.main(["--agent", "stub", "--runs", "1", "--only", "1", "--label", "e"])
    monkeypatch.setattr(copper, "handle_message", real)
    assert run_eval.main(["--retry-errors", "--label", "e"]) == 0
    saved = (results_dir / "e" / "results.jsonl").read_text(encoding="utf-8")
    assert json.loads(saved.splitlines()[0])["status"] == "passed"


def test_ai_run_reminds_about_balance(results_dir, capsys):
    assert run_eval.main(["--agent", "ai", "--label", "a"]) == 2
    assert "openrouter.ai/credits" in capsys.readouterr().out


def test_stub_never_trades_or_changes_state(results_dir):
    run_eval.main(["--agent", "stub", "--runs", "1", "--label", "s"])
    path = results_dir / "s" / "results.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        assert r["fills"] == []
        assert r["before"]["positions"] == r["after"]["positions"]
        assert r["before"]["cash"] == r["after"]["cash"]
