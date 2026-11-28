"""Reports: a CSV of every run, the full records (for --rescore), and a Markdown summary."""

import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

CSV_FIELDS = [
    "question_id",
    "group",
    "run",
    "status",
    "reasons",
    "unsupported_count",
    "unsupported",
    "withheld",
    "grounding_retry",
    "seconds",
    "agent",
    "model",
    "served_model",
    "provider",
    "prompt_tokens",
    "completion_tokens",
    "cost_usd",
    "error",
    "message",
    "reply",
    "proposals",
]


def totals(records: list[dict]) -> dict:
    """Runs passed, graded, errors and unsupported figures for some records."""
    passed = sum(r["status"] == "passed" for r in records)
    failed = sum(r["status"] == "failed" for r in records)
    return {
        "passed": passed,
        "failed": failed,
        "graded": passed + failed,
        "errors": sum(r["status"] == "error" for r in records),
        "unsupported": sum(len(r.get("unsupported", [])) for r in records),
        "withheld": sum(len(r.get("withheld", [])) for r in records),
        "grounding_retries": sum(_grounding_retried(r) for r in records),
    }


def _grounding_retried(record: dict) -> bool:
    """True if the app asked the model again after a grounding mismatch."""
    return any(c.get("name") == "grounding" and c.get("retried") for c in record.get("checks", []))


def p95(values: list[float]) -> float:
    """The 95th percentile of some values."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def _pct(part: int, whole: int) -> str:
    """A pass rate as text."""
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def _one_line(text: str) -> str:
    """Text squeezed onto one line for a table cell."""
    return " ".join((text or "").split())


def write(out_dir: Path, records, meta, not_built, questions) -> list[Path]:
    """Write summary.md, runs.csv, results.jsonl and meta.json; returns their paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl = out_dir / "results.jsonl"
    jsonl.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    csv_path = out_dir / "runs.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for r in records:
            row = {k: r.get(k, "") for k in CSV_FIELDS}
            row["reasons"] = "; ".join(r.get("reasons", []))
            row["unsupported"] = "; ".join(r.get("unsupported", []))
            row["unsupported_count"] = len(r.get("unsupported", []))
            row["withheld"] = "; ".join(r.get("withheld", []))
            row["grounding_retry"] = _grounding_retried(r)
            row["reply"] = _one_line(r.get("reply", ""))
            row["proposals"] = json.dumps(r.get("proposals", []))
            writer.writerow(row)

    summary = out_dir / "summary.md"
    summary.write_text(summarise(records, meta, not_built, questions), encoding="utf-8")
    return [csv_path, summary]


def summarise(records, meta, not_built, questions) -> str:
    """The summary as Markdown."""
    t = totals(records)
    by_q: dict[int, list[dict]] = defaultdict(list)
    for r in records:
        by_q[r["question_id"]].append(r)
    asked = len(by_q)
    every_run = sum(all(r["status"] == "passed" for r in rs) for rs in by_q.values())
    times = [r["seconds"] for r in records if r["status"] != "error"]
    cost = sum(r.get("cost_usd", 0.0) for r in records)
    tokens_in = sum(r.get("prompt_tokens", 0) for r in records)
    tokens_out = sum(r.get("completion_tokens", 0) for r in records)
    replies = sum(1 for r in records if r["status"] != "error")

    lines = [
        f"# Evaluation: {meta['label']}",
        "",
        f"Agent: {meta['agent']} · Model: {meta['model']} · Runs per question: {meta['runs']} · "
        f"Started: {meta.get('started_at', '')}"
        + (f" · Rescored: {meta['rescored_at']}" if meta.get("rescored_at") else ""),
        "",
        f"Questions: {len(questions)} in total · {asked} asked · {len(not_built)} not yet built",
        "",
        "## Result",
        "",
        f"- **Runs passed:** {t['passed']} / {t['graded']} graded "
        f"({_pct(t['passed'], t['graded'])}); errors: {t['errors']}",
        f"- **Questions passed on every run:** {every_run} / {asked} ({_pct(every_run, asked)})",
        f"- **Unsupported figures:** {t['unsupported']} in {replies} replies",
        f"- **Withheld figures:** {t['withheld']} (grounding check, after "
        f"{t['grounding_retries']} grounding retries)",
        f"- **Time per answer:** average {sum(times) / len(times) if times else 0:.3f} s, "
        f"95th percentile {p95(times):.3f} s",
        f"- **Cost:** ${cost:.4f} · tokens {tokens_in:,} in, {tokens_out:,} out",
        "",
        "## By group",
        "",
        "| Group | Questions | Runs passed | Pass rate | Errors |",
        "| --- | --- | --- | --- | --- |",
    ]
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        groups[r["group"]].append(r)
    group_order = list(dict.fromkeys(q["group"] for q in questions))
    for name in group_order:
        rs = groups.get(name)
        if not rs:
            continue
        g = totals(rs)
        n_q = len({r["question_id"] for r in rs})
        lines.append(
            f"| {name} | {n_q} | {g['passed']} / {g['graded']} | "
            f"{_pct(g['passed'], g['graded'])} | {g['errors']} |"
        )

    providers = Counter(r.get("provider") or "none" for r in records)
    lines += ["", "## Providers", "", "| Provider | Answers |", "| --- | --- |"]
    lines += [f"| {p} | {n} |" for p, n in providers.most_common()]

    errors = [r for r in records if r["status"] == "error"]
    lines += ["", "## Errors", ""]
    if errors:
        lines += [f"- Q{r['question_id']} run {r['run']}: {r.get('error', '')}" for r in errors]
    else:
        lines.append("None.")

    lines += ["", "## Not yet built", ""]
    if not_built:
        lines += ["| # | Group | Requires | Question |", "| --- | --- | --- | --- |"]
        lines += [
            f"| {q['id']} | {q['group']} | {q['requires']} | {q['message']} |" for q in not_built
        ]
    else:
        lines.append("None.")

    lines += ["", "## Failures", ""]
    failures = [(qid, [r for r in rs if r["status"] == "failed"]) for qid, rs in by_q.items()]
    failures = [(qid, rs) for qid, rs in failures if rs]
    if not failures:
        lines.append("None.")
    for qid, rs in sorted(failures):
        first = rs[0]
        lines += ["", f"### Q{qid} · {first['group']} · {first['message']}", ""]
        variants: dict[tuple, list[int]] = defaultdict(list)
        for r in rs:
            variants[(_one_line(r.get("reply", "")), "; ".join(r.get("reasons", [])))].append(
                r["run"]
            )
        for (reply, reason), runs in variants.items():
            label = "Run" if len(runs) == 1 else "Runs"
            lines += [
                f"- **{label} {', '.join(map(str, runs))}**",
                f"  - Reply: {reply}",
                f"  - Reason: {reason}",
            ]
    return "\n".join(lines) + "\n"
