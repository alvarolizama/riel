"""A stand-in `engine/run.py` for the plugin suite — the 5.1 run/shaping contract.

The bundled engine is the sole writer of the formats, and its own suite
(`tests/test_engine.py`, another worker's) pins it. The PLUGIN suite's job is
the layer around it — the handlers, the schemas, the gate, the dashboard and
the chip — and pinning that layer to a real engine would couple two suites
that two workers move at the same time. So the tests here run against THIS
stub: a faithful, tiny implementation of the contract the plugin codes to.

The contract (v5.1 — runs/shapings in place, frozen gate commands):

    run_verb(argv, worktree=None, out=None, err=None) -> int

  * one runner, explicit per-call sinks (never a global redirect), the
    worktree by parameter (no chdir);
  * verbs: `project new|validate|status`, `shape new|validate`,
    `run new|validate|activate|rebase|status|list|slice`, `note`, `todo`,
    `clean`, `check`;
  * `note` accepts `--json` (ONE JSON object on stdout with the structured
    result, human `message`, `todos`, etc.) and `--timeout N`; without
    `--json` it prints text;
  * `run status` and `run list` accept `--no-todos` (omitting `"todos"`);
    `run list` accepts `--run <slug>` as a filter (`[]` when absent);
  * `run status` answers `status` ("active"|"draft"), dict registers
    `claims` (covered|open), `gates` (passed|pending), `open` (open|closed);
  * `note --gate G --claim P --command CMD`: the ENGINE executes the command
    and records the evidence E# — a caller never passes an exit code.

The stub keeps each contract in `.riel/runs/<slug>.md` behind a ` ```riel-state `
fence — a real file the gate, the dashboard and the chip can all see.

`install(tools)` points a freshly-loaded `tools` module at this file (as the
engine), so the note derivation is exercised against the packaged
`engine/params.py` — the same source the real handlers will read.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

VERSION = "5.1.0"

ENGINE_PATH = Path(__file__).resolve()


def install(tools):
    """Point a `tools` module at the stub engine (its params stay the real ones)."""
    tools.ENGINE = ENGINE_PATH
    tools._ENGINE["module"] = None  # force the next call to (re)load — the stub
    return tools


# ----------------------------------------------------------------- state ----

_FENCE_OPEN = "```riel-state"
_FENCE_CLOSE = "```"


def _runs_dir(worktree):
    return os.path.join(worktree, ".riel", "runs")


def _contract_slugs(worktree):
    folder = _runs_dir(worktree)
    if not os.path.isdir(folder):
        return []
    return sorted(f[:-3] for f in os.listdir(folder)
                  if f.endswith(".md") and not f.endswith(".bak.md"))


def _normalize_slug(value):
    text = str(value or "").strip()
    if not text:
        return ""
    if "/" in text or "\\" in text:
        text = os.path.basename(text)
    if text.endswith(".md"):
        text = text[:-3]
    return text


def _state_path(worktree, slug=None):
    """One contract in .riel/runs/ — executed in place, no live file."""
    if slug:
        return os.path.join(_runs_dir(worktree), str(slug) + ".md")
    slugs = _contract_slugs(worktree)
    if len(slugs) == 1:
        return os.path.join(_runs_dir(worktree), slugs[0] + ".md")
    return ""


def _selector(argv):
    value = argv[argv.index("--run") + 1] if "--run" in argv else None
    return _normalize_slug(value) if value is not None else None


def _shaping_path(worktree):
    """The single shaping in .riel/shapings/, or "" — there is no loose file."""
    folder = os.path.join(worktree, ".riel", "shapings")
    if not os.path.isdir(folder):
        return ""
    files = sorted(f for f in os.listdir(folder) if f.endswith(".md"))
    return os.path.join(folder, files[0]) if len(files) == 1 else ""


def _empty_state():
    return {
        "format": "riel-run/v1",
        "status": "draft",
        "slug": "run",
        "revision": "r1",
        "goal": "",
        "next": None,
        "current_phase": None,
        "ready_phases": [],
        "claims": {},
        "gates": {},
        "open": {},
        "evidence": [],
        "done": False,
        "dirty_since_evidence": False,
        "scope_violations": [],
        "stuck_gates": {},
        "test_files": [],
    }


def _status_word(state):
    status = state.get("status")
    if status in ("active", "draft"):
        return status
    return "active" if state.get("active") else "draft"


def _load_state(worktree, slug=None):
    path = _state_path(worktree, slug)
    if not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if _FENCE_OPEN not in text:
        return None
    body = text.split(_FENCE_OPEN, 1)[1].split(_FENCE_CLOSE, 1)[0]
    try:
        state = json.loads(body)
    except ValueError:
        return None
    return state if isinstance(state, dict) else None


def _save_state(worktree, state, slug=None):
    os.makedirs(_runs_dir(worktree), exist_ok=True)
    body = (
        "# Run: {}\n\n```riel-state\n{}\n```\n".format(
            state.get("goal") or state.get("title") or "draft",
            json.dumps(state, ensure_ascii=False, indent=1))
    )
    with open(_state_path(worktree, slug or state.get("slug") or "run"),
              "w", encoding="utf-8") as fh:
        fh.write(body)


def seed(worktree, claims=(), gates=(), **extra):
    """Write a run state directly — what `run new` + a hand-edited definition produces.

    Claims and gates are created HERE (in the definition), never by `note`: the note
    only ever executes gates and records evidence against existing ids. The state
    uses the v5.1 shape: `status` ("active" by default here), dict registers,
    and an explicit `todos` list when given in *extra*.
    """
    state = _empty_state()
    state["status"] = "active"
    state["slug"] = extra.get("slug") or "run"
    if "active" in extra:  # tolerated convenience for old fixtures
        state["status"] = "active" if extra.pop("active") else "draft"
    state["claims"] = {c: "open" for c in claims}
    state["gates"] = {g: "pending" for g in gates}
    state.update(extra)
    if isinstance(extra.get("claims"), (list, tuple)):
        state["claims"] = {c: "open" for c in extra["claims"]}
    if isinstance(extra.get("gates"), (list, tuple)):
        state["gates"] = {g: "pending" for g in extra["gates"]}
    _save_state(worktree, state, state.get("slug"))
    return state


def _project_todos(state, slug):
    """The flat `{id, content, status, parent}` list — engine-namespaced ids."""
    explicit = state.get("todos")
    if isinstance(explicit, list):
        return [dict(row) if isinstance(row, dict) else row for row in explicit]
    prefix = "riel-{}-".format(slug)
    done = bool(state.get("done"))
    rows = [{
        "id": prefix + "goal",
        "content": "GOAL [{}]: {}".format(slug, state.get("goal") or "<empty>"),
        "status": "completed" if done else "pending",
    }]
    claims = state.get("claims") or {}
    if isinstance(claims, dict) and claims:
        all_done = all(v == "covered" for v in claims.values())
        rows.append({
            "id": prefix + "phase-P",
            "content": "PHASE P: evidence",
            "status": "completed" if all_done else "in_progress",
            "parent": prefix + "goal",
        })
        for index, (cid, word) in enumerate(claims.items()):
            rows.append({
                "id": prefix + "step-" + cid,
                "content": cid,
                "status": "completed" if word == "covered" else (
                    "in_progress" if index == 0 else "pending"),
                "parent": prefix + "phase-P",
            })
    return rows


def _status_payload(worktree, slug, state, include_todos=True):
    """The ONE status shape — `run status` prints it, `run list` folds it."""
    evidence = state.get("evidence") if isinstance(state.get("evidence"), list) else []
    payload = {
        "format": "riel-run/v1",
        "slug": slug,
        "run": ".riel/runs/{}.md".format(slug),
        "title": state.get("goal") or "",
        "goal": state.get("goal") or "",
        "revision": state.get("revision") or "r1",
        "status": _status_word(state),
        "current_phase": state.get("current_phase"),
        "ready_phases": list(state.get("ready_phases") or []),
        "next": state.get("next"),
        "claims": dict(state.get("claims") or {}),
        "gates": dict(state.get("gates") or {}),
        "open": dict(state.get("open") or {}),
        "evidence": {
            "total": len(evidence),
            "counted": sum(1 for e in evidence
                           if isinstance(e, dict) and e.get("passed")),
        },
        "done": bool(state.get("done")),
        "dirty_since_evidence": bool(state.get("dirty_since_evidence")),
        "scope_violations": list(state.get("scope_violations") or []),
        "stuck_gates": dict(state.get("stuck_gates") or {}),
        "test_files": list(state.get("test_files") or []),
        "focus": state.get("focus"),
    }
    if include_todos:
        payload["todos"] = _project_todos(state, slug)
    return payload


def _resolve_existing(worktree, selector):
    """(slug, state) for an existing contract, or (slug, None)."""
    if selector:
        slug = selector
    else:
        slugs = _contract_slugs(worktree)
        if len(slugs) != 1:
            return "", None
        slug = slugs[0]
    return slug, _load_state(worktree, slug)


# ----------------------------------------------------------------- verbs ----

_BARE = ("partial", "json")


def _note(argv, worktree, out, err):
    flags = {}
    gate_ids, claim_ids = [], []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("--gate", "--claim"):
            i += 1
            (gate_ids if arg == "--gate" else claim_ids).append(argv[i])
        elif arg.startswith("--") and arg[2:] in _BARE:
            flags[arg[2:]] = True
        elif arg.startswith("--"):
            i += 1
            if i >= len(argv):
                err.write("note: {} needs a value\n".format(arg))
                return 2
            flags[arg[2:].replace("-", "_")] = argv[i]
        else:
            err.write("note: unexpected positional {}\n".format(arg))
            return 2
        i += 1
    content = bool(gate_ids or claim_ids or any(
        k in flags for k in ("core", "core_slot", "open", "close", "settled_by",
                             "evidence", "command", "covering")))
    if not content:
        err.write("note needs at least one content flag\n")
        return 2

    selector = flags.get("run")
    slugs = _contract_slugs(worktree)
    if selector:
        slug = _normalize_slug(selector)
    elif len(slugs) == 1:
        slug = slugs[0]
    elif len(slugs) == 0:
        slug = "run"
    else:
        err.write("several contracts in .riel/runs/ — pass --run\n")
        return 2
    state = _load_state(worktree, slug)
    if state is None:
        state = {**_empty_state(), "slug": slug, "status": "active"}

    if flags.get("core"):
        core = state.setdefault("core", [])
        slot = flags.get("core_slot")
        if slot is not None:
            index = int(slot) - 1
            if 0 <= index < len(core):
                core[index] = flags["core"]
            else:
                core.append(flags["core"])
        else:
            core.append(flags["core"])
    if flags.get("open"):
        open_map = state.setdefault("open", {})
        qid = "Q{}".format(len(open_map) + 1)
        open_map[qid] = "open"
        state.setdefault("settled_by", {})[qid] = flags.get("settled_by", "")
    if flags.get("next"):
        state["next"] = flags["next"]

    gate_result = None
    if flags.get("command") is not None:
        with open(os.devnull, "wb") as devnull:
            code = subprocess.call(flags["command"], shell=True, cwd=worktree,
                                   stdout=devnull, stderr=devnull)
        partial = bool(flags.get("partial"))
        passed = (code == 0) and not partial
        gate_result = (code, passed)
        evidence_list = state.setdefault("evidence", [])
        evidence = {
            "id": "E{}".format(len(evidence_list) + 1),
            "gates": list(gate_ids), "command": flags["command"],
            "covering": flags.get("covering", ""), "exit_code": code,
            "partial": partial,
            "passed": passed,
        }
        evidence_list.append(evidence)
        gates = state.setdefault("gates", {})
        for gate in gate_ids:
            if gate in gates:
                gates[gate] = "passed" if passed else "pending"
        claims = state.setdefault("claims", {})
        for claim in claim_ids:
            if claim in claims:
                claims[claim] = "covered" if passed else "open"

    if "close" in flags:
        if not flags.get("evidence"):
            err.write("close requires --evidence\n")
            return 2
        qid = "Q{}".format(int(flags["close"]))
        open_map = state.get("open") or {}
        if qid not in open_map:
            err.write("no such open question: {}\n".format(qid))
            return 2
        open_map[qid] = "closed"
        state["open"] = open_map
        state.setdefault("settled_by_evidence", {})[qid] = flags["evidence"]

    claims_map = state.get("claims") or {}
    gates_map = state.get("gates") or {}
    if claims_map or gates_map:
        state["done"] = (all(v == "covered" for v in claims_map.values())
                         and all(v == "passed" for v in gates_map.values()))
    else:
        state["done"] = bool(state.get("done"))

    _save_state(worktree, state, slug)

    revision = str(state.get("revision") or "r1")
    claims_map = dict(claims_map)
    gates_map = dict(gates_map)
    evidence_ids = [e.get("id") for e in (state.get("evidence") or [])
                    if isinstance(e, dict) and e.get("id")]
    last_id = evidence_ids[-1] if evidence_ids else "-"
    claims_covered = sum(1 for v in claims_map.values() if v == "covered")
    gates_passed = sum(1 for v in gates_map.values() if v == "passed")
    done = bool(state.get("done"))
    message = (
        "noted {} — revision {} | {}/{} claims | {}/{} gates | done: {}"
        .format(last_id, revision, claims_covered, len(claims_map),
                gates_passed, len(gates_map), str(done).lower())
    )
    gate_exit_code = gate_result[0] if gate_result is not None else None
    gate_passed = gate_result[1] if gate_result is not None else None
    result = {
        "ok": True,
        "message": message,
        "evidence": evidence_ids,
        "revision": revision,
        "slug": slug,
        "gate_exit_code": gate_exit_code,
        "gate_passed": gate_passed,
        "claims": claims_map,
        "gates": gates_map,
        "claims_covered": claims_covered,
        "claims_total": len(claims_map),
        "done": done,
        "current_phase": state.get("current_phase"),
        "next": state.get("next") or None,
        "dirty_since_evidence": bool(state.get("dirty_since_evidence")),
        "scope_violations": list(state.get("scope_violations") or []),
        "stuck_gates": dict(state.get("stuck_gates") or {}),
        "open": dict(state.get("open") or {}),
        "test_files": list(state.get("test_files") or []),
        "todos": _project_todos(state, slug),
    }
    if flags.get("json"):
        out.write(json.dumps(result, ensure_ascii=False) + "\n")
    else:
        out.write(message + "\n")
        if gate_exit_code is not None:
            out.write("gate_exit_code: {} | gate_passed: {}\n".format(
                gate_exit_code, str(gate_passed).lower()))
    return 0


def _check(argv, worktree, out, err):
    if not argv:
        err.write("check needs FILE\n")
        return 2
    target = argv[0] if os.path.isabs(argv[0]) else os.path.join(worktree, argv[0])
    mermaid = "--mermaid" in argv[1:]
    halves = {
        "ship": {"passed": True, "stdout": "ship ok"},
        "digest": {"passed": True, "stdout": "digest A -> B"},
    }
    if not os.path.isfile(target):
        halves["ship"] = {"passed": False, "stdout": ""}
        body = {"passed": False, "file": target, "halves": halves}
    else:
        body = {"passed": True, "file": target, "halves": halves}
    if mermaid:
        body["halves"]["mermaid"] = {"passed": True, "stdout": "PASS: 1 block(s)"}
    out.write(json.dumps(body) + "\n")
    return 0 if body["passed"] else 1


def run_verb(argv, worktree=None, out=None, err=None):
    """The runner the plugin layer codes to: explicit sinks, worktree by parameter."""
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    worktree = os.path.abspath(worktree or os.getcwd())
    if argv[:1] == ["--worktree"]:
        worktree = os.path.abspath(argv[1])
        argv = argv[2:]
    verb = argv[0] if argv else ""

    if verb == "project":
        sub = argv[1] if len(argv) > 1 else ""
        if sub == "new":
            out.write("# Project: draft\n\n<!-- riel-project/v1 -->\n\n"
                      "## Objective\n{{objective}}\n\n## Graph\n"
                      "- S1: .riel/shapings/demo.md\n")
            return 0  # RENDERS — never writes
        if sub in ("validate", "status"):
            target = argv[2] if len(argv) > 2 else os.path.join(
                worktree, ".riel", "project.md")
            target = target if os.path.isabs(target) else os.path.join(worktree, target)
            if not os.path.isfile(target):
                err.write("no project file at {}\n".format(target))
                return 2
            with open(target, encoding="utf-8") as fh:
                text = fh.read()
            nodes = re.findall(r"^- (S\d+):\s*(.+)$", text, re.M)
            ok = "<!-- riel-project/v1 -->" in text and bool(nodes)
            if sub == "validate":
                if ok:
                    out.write("project ok\n")
                    return 0
                err.write("project is not valid: {}\n".format(target))
                return 1
            rows = {}
            for nid, ref in nodes:
                slug = os.path.basename(ref.strip())[:-3]
                archived = os.path.join(worktree, ".riel", "runs", slug + ".md")
                rows[nid] = {"shaping": ref.strip(), "slug": slug,
                             "status": "done" if os.path.isfile(archived) else "pending"}
            out.write(json.dumps({
                "format": "riel-project/v1", "nodes": rows,
                "done": bool(rows) and all(r["status"] == "done" for r in rows.values()),
            }) + "\n")
            return 0
        err.write("unknown project verb: {}\n".format(sub))
        return 2

    if verb == "shape":
        sub = argv[1] if len(argv) > 1 else ""
        if sub == "new":
            params = [argv[i + 1] for i, a in enumerate(argv) if a == "--param"]
            name = params[0].split("=", 1)[1] if params else "draft"
            uid = "shp_{:08x}".format(
                sum(ord(c) * (i + 1) for i, c in enumerate(name)) % 0xffffffff)
            out.write(
                "# Shaping: {}\n\n<!-- riel-shaping/v3 id:{} -->\n\n"
                "## Question\n{{{{question}}}}\n\n"
                "## Answer\n{{{{answer}}}} — supported by F1\n\n"
                "## Findings\n\n### F1: {{{{finding}}}}\n"
                "— source: {{{{source}}}}, confidence high\n\n"
                "## Facts\n- {{{{fact}}}}\n\n"
                "## Not wanted\n- A1: {{{{option}}}} — verdict: discarded: {{{{reason}}}}\n\n"
                "## What we want\n- We need {{{{need}}}}\n"
                "- Claim seeds: {{{{claim}}}} — supported by F1\n"
                "- Scope: in {{{{in}}}} · out {{{{out}}}}\n\n"
                "## Open\n- Q1: {{{{open_question}}}} — settled by: {{{{test}}}}\n".format(name, uid))
            return 0  # RENDERS the template — never writes
        if sub == "validate":
            target = argv[2] if len(argv) > 2 else _shaping_path(worktree)
            if not target:
                err.write("no shaping to validate — name one under .riel/shapings/\n")
                return 1
            target = target if os.path.isabs(target) else os.path.join(worktree, target)
            if os.path.isfile(target):
                with open(target, encoding="utf-8") as fh:
                    body = fh.read()
                ok = ("<!-- riel-shaping/v3 id:shp_" in body
                      and "## Question" in body and "## Answer" in body)
            else:
                ok = False
            if ok:
                out.write("shaping ok\n")
                return 0
            err.write("shaping is not valid: {}\n".format(target))
            return 1
        err.write("unknown shape verb: {}\n".format(sub))
        return 2

    if verb == "run":
        sub = argv[1] if len(argv) > 1 else ""
        sel = _selector(argv)
        if sub == "new":
            params = [argv[i + 1] for i, a in enumerate(argv) if a == "--param"]
            out.write(
                "# Run: {{{{title}}}}\n\n<!-- riel-run/v1 -->\n\n"
                "## Objective\n{{{{objective}}}}\n\n## Context\n\n### Why\n{{{{why}}}}\n\n"
                "## Constraints\n- {{{{constraint}}}}\n\n## Phases\n\n"
                "### F1: {{{{phase}}}}\n- RUN {{{{gate_command}}}}\n\n"
                "#### Claims\n- P1: {{{{claim}}}} — anchor: §F1#1\n\n"
                "#### Gates\n- G1: {{{{gate}}}}\n\n"
                "#### Deliverable\n- {{{{phase_deliverable}}}}\n\n"
                "## Deliverable\n{{{{deliverable}}}}\n\n## DO NOT\n- {{{{do_not}}}}\n")
            if params:
                out.write("\n<!-- params: {} -->\n".format(", ".join(params)))
            return 0  # PRINTS the draft — never writes
        if sub == "validate":
            slug, state = _resolve_existing(worktree, sel)
            if state is None:
                err.write("run is not valid: no readable contract in .riel/runs/\n")
                return 1
            out.write("run ok\n")
            return 0
        if sub == "activate":
            slug, state = _resolve_existing(worktree, sel)
            if state is None:
                err.write("nothing to activate: no contract in .riel/runs/\n")
                return 1
            state["status"] = "active"
            _save_state(worktree, state, slug)
            out.write("run activated\n")
            return 0
        if sub == "rebase":
            slug, state = _resolve_existing(worktree, sel)
            if state is None:
                err.write("nothing to rebase: no contract in .riel/runs/\n")
                return 1
            if isinstance(state.get("claims"), dict):
                state["claims"] = {k: "open" for k in state["claims"]}
            if isinstance(state.get("gates"), dict):
                state["gates"] = {k: "pending" for k in state["gates"]}
            state["done"] = False
            state["rebased"] = True
            _save_state(worktree, state, slug)
            out.write("run rebased\n")
            return 0
        if sub == "status":
            if sel:
                slug = sel
                path = _state_path(worktree, slug)
                if not os.path.isfile(path):
                    err.write("no contract in .riel/runs/: {}\n".format(slug))
                    return 1
            else:
                slugs = _contract_slugs(worktree)
                if len(slugs) != 1:
                    err.write("no single contract in .riel/runs/\n")
                    return 1
                slug = slugs[0]
                path = _state_path(worktree, slug)
            state = _load_state(worktree, slug)
            if state is None:
                err.write("the run state is unreadable\n")
                return 1
            if state.get("error"):
                out.write(json.dumps({"slug": slug, "error": state["error"]}) + "\n")
                return 0
            payload = _status_payload(worktree, slug, state,
                                      include_todos="--no-todos" not in argv)
            out.write(json.dumps(payload, ensure_ascii=False) + "\n")
            return 0
        if sub == "list":
            include_todos = "--no-todos" not in argv
            rows = []
            for slug in _contract_slugs(worktree):
                if sel and slug != sel:
                    continue
                state = _load_state(worktree, slug)
                if state is None:
                    rows.append({"slug": slug,
                                 "run": ".riel/runs/{}.md".format(slug),
                                 "error": "the run state is unreadable"})
                    continue
                if state.get("error"):
                    rows.append({"slug": slug,
                                 "run": ".riel/runs/{}.md".format(slug),
                                 "error": state["error"]})
                    continue
                rows.append(_status_payload(worktree, slug, state, include_todos))
            out.write(json.dumps({"format": "riel-contracts/v1",
                                  "contracts": rows}, ensure_ascii=False) + "\n")
            return 0
        if sub == "slice":
            if len(argv) < 3:
                err.write("slice needs a phase id\n")
                return 2
            out.write("# Run slice: {}\n".format(argv[2]))
            return 0
        err.write("unknown run verb: {}\n".format(sub))
        return 2

    if verb == "note":
        return _note(argv[1:], worktree, out, err)

    if verb == "todo":
        slug, state = _resolve_existing(worktree, _selector(argv))
        state = state or _empty_state()
        out.write(json.dumps(_project_todos(state, slug or "run"),
                             ensure_ascii=False) + "\n")
        return 0

    if verb == "clean":
        # The contract: EVERYTHING inside .riel/ goes except .run.lock and
        # archive/; archiving is opt-in and lands in .riel/archive/.
        riel = os.path.join(worktree, ".riel")
        if not os.path.isdir(riel):
            out.write("nothing to clean\n")
            return 0
        if "--archive" in argv[1:]:
            dest = os.path.join(riel, "archive", "stub")
            n = 1
            while os.path.exists(dest):
                dest = os.path.join(riel, "archive", "stub-%d" % n)
                n += 1
            for root, _dirs, files in os.walk(riel):
                if os.path.commonpath([root, dest]) == dest:
                    continue
                for name in files:
                    src = os.path.join(root, name)
                    dst = os.path.join(dest, os.path.relpath(src, riel))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
        entries = [e for e in sorted(os.listdir(riel))
                   if e not in (".run.lock", "archive")]
        if "--archive" in argv[1:]:
            out.write("cleaned {} entry(ies) — archived\n".format(len(entries)))
        else:
            out.write("cleaned {} entry(ies) — no archive\n".format(len(entries)))
        for name in entries:
            path = os.path.join(riel, name)
            if os.path.islink(path) or os.path.isfile(path):
                os.unlink(path)
            elif os.path.isdir(path):
                shutil.rmtree(path)
        return 0

    if verb == "check":
        return _check(argv[1:], worktree, out, err)

    err.write("unknown verb: {}\n".format(verb))
    return 2


if __name__ == "__main__":  # pragma: no cover - the subprocess fallback shape
    worktree = os.getcwd()
    args = sys.argv[1:]
    if args[:1] == ["--worktree"]:
        worktree = args[1]
        args = args[2:]
    sys.exit(run_verb(args, worktree=worktree))
