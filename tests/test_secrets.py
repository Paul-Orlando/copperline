import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Built in two parts so this file doesn't match its own scan.
OPENROUTER_KEY_PREFIX = "sk-" + "or-"


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    return [line for line in out.splitlines() if line]


def test_no_env_file_committed():
    names = [Path(f).name for f in tracked_files()]
    assert ".env" not in names
    assert not [n for n in names if n.startswith(".env.") and n != ".env.example"]


def test_no_openrouter_keys_in_tracked_files():
    offenders = []
    for rel in tracked_files():
        path = ROOT / rel
        if not path.is_file():
            continue
        if OPENROUTER_KEY_PREFIX.encode() in path.read_bytes():
            offenders.append(rel)
    assert offenders == [], f"Possible API key in: {offenders}"
