import http.client
import json
import os
import pathlib
import queue
import secrets
import statistics
import subprocess
import sys
import threading
import time

# Copy this script and probe.swift to a fresh temporary directory before use.
q = pathlib.Path(__file__).resolve().parent


def launch(app, home):
    env = dict(
        HOME=str(home),
        CFFIXED_USER_HOME=str(home),
        MEMCANVAS_SEED_DEMO="1",
        MEMCANVAS_PROVIDERS_TOML=str(home / ".memcanvas/providers.toml"),
        PATH="/usr/bin:/bin:/usr/sbin:/sbin",
        LANG="en_US.UTF-8",
        TMPDIR=os.environ["TMPDIR"],
    )
    return subprocess.Popen(
        [str(app / "Contents/MacOS/memcanvas-desktop")],
        cwd=q,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=(q / "app.stderr").open("ab"),
    )


def test(app, home, diag=False, *, legacy=False):
    start = time.monotonic()
    p = launch(app, home)
    try:
        probe = subprocess.Popen(
            [str(q / "probe"), str(p.pid)]
            + (["inspect"] if diag else ["legacy"] if legacy else []),
            stdout=subprocess.PIPE,
            text=True,
        )
        line = probe.stdout.readline().strip()
        ms = round((time.monotonic() - start) * 1000, 1)
        if line != "input-ok":
            raise RuntimeError([line, p.poll()])
        rss = int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(p.pid)]).strip() or -1)
        try:
            rest = probe.communicate(timeout=20 if diag else 8)[0]
        except subprocess.TimeoutExpired:
            probe.terminate()
            probe.wait(timeout=5)
            raise
        if diag:
            print(rest.strip())
        assert probe.returncode == 0
        p.wait(timeout=5)
        return dict(input_ms=ms, desktop_rss_kib=rss)
    finally:
        if p.poll() is None:
            p.terminate()
        p.wait(timeout=6)


def engine(app, home):
    env = dict(
        HOME=str(home),
        CFFIXED_USER_HOME=str(home),
        MEMCANVAS_PROVIDERS_TOML=str(home / ".memcanvas/providers.toml"),
        PATH="/usr/bin:/bin:/usr/sbin:/sbin",
        LANG="en_US.UTF-8",
        TMPDIR=os.environ["TMPDIR"],
        MEMCANVAS_AUTH_TOKEN=secrets.token_hex(32),
    )
    start = time.monotonic()
    with subprocess.Popen(
        [
            str(app / "Contents/MacOS/memcanvas-sidecar"),
            "--sidecar",
            "--parent-pid",
            str(os.getpid()),
            "--port",
            "0",
        ],
        cwd=q,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:
        try:
            data = queue.Queue()

            def read():
                for line in proc.stdout:
                    frame = json.loads(line)
                    if frame.get("event") == "ready":
                        data.put(frame)
                        return

            threading.Thread(target=read, daemon=True).start()
            frame = data.get(timeout=45)
            ready = round((time.monotonic() - start) * 1000, 1)
            client = http.client.HTTPConnection("127.0.0.1", frame["port"], timeout=4)
            client.request(
                "GET",
                "/api/workspace",
                headers={"Authorization": "Bearer " + env["MEMCANVAS_AUTH_TOKEN"]},
            )
            response = client.getresponse()
            state = json.loads(response.read())
            elapsed = round((time.monotonic() - start) * 1000, 1)
            assert response.status == 200 and pathlib.Path(
                state["workspace_dir"]
            ).resolve().is_relative_to(home.resolve())
            client.close()
            return dict(ready_ms=ready, request_ms=elapsed)
        finally:
            proc.stdin.close()
            if proc.wait(timeout=6) != 0:
                raise RuntimeError("Unclean exit")


if __name__ == "__main__":
    app = pathlib.Path(sys.argv[1]).resolve()
    if sys.argv[2] not in ("baseline", "candidate", "inspect"):
        raise SystemExit("Use baseline, candidate or inspect")
    output = q / (sys.argv[2] + ".jsonl")
    home = q / "bench"
    (home / ".memcanvas").mkdir(exist_ok=True, parents=True)
    providers = home / ".memcanvas/providers.toml"
    offline = '[providers.magpie]\nbase_url="http://127.0.0.1:1/v1"\n'
    if providers.exists():
        if providers.read_text() != offline:
            raise SystemExit("Expected a clean test home")
    else:
        providers.write_text(offline)
    if sys.argv[2] == "inspect":
        print(test(app, home, True))
        sys.exit()
    runs = []
    with output.open("x") as f:
        for i in range(21):
            native = test(app, home)
            row = dict(i=i, **native, **engine(app, home))
            print(json.dumps(row), file=f, flush=True)
            if i:
                runs.append(row)
    print(
        {
            k: [statistics.median(r[k] for r in runs), sorted(r[k] for r in runs)[18]]
            for k in runs[0]
            if k != "i"
        }
    )
