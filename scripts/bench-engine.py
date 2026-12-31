#!/usr/bin/env python3
"""Measure v6 engine dispatch latency in-process and via the CLI subprocess.

The fixture is a real git worktree with N v6 runs created through the engine's
`dispatch` (`.riel/runs/<slug>.json` plus its generated `.md` view). Three
operations are timed over N calls each:

  * `run status` on the first contract,
  * `run list` across all N contracts,
  * `note write` (a text note on the first contract).

For every operation the script reports milliseconds per call in-process
(`engine.dispatch(request, worktree)`) and via the CLI fallback
(`python3 run.py --worktree DIR '<json request>'`), plus the speedup ratio.
Results are printed as one JSON object.

Usage:
    python3 scripts/bench-engine.py [N]      # N defaults to 200
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(REPO, "hermes_plugin", "riel", "engine", "run.py")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 200


def load_engine():
    spec = importlib.util.spec_from_file_location("riel_bench_engine", ENGINE)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load engine")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "dispatch", None)):
        raise RuntimeError("the engine does not expose dispatch()")
    return module


def init_git_worktree(worktree):
    """A tiny committed repo so the engine sees a real git worktree."""
    src = os.path.join(worktree, "src")
    os.makedirs(src, exist_ok=True)
    with open(os.path.join(src, "status.py"), "w", encoding="utf-8") as handle:
        handle.write("# benchmark fixture\n\ndef status():\n    return 0\n")
    try:
        subprocess.run(["git", "init", "-q"], cwd=worktree, check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "add", "-A"], cwd=worktree, check=True,
                       capture_output=True, text=True)
        subprocess.run(
            ["git", "-c", "user.email=bench@example.com",
             "-c", "user.name=bench", "commit", "-q", "-m", "bench fixture"],
            cwd=worktree, check=True, capture_output=True, text=True,
        )
    except Exception:
        # Git may be absent; the engine still works (without git scope checks).
        pass


def run_spec(index):
    return {
        "objective": "Benchmark run %d" % index,
        "title": "Benchmark run %d" % index,
        "deliverable": "A latency measurement.",
        "constraints": ["stdlib only"],
        "do_not": ["write outside the benchmark worktree"],
        "phases": [{
            "id": "F1",
            "title": "measure",
            "steps": ["create fixture", "measure latency"],
            "claims": [{"id": "P1", "text": "status parses"}],
            "gates": [{
                "id": "G1",
                "label": "bench gate",
                "cmd": "true",
                "proves": ["P1"],
            }],
        }],
    }


def require_ok(result, label):
    if not isinstance(result, dict) or not result.get("ok"):
        detail = result.get("error") if isinstance(result, dict) else repr(result)
        raise RuntimeError("%s failed: %s" % (label, detail))
    return result


def measure_in_process(module, worktree, requests, iterations):
    started = time.perf_counter()
    for index in range(iterations):
        request = requests[index % len(requests)]
        require_ok(module.dispatch(request, worktree), "in-process " + request["action"])
    return (time.perf_counter() - started) / iterations * 1000.0


def measure_subprocess(worktree, requests, iterations):
    started = time.perf_counter()
    for index in range(iterations):
        request = requests[index % len(requests)]
        payload = json.dumps(request, ensure_ascii=False)
        proc = subprocess.run(
            [sys.executable, ENGINE, "--worktree", worktree, payload],
            cwd=worktree, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                "subprocess %s failed (exit %s): %s"
                % (request["action"], proc.returncode, (proc.stderr or "").strip())
            )
    return (time.perf_counter() - started) / iterations * 1000.0


def main():
    module = load_engine()
    with tempfile.TemporaryDirectory(prefix="riel-bench-") as worktree:
        init_git_worktree(worktree)
        for index in range(N):
            slug = "bench-%03d" % index
            require_ok(module.dispatch({
                "resource": "run",
                "action": "create",
                "args": {"slug": slug, "spec": run_spec(index)},
            }, worktree), "create " + slug)
        first = "bench-000" if N > 0 else "bench"
        requests = {
            "status": {
                "resource": "run", "action": "status", "args": {"slug": first},
            },
            "list": {
                "resource": "run", "action": "list", "args": {},
            },
            "note": {
                "resource": "note", "action": "write",
                "args": {"slug": first, "text": "bench tick"},
            },
        }
        report = {"n": N, "runs": N, "operations": {}}
        for name in ("status", "list", "note"):
            request = requests[name]
            in_process = measure_in_process(module, worktree, [request], N)
            subprocess_ms = measure_subprocess(worktree, [request], N)
            report["operations"][name] = {
                "in_process_ms": round(in_process, 3),
                "subprocess_ms": round(subprocess_ms, 3),
                "speedup": round(subprocess_ms / in_process, 2) if in_process else None,
            }
        print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
