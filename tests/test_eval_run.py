import csv
import json

import pytest

from app.agents import copper
from app.agents.base import ProviderError
from app.settings import Settings
from eval import run_eval
from tests.fakes import FakeModel, Status, scripted_respond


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


def test_ai_run_with_a_fake_model(results_dir, capsys, monkeypatch):
    model = FakeModel(respond=scripted_respond)
    monkeypatch.setattr(run_eval, "ai_client", lambda agent, name, provider=None: model.client())
    assert run_eval.main(["--agent", "ai", "--runs", "1", "--only", "1,8,22", "--label", "a"]) == 0
    assert "openrouter.ai/credits" in capsys.readouterr().out  # the balance reminder
    records = run_eval.load_records(results_dir / "a")
    assert [r["provider"] for r in records] == ["Cerebras"] * 3
    assert {r["question_id"]: r["status"] for r in records}[1] == "passed"
    q8 = next(r for r in records if r["question_id"] == 8)  # auto-execute on for this one
    assert q8["auto_execute"] is True and len(q8["fills"]) == 1
    assert all(r["cost_usd"] > 0 for r in records)
    summary = (results_dir / "a" / "summary.md").read_text(encoding="utf-8")
    assert "Withheld figures" in summary and "| Cerebras | 3 |" in summary


def test_provider_option_pins_the_comparison_provider(results_dir, monkeypatch):
    seen = []
    base = Settings(_env_file=None)  # the defaults, whatever a local .env says
    monkeypatch.setattr(run_eval, "get_settings", lambda: base)

    def fake_get_ai_client(settings):
        seen.append((settings.openrouter_model, settings.openrouter_provider))
        return FakeModel(respond=scripted_respond).client()

    monkeypatch.setattr(run_eval, "get_ai_client", fake_get_ai_client)
    args = ["--agent", "ai", "--runs", "1", "--only", "1", "--model", "openai/gpt-oss-20b"]
    run_eval.main([*args, "--provider", "groq", "--label", "c"])
    run_eval.main(["--agent", "ai", "--runs", "1", "--only", "1", "--label", "d"])
    assert seen == [("openai/gpt-oss-20b", "groq"), ("openai/gpt-oss-120b", "cerebras")]
    meta = json.loads((results_dir / "c" / "meta.json").read_text(encoding="utf-8"))
    assert meta["provider_setting"] == "groq"
    assert base.openrouter_provider == "cerebras"  # the app's own setting is never changed


def test_ai_run_without_a_key_stops(results_dir, monkeypatch):
    monkeypatch.setattr(run_eval, "get_ai_client", lambda settings: None)
    with pytest.raises(SystemExit, match="OPENROUTER_API_KEY"):
        run_eval.main(["--agent", "ai", "--runs", "1", "--label", "k"])


def test_a_402_stops_the_run_with_no_retries(results_dir, monkeypatch, capsys):
    model = FakeModel(respond=lambda body: Status(402, "Insufficient credits"))
    monkeypatch.setattr(run_eval, "ai_client", lambda agent, name, provider=None: model.client())
    run_eval.main(["--agent", "ai", "--runs", "3", "--only", "1-5", "--label", "p"])
    assert len(model.requests) == 1  # stopped after the first refusal
    assert "check the balance" in capsys.readouterr().err
    [record] = run_eval.load_records(results_dir / "p")
    assert record["status"] == "error" and record["error_kind"] == "payment"


def test_stub_never_trades_or_changes_state(results_dir):
    run_eval.main(["--agent", "stub", "--runs", "1", "--label", "s"])
    path = results_dir / "s" / "results.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("auto_execute"):  # question 8: auto-execute on, within its caps
            assert [f["ticker"] for f in r["fills"]] == ["TSLA"]
            continue
        assert r["fills"] == []
        assert r["before"]["positions"] == r["after"]["positions"]
        assert r["before"]["cash"] == r["after"]["cash"]
