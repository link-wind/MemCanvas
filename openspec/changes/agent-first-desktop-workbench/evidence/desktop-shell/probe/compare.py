"""Run 20 alternating native comparisons after one separate migration sample."""

import hashlib
import json
import shutil
import sqlite3
import sys
from pathlib import Path

from sample import engine, q, test


def measure(apps, seed):
    db = Path(".memcanvas/default_workspace/memcanvas.db")
    initial = hashlib.sha256((seed / db).read_bytes()).hexdigest()
    print("initial db sha256", initial, flush=True)
    for name in apps:
        home = q / name
        home.mkdir()
        shutil.copytree(seed / ".memcanvas", home / ".memcanvas")
        assert hashlib.sha256((home / db).read_bytes()).hexdigest() == initial
    with (q / "paired.jsonl").open("x") as out:
        for i in range(21):
            order = list(apps) if i % 2 == 0 else list(reversed(apps))
            for name in order:
                app, home = apps[name], q / name
                native = test(app, home, legacy=name == "installed")
                row = dict(i=i, group=name, **native, **engine(app, home))
                print(json.dumps(row), file=out, flush=True)
                print(row, flush=True)
    for name in apps:
        with sqlite3.connect((q / name / db).as_uri() + "?mode=ro", uri=True) as conn:
            assert conn.execute("PRAGMA quick_check").fetchone() == ("ok",)
            assert conn.execute("SELECT COUNT(*) FROM agent_runs").fetchone() == (0,)
            assert conn.execute("SELECT COUNT(*) FROM canvases").fetchone() == (3,)


def engine_pairs(apps):
    with (q / "engine-only.jsonl").open("x") as out:
        for i in range(60):
            for name in list(apps) if i % 2 == 0 else list(reversed(apps)):
                home = q / name
                assert (home / ".memcanvas/default_workspace/memcanvas.db").is_file()
                row = dict(i=i, group=name, **engine(apps[name], home))
                print(json.dumps(row), file=out, flush=True)


def offline_home(name):
    home = q / name
    home.mkdir()
    (home / ".memcanvas").mkdir()
    (home / ".memcanvas/providers.toml").write_text(
        '[providers.magpie]\nbase_url="http://127.0.0.1:1/v1"\n'
    )
    return home


if __name__ == "__main__":
    old, new = (Path(arg).resolve() for arg in sys.argv[1:3])
    apps = {"installed": old, "candidate": new}
    if sys.argv[3:] == ["--engines-only"]:
        engine_pairs(apps)
    elif not sys.argv[3:]:
        # Only copy a fixture created by this run. Never copy the user's HOME.
        seed = offline_home("seed")
        test(old, seed, legacy=True)
        first = offline_home("first-use")
        with (q / "first.json").open("x") as out:
            json.dump({**test(new, first), **engine(new, first)}, out)
        measure(apps, seed)
    else:
        raise SystemExit("Usage: compare.py INSTALLED_APP NEW_APP [--engines-only]")
