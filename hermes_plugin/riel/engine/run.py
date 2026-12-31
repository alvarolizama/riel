"""Riel v6.1.0 engine — one stdlib file behind one JSON dispatch.

Public surface:

    from engine.run import dispatch, VERSION
    dispatch({"resource": "run"|"shape"|"project"|"note"|"clean",
              "action": "...", "args": {...}}, worktree) -> dict

Storage layout (Riel v6.1.0):

    .riel/runs/<slug>.json      format riel-run/v2 (JSON only, no .md on disk)
    .riel/shapings/<slug>.md    editable Markdown shaping (no shaping .json)
    .riel/project.json          format riel-project/v2 (JSON only, no .md)
    .riel/logs/E<N>.log         raw gate output
    .riel/archive/<ts>/...      backups / archived runs
    .riel/.run.lock             short fcntl.flock for writes only

Run Markdown is rendered in memory on demand (`run status` with
`include_markdown: true`) and never written to disk.

CLI: python3 run.py --worktree DIR "JSON_REQUEST"  (one JSON line on stdout)
     python3 run.py --version
"""
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time

VERSION = "6.1.0"

RUN_FORMAT = "riel-run/v2"
SHAPE_FORMAT = "riel-shape/v4"
PROJECT_FORMAT = "riel-project/v2"

RIEL_DIR = ".riel"
RUNS_DIR = "runs"
SHAPINGS_DIR = "shapings"
LOGS_DIR = "logs"
ARCHIVE_DIR = "archive"
LOCK_NAME = ".run.lock"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PLACEHOLDER_RE = re.compile(r"\{\{([^{}]+)\}\}")
GATE_ID_RE = re.compile(r"^G\d+$")
CLAIM_ID_RE = re.compile(r"^P\d+$")
PHASE_ID_RE = re.compile(r"^F\d+$")
Q_ID_RE = re.compile(r"^Q\d+$")
EV_ID_RE = re.compile(r"^E\d+$")

LIFECYCLES = ("draft", "active", "paused", "done", "superseded", "abandoned")
RUN_ACTIONS = ("create", "status", "list", "validate", "update", "activate",
               "pause", "resume", "supersede", "abandon", "archive", "slice")
SHAPE_ACTIONS = ("create", "update", "validate", "status", "list")
PROJECT_ACTIONS = ("create", "update", "status", "validate")
NOTE_ACTIONS = ("write",)
CLEAN_ACTIONS = ("run",)

OUT_TAIL_CHARS = 2000
NOTE_SNIPPET_CHARS = 2000
STUCK_THRESHOLD = 3
MAX_NOTES = 100
DEFAULT_TIMEOUT = 120.0

_EXT_RE = re.compile(
    r"\.(py|ex|exs|js|ts|go|json|md|toml|yaml|yml|sh|sql|css|html|rs|rb|swift"
    r"|kt|java|c|h|cpp)$")
_NON_FILE_RE = re.compile(r"^(https?://|cmd:|owner:|decision:|note:)")
_REPO_REF_RE = re.compile(
    r"^(?:repo|repository)@([^:\s]+):([^\s:#]+)(?::(\d+)(?:-(\d+))?)?(?:#(\S+))?(?:\s.*)?$")
_LINE_REF_RE = re.compile(
    r"^([^\s:#]+):(\d+)(?:-(\d+))?(?:#(\S+))?(?:\s.*)?$")


class EngineError(Exception):
    """A clean, user-facing failure. `.code` is the process exit code (2)."""

    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------- helpers ----

def _norm_ws(text):
    return " ".join(str(text or "").split())


def _now():
    return float(time.time())


def _sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonical_json(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _riel_root(worktree):
    return os.path.join(worktree, RIEL_DIR)


def _runs_dir(worktree):
    return os.path.join(_riel_root(worktree), RUNS_DIR)


def _shapings_dir(worktree):
    return os.path.join(_riel_root(worktree), SHAPINGS_DIR)


def _logs_dir(worktree):
    return os.path.join(_riel_root(worktree), LOGS_DIR)


def _archive_dir(worktree):
    return os.path.join(_riel_root(worktree), ARCHIVE_DIR)


def _lock_path(worktree):
    return os.path.join(_riel_root(worktree), LOCK_NAME)


def _rel_riel(worktree, path):
    rel = os.path.relpath(path, worktree)
    return rel.replace(os.sep, "/")


class _Locked:
    """Cross-process exclusive flock held briefly around writes only."""

    def __init__(self, worktree):
        self.lock_path = _lock_path(worktree)
        self.fh = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        self.fh = open(self.lock_path, "a+")
        if fcntl is not None:
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        if self.fh is not None:
            try:
                if fcntl is not None:
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
            finally:
                self.fh.close()
                self.fh = None
        return False


def _atomic_write(path, text):
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".riel-tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise EngineError("cannot read {}: {}".format(path, exc))
    return data


def _placeholder_issues(prefix, value):
    """Reject leftover {{placeholder}} tokens in any string inside `value`."""
    issues = []

    def walk(node, where):
        if isinstance(node, str):
            for m in PLACEHOLDER_RE.finditer(node):
                issues.append("{} unfilled placeholder {{{{{}}}}} at {}".format(
                    prefix, m.group(1), where))
        elif isinstance(node, list):
            for i, item in enumerate(node):
                walk(item, "{}[{}]".format(where, i))
        elif isinstance(node, dict):
            for k, v in node.items():
                walk(v, "{}.{}".format(where, k) if where else str(k))

    walk(value, "")
    return issues


# ------------------------------------------------------------- git --------

def _unquote_git_path(raw):
    if raw.startswith('"') and raw.endswith('"'):
        try:
            return bytes(raw[1:-1], "utf-8").decode("unicode_escape")
        except Exception:
            return raw[1:-1]
    return raw


def _blob_sha_file(path):
    """Git blob object id for one worktree path, or a sentinel token."""
    try:
        if os.path.islink(path):
            data = os.readlink(path).encode("utf-8", "surrogateescape")
            h = hashlib.sha1()
            h.update(b"blob %d\0" % len(data))
            h.update(data)
            return h.hexdigest()
        if not os.path.isfile(path):
            return "MISSING"
        size = os.path.getsize(path)
        h = hashlib.sha1()
        h.update(b"blob %d\0" % size)
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return "UNREADABLE"


def _git_state(worktree):
    """None outside git; else {head, tree_sha, files, blobs} (max 3 git calls).

    `tree_sha` is a pure function of worktree CONTENT (tracked index blobs
    overridden by disk blobs for dirty/untracked paths, `.riel/` and `.git/`
    excluded) so a commit never changes it.
    """
    try:
        head_proc = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree", "--show-toplevel", "HEAD"],
            cwd=worktree, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = head_proc.stdout.splitlines()
    if len(lines) < 2 or lines[0].strip() != "true" or not lines[1].strip():
        return None
    toplevel = os.path.realpath(lines[1].strip())
    head = lines[2].strip() if head_proc.returncode == 0 and len(lines) >= 3 else "UNBORN"
    try:
        ls_proc = subprocess.run(
            ["git", "ls-files", "-s", "-z"], cwd=worktree,
            capture_output=True, text=True, timeout=5)
        stat_proc = subprocess.run(
            ["git", "status", "--porcelain=v1", "-uall", "-z", "--", "."],
            cwd=worktree, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if ls_proc.returncode != 0 or stat_proc.returncode != 0:
        return None
    real_wt = os.path.realpath(worktree)

    def _is_state_path(rel_path):
        norm = rel_path.replace("\\", "/")
        return (norm == RIEL_DIR or norm.startswith(RIEL_DIR + "/")
                or norm == ".git" or norm.startswith(".git/"))

    blobs = {}
    for rec in ls_proc.stdout.split("\0"):
        if not rec:
            continue
        meta, sep, path = rec.partition("\t")
        if not sep:
            continue
        parts = meta.split()
        if len(parts) < 3 or parts[2] != "0":
            continue
        wt_rel = path.replace(os.sep, "/")
        if _is_state_path(wt_rel):
            continue
        blobs[wt_rel] = parts[1]

    changed = []
    tokens = stat_proc.stdout.split("\0")
    i = 0
    while i < len(tokens):
        rec = tokens[i]
        i += 1
        if len(rec) < 4:
            continue
        status = rec[:2]
        raw_path = rec[3:]
        if "R" in status or "C" in status:
            if i < len(tokens):
                i += 1
        rel_top = _unquote_git_path(raw_path)
        abs_p = os.path.join(toplevel, rel_top)
        wt_rel = os.path.relpath(abs_p, real_wt).replace(os.sep, "/")
        if wt_rel == ".." or wt_rel.startswith("../"):
            continue
        if _is_state_path(wt_rel):
            continue
        changed.append(wt_rel)
        fp = os.path.join(real_wt, wt_rel)
        if os.path.islink(fp) or os.path.isfile(fp):
            blobs[wt_rel] = _blob_sha_file(fp)
        else:
            blobs.pop(wt_rel, None)

    h = hashlib.sha256()
    for path in sorted(blobs):
        h.update("{}\t{}\n".format(path, blobs[path]).encode("utf-8"))
    return {
        "head": head,
        "tree_sha": h.hexdigest()[:12],
        "files": sorted(set(changed)),
        "blobs": blobs,
    }


# ------------------------------------------------------------- scope ------

def _glob_to_regex(pattern):
    pat = str(pattern).replace("\\", "/").lstrip("./")
    if pat.endswith("/"):
        pat += "**"
    i, n = 0, len(pat)
    out = ["^"]
    while i < n:
        if pat[i:i + 3] == "**/":
            out.append("(?:.+/)?")
            i += 3
        elif pat[i:i + 2] == "**":
            out.append(".*")
            i += 2
        elif pat[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pat[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pat[i]))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def _glob_match(path, pattern):
    norm = path.replace("\\", "/").lstrip("./")
    return bool(_glob_to_regex(pattern).match(norm))


def _scope_delta(baseline, current):
    baseline = baseline or {}
    current = current or {}
    return {p for p in set(baseline) | set(current) if baseline.get(p) != current.get(p)}


def _scope_violations_for(baseline, git_info, scope):
    if git_info is None:
        return []
    scope = scope or {}
    allow = [p for p in (scope.get("allow") or []) if isinstance(p, str) and p]
    deny = [p for p in (scope.get("deny") or []) if isinstance(p, str) and p]
    if baseline is not None:
        paths = sorted(_scope_delta(baseline, git_info.get("blobs", {})))
    else:
        paths = list(git_info.get("files") or [])
    violations = []
    for f in paths:
        if f == RIEL_DIR or f.startswith(RIEL_DIR + "/"):
            continue
        if any(_glob_match(f, pat) for pat in deny):
            violations.append(f)
            continue
        if allow and not any(_glob_match(f, pat) for pat in allow):
            violations.append(f)
    return violations


# ------------------------------------------------------- deriving state ---

def _normalize_meta(data):
    """Ensure the run dict keeps its canonical shape (defensive)."""
    if not isinstance(data, dict):
        return data
    data.setdefault("evidence", [])
    data.setdefault("open", [])
    data.setdefault("notes", [])
    data.setdefault("phases", [])
    data.setdefault("scope", {"allow": [], "deny": []})
    data.setdefault("scope_baseline", None)
    data.setdefault("shaping", None)
    data.setdefault("shaping_sha", None)
    data.setdefault("lifecycle_reason", None)
    data.setdefault("superseded_by", None)
    return data


def _iter_gates(run):
    for phase in run.get("phases") or []:
        for gate in phase.get("gates") or []:
            yield phase, gate


def _all_gates(run):
    return [g for _p, g in _iter_gates(run)]


def _all_claims(run):
    out = []
    for phase in run.get("phases") or []:
        for claim in phase.get("claims") or []:
            out.append(claim)
    return out


def _gate_passed(gate, evidence):
    gid = gate.get("id")
    gcmd = _norm_ws(gate.get("cmd") or "")
    for ev in reversed(evidence):
        if ev.get("exit_code") != 0 or ev.get("partial"):
            continue
        if gid not in (ev.get("gates") or []):
            continue
        if gcmd:
            if _norm_ws(ev.get("command") or "") == gcmd:
                return True
        else:
            return True
    return False


def _row_valid_for_gate(ev, gate):
    """Does passing row `ev` still count for `gate` under the command rule?"""
    gcmd = _norm_ws(gate.get("cmd") or "")
    if not gcmd:
        return True
    return _norm_ws(ev.get("command") or "") == gcmd


def _claim_covered(claim_id, run, gates_by_id):
    for ev in reversed(run.get("evidence") or []):
        if ev.get("exit_code") != 0 or ev.get("partial"):
            continue
        if claim_id not in (ev.get("claims") or []):
            continue
        gates = ev.get("gates") or []
        ok = True
        for gid in gates:
            gate = gates_by_id.get(gid)
            if gate is None:
                ok = False
                break
            if not _row_valid_for_gate(ev, gate):
                ok = False
                break
        if ok:
            return True
    return False


def _stuck_gates(run):
    gates_by_id = {g["id"]: g for g in _all_gates(run)}
    out = {}
    for gid in gates_by_id:
        count = 0
        for ev in reversed(run.get("evidence") or []):
            if gid not in (ev.get("gates") or []):
                continue
            if ev.get("partial"):
                continue
            if ev.get("exit_code") == 0:
                break
            count += 1
        if count >= STUCK_THRESHOLD:
            out[gid] = count
    return out


def _phase_completion(run, gates_by_id, claims_by_id, ev):
    phases = run.get("phases") or []
    completed = {}
    changed = True
    while changed:
        changed = False
        for phase in phases:
            pid = phase["id"]
            if completed.get(pid):
                continue
            deps = phase.get("depends_on") or []
            if any(not completed.get(d) for d in deps):
                continue
            gates = phase.get("gates") or []
            claims = phase.get("claims") or []
            gates_ok = all(_gate_passed(g, ev) for g in gates)
            claims_ok = all(_claim_covered(c["id"], run, gates_by_id) for c in claims)
            if gates_ok and claims_ok:
                completed[pid] = True
                changed = True
    return completed


def _topo_phases(phases):
    ids = [p["id"] for p in phases]
    order = []
    remaining = list(ids)
    placed = set()
    while remaining:
        progressed = False
        for pid in list(remaining):
            phase = next(p for p in phases if p["id"] == pid)
            deps = phase.get("depends_on") or []
            if all(d in placed for d in deps):
                order.append(pid)
                placed.add(pid)
                remaining.remove(pid)
                progressed = True
        if not progressed:
            break
    order.extend(remaining)
    return order


def _status_of(run_dict, git_info, include_todos=False, worktree=None):
    run = _normalize_meta(run_dict)
    ev = run.get("evidence") or []
    gates = _all_gates(run)
    claims = _all_claims(run)
    gates_by_id = {g["id"]: g for g in gates}
    claims_by_id = {c["id"]: c for c in claims}

    gates_status = {g["id"]: ("passed" if _gate_passed(g, ev) else "pending") for g in gates}
    claims_status = {c["id"]: ("covered" if _claim_covered(c["id"], run, gates_by_id) else "open")
                     for c in claims}
    completed = _phase_completion(run, gates_by_id, claims_by_id, ev)
    topo = _topo_phases(run.get("phases") or [])
    ready_phases = [pid for pid in topo
                    if pid not in completed and
                    all(completed.get(d) for d in next(
                        (p.get("depends_on") or [] for p in run["phases"] if p["id"] == pid), []))]
    current_phase = ready_phases[0] if ready_phases else None

    open_status = {}
    for q in run.get("open") or []:
        closed = q.get("closed_at") is not None or q.get("answer") is not None or q.get("evidence") is not None
        open_status[q["id"]] = "closed" if closed else "open"

    scope_violations = _scope_violations_for(run.get("scope_baseline"), git_info, run.get("scope"))
    stuck = _stuck_gates(run)

    all_gates_passed = all(v == "passed" for v in gates_status.values())
    all_claims_covered = all(v == "covered" for v in claims_status.values())
    has_work = len(claims) > 0 or len(gates) > 0
    formula = (has_work and all_gates_passed and all_claims_covered
               and not scope_violations and run.get("lifecycle") == "active")
    done = bool(run.get("lifecycle") == "done" or formula)

    lifecycle = run.get("lifecycle") or "draft"
    if lifecycle == "paused":
        nxt = "paused"
    elif lifecycle == "superseded":
        nxt = "superseded by {}".format(run.get("superseded_by") or "?")
    elif lifecycle == "abandoned":
        nxt = "abandoned"
    elif lifecycle == "draft":
        nxt = "activate"
    elif done:
        nxt = "done"
    else:
        pending_gate = None
        if current_phase:
            for phase in run["phases"]:
                if phase["id"] != current_phase:
                    continue
                for g in phase.get("gates") or []:
                    if gates_status.get(g["id"]) != "passed":
                        pending_gate = g
                        break
        open_q = [q["id"] for q in run.get("open") or [] if open_status.get(q["id"]) == "open"]
        if pending_gate is not None:
            nxt = "run {} ({})".format(pending_gate["id"], pending_gate.get("label") or pending_gate["id"])
        elif open_q:
            nxt = "close open questions"
        elif all_gates_passed and all_claims_covered:
            nxt = "done" if not scope_violations else "resolve scope violations"
        else:
            nxt = "run pending gates"

    counted = 0
    for row in ev:
        if row.get("exit_code") != 0 or row.get("partial"):
            continue
        row_gates = row.get("gates") or []
        valid = True
        for gid in row_gates:
            gate = gates_by_id.get(gid)
            if gate is None or not _row_valid_for_gate(row, gate):
                valid = False
                break
        if valid:
            counted += 1

    shaping = run.get("shaping")
    shaping_changed = bool(
        worktree and shaping and run.get("shaping_sha")
        and _shaping_changed(worktree, shaping, run.get("shaping_sha")))

    pending_gates_list = []
    if current_phase:
        for phase in run["phases"]:
            if phase["id"] == current_phase:
                for g in phase.get("gates") or []:
                    if gates_status.get(g["id"]) != "passed":
                        pending_gates_list.append({"id": g["id"], "label": g.get("label"), "cmd": g.get("cmd")})
    open_claims_list = []
    for phase in run.get("phases") or []:
        for c in phase.get("claims") or []:
            if claims_status.get(c["id"]) == "open":
                open_claims_list.append({"id": c["id"], "text": c.get("text")})
    open_questions = [{"id": q["id"], "question": q.get("question")}
                      for q in run.get("open") or [] if open_status.get(q["id"]) == "open"]

    status = {
        "slug": run.get("slug"),
        "title": run.get("title"),
        "objective": run.get("objective"),
        "lifecycle": lifecycle,
        "done": done,
        "rev": run.get("rev", 0),
        "current_phase": current_phase,
        "ready_phases": ready_phases,
        "next": nxt,
        "claims": claims_status,
        "gates": gates_status,
        "open": open_status,
        "scope_violations": scope_violations,
        "stuck_gates": stuck,
        "evidence": {"total": len(ev), "counted": counted},
        "shaping": shaping,
        "shaping_changed": shaping_changed,
        "focus": {
            "phase": current_phase,
            "deliverable": run.get("deliverable"),
            "pending_gates": pending_gates_list,
            "open_claims": open_claims_list,
            "do_not": run.get("do_not") or [],
            "open_questions": open_questions,
        },
        "lifecycle_reason": run.get("lifecycle_reason"),
        "superseded_by": run.get("superseded_by"),
        "path": ".riel/runs/{}.json".format(run.get("slug")),
    }
    if include_todos:
        status["todos"] = todo_projection(run, status)
    return status


def _shaping_changed(worktree, shaping, saved_sha):
    path_rel = None
    if isinstance(shaping, dict):
        path_rel = shaping.get("path")
        if not path_rel:
            slug = shaping.get("slug")
            if slug:
                path_rel = ".riel/shapings/{}.md".format(slug)
    elif isinstance(shaping, str):
        path_rel = shaping
    if not path_rel or not worktree:
        return False
    path = os.path.join(worktree, str(path_rel).replace("/", os.sep))
    if not os.path.isfile(path):
        return True
    try:
        return _sha256_file(path) != saved_sha
    except OSError:
        return True


def todo_projection(run, status):
    slug = run.get("slug") or "run"
    prefix = "riel-{}-".format(slug)
    goal_row = prefix + "goal"
    items = [{
        "id": goal_row,
        "content": "GOAL [{}]: {}".format(slug, run.get("objective") or run.get("title") or slug),
        "status": "completed" if status.get("done") else "pending",
    }]
    completed = _completed_phases_for_run(run)
    for phase in run.get("phases") or []:
        pid = phase["id"]
        complete = pid in completed
        current = pid == status.get("current_phase") and not complete
        phase_row = prefix + "phase-" + pid
        items.append({
            "id": phase_row,
            "content": "PHASE {}: {}".format(pid, phase.get("title") or pid),
            "status": "completed" if complete else ("in_progress" if current else "pending"),
            "parent": goal_row,
        })
        gate_ids = []
        for gate in phase.get("gates") or []:
            passed = status.get("gates", {}).get(gate["id"]) == "passed"
            gate_row = prefix + "gate-" + gate["id"]
            gate_ids.append(gate_row)
            items.append({
                "id": gate_row,
                "content": "CHECK {}: {}".format(gate["id"], gate.get("label") or gate["id"]),
                "status": "completed" if passed else "pending",
                "parent": phase_row,
            })
        step_parent = gate_ids[0] if gate_ids else phase_row
        for idx, step in enumerate(phase.get("steps") or []):
            step_id = "step-{}-{}".format(pid, idx + 1)
            st_status = "completed" if complete else "pending"
            if current and not status.get("done"):
                st_status = "in_progress"
            items.append({
                "id": prefix + step_id,
                "content": str(step),
                "status": st_status,
                "parent": step_parent,
            })
    if status.get("done"):
        for row in items:
            row["status"] = "completed"
    return items


def _completed_phases_for_run(run):
    gates_by_id = {g["id"]: g for g in _all_gates(run)}
    claims_by_id = {c["id"]: c for c in _all_claims(run)}
    completed = _phase_completion(run, gates_by_id, claims_by_id, run.get("evidence") or [])
    return {pid for pid, is_done in completed.items() if is_done}


# --------------------------------------------------------- validation -----

def _load_spec_phases(spec, worktree=None, issues=None, warnings=None):
    """Normalize `spec["phases"]` into canonical phases (raises EngineError)."""
    phases_in = spec.get("phases")
    if phases_in is None:
        return []
    if not isinstance(phases_in, list):
        raise EngineError("phases must be a list")
    phases = []
    used_phase_ids = set()
    claim_seq = 0
    gate_seq = 0
    for i, ph in enumerate(phases_in):
        if not isinstance(ph, dict):
            raise EngineError("phase {} must be an object".format(i + 1))
        pid = ph.get("id") or "F{}".format(i + 1)
        if not isinstance(pid, str) or not pid.strip():
            raise EngineError("phase id must be a non-empty string")
        pid = pid.strip()
        if pid in used_phase_ids:
            raise EngineError("duplicate phase id: {}".format(pid))
        used_phase_ids.add(pid)
        deps = ph.get("depends_on")
        if deps is None:
            deps = []
        if isinstance(deps, str):
            deps = [d for d in re.split(r"[\s,]+", deps) if d]
        if not isinstance(deps, list):
            raise EngineError("phase {} depends_on must be a list".format(pid))
        deps = [str(d).strip() for d in deps if str(d).strip()]
        claims_in = ph.get("claims") or []
        if not isinstance(claims_in, list):
            raise EngineError("phase {} claims must be a list".format(pid))
        claims = []
        for ci, claim in enumerate(claims_in):
            if isinstance(claim, dict):
                cid = claim.get("id")
                text = claim.get("text")
                if text is None:
                    text = claim.get("title")
                text = str(text or "").strip()
                if cid is None:
                    claim_seq += 1
                    cid = "P{}".format(claim_seq)
                cid = str(cid).strip()
                if not cid or not text:
                    raise EngineError("claim {} of phase {} needs id and text".format(ci + 1, pid))
                claims.append({"id": cid, "text": text})
            else:
                claim_seq += 1
                text = str(claim or "").strip()
                if not text:
                    raise EngineError("claim {} of phase {} is empty".format(ci + 1, pid))
                claims.append({"id": "P{}".format(claim_seq), "text": text})
        claim_ids_phase = [c["id"] for c in claims]
        if len(set(claim_ids_phase)) != len(claim_ids_phase):
            raise EngineError("duplicate claim id in phase {}".format(pid))
        gates_in = ph.get("gates") or []
        if not isinstance(gates_in, list):
            raise EngineError("phase {} gates must be a list".format(pid))
        gates = []
        for gi, gate in enumerate(gates_in):
            if not isinstance(gate, dict):
                raise EngineError("gate {} of phase {} must be an object".format(gi + 1, pid))
            if gate.get("id") is not None:
                gid = str(gate["id"]).strip()
                if not gid:
                    raise EngineError("gate id must be a non-empty string")
            else:
                gate_seq += 1
                gid = "G{}".format(gate_seq)
            cmd = gate.get("cmd")
            if cmd is not None:
                cmd = str(cmd)
                if not cmd.strip():
                    cmd = None
            timeout = gate.get("timeout")
            if timeout is not None:
                try:
                    timeout = int(timeout)
                except (TypeError, ValueError):
                    raise EngineError("gate {} timeout must be a positive int".format(gid))
                if timeout <= 0:
                    raise EngineError("gate {} timeout must be a positive int".format(gid))
            label = gate.get("label")
            if not label:
                label = cmd if cmd else "gate {}".format(gid)
            label = str(label).strip() or "gate {}".format(gid)
            gdict = {"id": gid, "label": label, "cmd": cmd, "timeout": timeout}
            if "proves" in gate:
                proves = gate.get("proves")
                if proves is None:
                    proves = []
                if isinstance(proves, str):
                    proves = [p for p in re.split(r"[\s,]+", proves) if p]
                if not isinstance(proves, list):
                    raise EngineError("gate {} proves must be a list".format(gid))
                gdict["proves"] = [str(p).strip() for p in proves if str(p).strip()]
            else:
                gdict["proves"] = list(claim_ids_phase)
            gates.append(gdict)
        phases.append({"id": pid, "title": str(ph.get("title") or "").strip() or pid,
                       "steps": [str(s).strip() for s in (ph.get("steps") or []) if str(s).strip()],
                       "depends_on": deps, "claims": claims, "gates": gates})
    all_claim_ids = [c["id"] for p in phases for c in p["claims"]]
    if len(set(all_claim_ids)) != len(all_claim_ids):
        raise EngineError("duplicate claim id")
    all_gate_ids = [g["id"] for p in phases for g in p["gates"]]
    if len(set(all_gate_ids)) != len(all_gate_ids):
        raise EngineError("duplicate gate id")
    phase_ids = {p["id"] for p in phases}
    for p in phases:
        for d in p["depends_on"]:
            if d == p["id"]:
                raise EngineError("phase {} depends on itself".format(p["id"]))
            if d not in phase_ids:
                raise EngineError("phase {} depends_on unknown phase '{}'".format(p["id"], d))
        if len(set(p["depends_on"])) != len(p["depends_on"]):
            p["depends_on"] = list(dict.fromkeys(p["depends_on"]))
    indeg = {p["id"]: len(p["depends_on"]) for p in phases}
    adj = {p["id"]: [] for p in phases}
    for p in phases:
        for d in p["depends_on"]:
            adj[d].append(p["id"])
    queue = [pid for pid, deg in indeg.items() if deg == 0]
    seen = 0
    while queue:
        n = queue.pop(0)
        seen += 1
        for m in adj[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                queue.append(m)
    if seen != len(phases):
        raise EngineError("depends_on has a cycle")
    claim_id_set = set(all_claim_ids)
    for p in phases:
        for g in p["gates"]:
            for cid in g["proves"]:
                if cid not in claim_id_set:
                    raise EngineError("gate {} proves unknown claim '{}'".format(g["id"], cid))
            if len(set(g["proves"])) != len(g["proves"]):
                g["proves"] = list(dict.fromkeys(g["proves"]))
    if warnings is not None:
        all_gates = [g for p in phases for g in p["gates"]]
        for g in all_gates:
            if not g.get("cmd"):
                warnings.append("gate {} has no frozen cmd — pass command in note".format(g["id"]))
        proved = {c for g in all_gates for c in g["proves"]}
        for cid in all_claim_ids:
            if cid not in proved:
                warnings.append("claim {} is not proved by any gate".format(cid))
        for p in phases:
            if not p["gates"] and not p["claims"]:
                warnings.append("phase {} has no gates and no claims".format(p["id"]))
    return phases


def _coerce_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [x.strip() for x in re.split(r"[\n,]+", value) if x.strip()]
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    return [str(value).strip()]


def _normalize_scope(spec):
    scope = spec.get("scope")
    out = {"allow": [], "deny": []}
    if isinstance(scope, dict):
        out["allow"] = _coerce_list(scope.get("allow"))
        out["deny"] = _coerce_list(scope.get("deny"))
    elif scope is not None:
        raise EngineError("scope must be an object with allow/deny")
    if "allow" in spec:
        out["allow"] = _coerce_list(spec.get("allow"))
    if "deny" in spec:
        out["deny"] = _coerce_list(spec.get("deny"))
    return out


def _derive_slug(objective):
    base = re.sub(r"[^a-z0-9]+", "-", (objective or "").lower()).strip("-")
    base = base[:48].strip("-")
    return base or "run"


def _validate_slug(slug):
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise EngineError("invalid slug '{}' — must match [a-z0-9][a-z0-9-]{{0,63}}".format(slug))
    return slug


def _resolve_shaping_for_run(worktree, shaping):
    """Return (shaping_ref_dict, sha256_of_md_file) or raise.

    Accepts:
    - slug of `.riel/shapings/<slug>.md` (priority over worktree paths),
    - relative `.md` context file inside the worktree,
    - dict with a `slug` key holding either form.
    (None, None) if shaping is falsy.
    """
    if not shaping:
        return None, None
    if isinstance(shaping, dict):
        value = shaping.get("slug")
    else:
        value = shaping
    if not isinstance(value, str) or not value.strip():
        raise EngineError("shaping must be a slug, a relative .md path, or {slug: ...}")
    value = value.strip()
    shapings_dir = _shapings_dir(worktree)
    slug_path = os.path.join(shapings_dir, value + ".md")
    if os.path.isfile(slug_path):
        try:
            with open(slug_path, "r", encoding="utf-8") as fh:
                text = fh.read()
        except OSError as exc:
            raise EngineError("cannot read shaping '{}': {}".format(value, exc))
        parsed = parse_shaping_markdown(text, value)
        return ({"slug": value, "path": ".riel/shapings/{}.md".format(value),
                 "id": parsed.get("id")}, _sha256_file(slug_path))
    norm = value.replace("\\", "/")
    if norm.endswith(".md"):
        if norm.startswith("/") or os.path.isabs(norm):
            raise EngineError("shaping path must stay inside the worktree: {}".format(value))
        base = os.path.realpath(worktree)
        target = os.path.realpath(os.path.join(worktree, norm.replace("/", os.sep)))
        rel = os.path.relpath(target, base)
        if rel == os.pardir or rel.startswith(os.pardir + os.sep):
            raise EngineError("shaping path must stay inside the worktree: {}".format(value))
        if not os.path.isfile(target):
            raise EngineError("shaping '{}' not found at .riel/shapings/{}.md or as worktree file {}".format(
                value, value, value))
        if norm.startswith(".riel/shapings/") and norm.count("/") == 2:
            stem = os.path.basename(norm)[:-3]
            try:
                with open(target, "r", encoding="utf-8") as fh:
                    text = fh.read()
            except OSError as exc:
                raise EngineError("cannot read shaping '{}': {}".format(value, exc))
            parsed = parse_shaping_markdown(text, stem)
            return ({"slug": stem, "path": norm, "id": parsed.get("id")},
                    _sha256_file(target))
        return ({"slug": norm, "path": norm, "id": None}, _sha256_file(target))
    raise EngineError(
        "shaping '{}' not found at .riel/shapings/{}.md nor as a worktree .md file".format(
            value, value))


def _build_run_from_spec(worktree, slug, spec, activate, warnings=None):
    if not isinstance(spec, dict):
        raise EngineError("spec must be an object")
    objective = str(spec.get("objective") or "").strip()
    if not objective:
        raise EngineError("spec.objective is required and must be non-empty")
    if warnings is None:
        warnings = []
    src_issues = _placeholder_issues("spec", spec)
    if src_issues:
        raise EngineError("; ".join(src_issues))
    phases = _load_spec_phases(spec, worktree, warnings=warnings)
    if not phases:
        raise EngineError("spec.phases must be a non-empty list")
    total_gates = sum(len(p["gates"]) for p in phases)
    if total_gates < 1:
        raise EngineError("run needs at least one gate")
    shaping, shaping_sha = _resolve_shaping_for_run(worktree, spec.get("shaping"))
    scope = _normalize_scope(spec)
    now = _now()
    title = str(spec.get("title") or objective).strip()
    return {
        "format": RUN_FORMAT,
        "slug": slug,
        "title": title,
        "objective": objective,
        "context": str(spec.get("context") or ""),
        "deliverable": str(spec.get("deliverable") or ""),
        "constraints": _coerce_list(spec.get("constraints")),
        "do_not": _coerce_list(spec.get("do_not")),
        "scope": scope,
        "shaping": shaping,
        "shaping_sha": shaping_sha,
        "lifecycle": "active" if activate else "draft",
        "rev": 1,
        "phases": phases,
        "evidence": [],
        "open": [],
        "notes": [],
        "scope_baseline": None,
        "lifecycle_reason": None,
        "superseded_by": None,
        "created_at": now,
        "updated_at": now,
    }


def _validate_spec_for_run(worktree, spec):
    issues, warnings = [], []
    if not isinstance(spec, dict):
        return ["spec must be an object"], []
    objective = str(spec.get("objective") or "").strip()
    if not objective:
        issues.append("spec.objective is required and must be non-empty")
    issues.extend(_placeholder_issues("spec", spec))
    try:
        phases = _load_spec_phases(spec, worktree, warnings=warnings)
    except EngineError as exc:
        issues.append(str(exc))
        phases = None
    if phases is not None:
        total_gates = sum(len(p["gates"]) for p in phases)
        if not phases:
            issues.append("spec.phases must be a non-empty list")
        elif total_gates < 1:
            issues.append("run needs at least one gate")
    if spec.get("shaping"):
        try:
            ref, _sha = _resolve_shaping_for_run(worktree, spec.get("shaping"))
        except EngineError as exc:
            issues.append(str(exc))
        else:
            if ref and str(ref.get("path") or "").startswith(".riel/shapings/"):
                spath = os.path.join(worktree, str(ref["path"]).replace("/", os.sep))
                try:
                    with open(spath, "r", encoding="utf-8") as fh:
                        sdata = parse_shaping_markdown(fh.read(), ref.get("slug"))
                except OSError as exc:
                    issues.append("cannot read shaping '{}': {}".format(ref.get("slug"), exc))
                else:
                    s_issues, s_warn = _validate_shape_dict(worktree, sdata)
                    issues.extend(s_issues)
                    warnings.extend(s_warn)
    return issues, warnings


def _validate_run_dict(worktree, run):
    issues, warnings = [], []
    if not isinstance(run, dict) or run.get("format") != RUN_FORMAT:
        return ["run file is not {}".format(RUN_FORMAT)], []
    if not str(run.get("objective") or "").strip():
        issues.append("objective is required and must be non-empty")
    issues.extend(_placeholder_issues("run", {k: run.get(k) for k in
                   ("title", "objective", "context", "deliverable", "constraints", "do_not")}))
    phases = run.get("phases") or []
    if not phases:
        issues.append("run must define at least one phase")
    else:
        claims = [c["id"] for p in phases for c in (p.get("claims") or [])]
        gates = [g["id"] for p in phases for g in (p.get("gates") or [])]
        if len(set(claims)) != len(claims):
            issues.append("duplicate claim id")
        if len(set(gates)) != len(gates):
            issues.append("duplicate gate id")
        if not gates:
            issues.append("run needs at least one gate")
        claim_set = set(claims)
        for p in phases:
            for g in p.get("gates") or []:
                for cid in g.get("proves") or []:
                    if cid not in claim_set:
                        issues.append("gate {} proves unknown claim '{}'".format(g["id"], cid))
            for d in p.get("depends_on") or []:
                if d == p.get("id"):
                    issues.append("phase {} depends on itself".format(p.get("id")))
                elif d not in {pp["id"] for pp in phases}:
                    issues.append("phase {} depends_on unknown phase '{}'".format(p.get("id"), d))
        try:
            _topo_sort_check(phases)
        except EngineError as exc:
            issues.append(str(exc))
    shaping = run.get("shaping")
    if shaping:
        if isinstance(shaping, dict) and shaping.get("path"):
            spath_rel = str(shaping.get("path"))
            sslug = shaping.get("slug")
        else:
            sslug = shaping.get("slug") if isinstance(shaping, dict) else shaping
            spath_rel = ".riel/shapings/{}.md".format(sslug)
        in_shapings = spath_rel.startswith(".riel/shapings/")
        spath = os.path.join(worktree, spath_rel.replace("/", os.sep))
        if not os.path.isfile(spath):
            issues.append("bound shaping '{}' not found at {}".format(sslug, spath_rel))
        elif in_shapings:
            try:
                with open(spath, "r", encoding="utf-8") as fh:
                    sdata = parse_shaping_markdown(fh.read(), sslug)
            except OSError as exc:
                issues.append("cannot read shaping '{}': {}".format(sslug, exc))
            else:
                s_issues, s_warn = _validate_shape_dict(worktree, sdata)
                issues.extend(s_issues)
                warnings.extend(s_warn)
    for p in phases:
        for g in p.get("gates") or []:
            if not g.get("cmd"):
                warnings.append("gate {} has no frozen cmd — pass command in note".format(g["id"]))
        if not p.get("gates") and not p.get("claims"):
            warnings.append("phase {} has no gates and no claims".format(p.get("id")))
    return issues, warnings


def _topo_sort_check(phases):
    indeg = {p["id"]: len(p.get("depends_on") or []) for p in phases}
    adj = {p["id"]: [] for p in phases}
    for p in phases:
        for d in p.get("depends_on") or []:
            if d in adj:
                adj[d].append(p["id"])
    queue = [pid for pid, deg in indeg.items() if deg == 0]
    seen = 0
    while queue:
        n = queue.pop(0)
        seen += 1
        for m in adj[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                queue.append(m)
    if seen != len(phases):
        raise EngineError("depends_on has a cycle")


def _validate_shape_dict(worktree, shape):
    issues, warnings = [], []
    if not isinstance(shape, dict):
        return ["shape must be an object"], []
    question = str(shape.get("question") or "").strip()
    answer = str(shape.get("answer") or "").strip()
    if not question:
        issues.append("shape.question is required and must be non-empty")
    if not answer:
        issues.append("shape.answer is required and must be non-empty")
    issues.extend(_placeholder_issues("shape", shape))
    findings = shape.get("findings") or []
    decided_by = str(shape.get("decided_by") or "").strip()
    if len(findings) < 1 and not decided_by:
        issues.append("shape needs at least one finding or a non-empty decided_by")
    ids = []
    cache = {}
    for f in findings:
        if not isinstance(f, dict):
            issues.append("finding must be an object")
            continue
        fid = f.get("id") or "F?"
        ids.append(fid)
        if not str(f.get("title") or "").strip() and not str(f.get("body") or "").strip():
            issues.append("finding {} needs a non-empty title or body".format(fid))
        src = f.get("source") or ""
        if src and _looks_like_file_ref(src, worktree):
            si, sw = _check_source(fid, src, worktree, cache)
            issues.extend(si)
            warnings.extend(sw)
    if len(set(ids)) != len(ids):
        issues.append("duplicate finding id")
    return issues, warnings


def _validate_project_dict(worktree, project):
    issues, warnings = [], []
    if not isinstance(project, dict):
        return ["project must be an object"], []
    nodes = project.get("nodes") or []
    if not nodes:
        return ["project needs at least one node"], []
    ids = [n.get("id") for n in nodes]
    if any(not i for i in ids):
        issues.append("every node needs an id")
    if len(set(ids)) != len(ids):
        issues.append("duplicate node id")
    idset = set(ids)
    for n in nodes:
        if not str(n.get("title") or "").strip():
            issues.append("node {} needs a title".format(n.get("id")))
        for d in n.get("depends_on") or []:
            if d == n.get("id"):
                issues.append("node {} depends on itself".format(n.get("id")))
            elif d not in idset:
                issues.append("node {} depends_on unknown node '{}'".format(n.get("id"), d))
        shp = n.get("shaping")
        if shp:
            spath = os.path.join(_shapings_dir(worktree), str(shp) + ".md")
            if not os.path.isfile(spath):
                issues.append("node {} shaping '{}' not found at .riel/shapings/{}.md".format(
                    n.get("id"), shp, shp))
    try:
        _topo_sort_check([{"id": n["id"], "depends_on": n.get("depends_on") or []} for n in nodes])
    except EngineError as exc:
        issues.append(str(exc))
    return issues, warnings


# --------------------------------------------------- persistence + view ---

def _render_run_md(run):
    slug = run.get("slug")
    lines = ["<!-- Rendered in memory by Riel — view only; edit via riel_run update -->", ""]
    lines.append("# Run: {} ({})".format(run.get("title") or slug, slug))
    lines.append("")
    lines.append("- lifecycle: `{}`".format(run.get("lifecycle")))
    if run.get("lifecycle_reason"):
        lines.append("- lifecycle_reason: {}".format(run.get("lifecycle_reason")))
    if run.get("superseded_by"):
        lines.append("- superseded_by: `{}`".format(run.get("superseded_by")))
    lines.append("- rev: {}".format(run.get("rev")))
    shaping = run.get("shaping")
    if shaping:
        lines.append("- shaping: `{}` ({})".format(
            shaping.get("slug") if isinstance(shaping, dict) else shaping,
            shaping.get("id") if isinstance(shaping, dict) else ""))
    lines.append("")
    lines.append("## Objective")
    lines.append("")
    lines.append(run.get("objective") or "")
    lines.append("")
    if run.get("context"):
        lines.append("## Context")
        lines.append("")
        lines.append(run.get("context") or "")
        lines.append("")
    if run.get("deliverable"):
        lines.append("## Deliverable")
        lines.append("")
        lines.append(run.get("deliverable") or "")
        lines.append("")
    if run.get("constraints"):
        lines.append("## Constraints")
        lines.append("")
        for c in run.get("constraints") or []:
            lines.append("- {}".format(c))
        lines.append("")
    if run.get("do_not"):
        lines.append("## DO NOT")
        lines.append("")
        for c in run.get("do_not") or []:
            lines.append("- {}".format(c))
        lines.append("")
    scope = run.get("scope") or {}
    lines.append("## Scope")
    lines.append("")
    lines.append("- allow: {}".format(", ".join("`{}`".format(a) for a in (scope.get("allow") or [])) or "(all)"))
    lines.append("- deny: {}".format(", ".join("`{}`".format(a) for a in (scope.get("deny") or [])) or "(none)"))
    lines.append("")
    evidence = run.get("evidence") or []
    gates_by_id = {g["id"]: g for g in _all_gates(run)}
    row_valid = {}
    for row in evidence:
        valid = row.get("exit_code") == 0 and not row.get("partial")
        if valid:
            for gid in row.get("gates") or []:
                gate = gates_by_id.get(gid)
                if gate is None or not _row_valid_for_gate(row, gate):
                    valid = False
                    break
        row_valid[row.get("id")] = valid

    lines.append("## Phases")
    lines.append("")
    for phase in run.get("phases") or []:
        lines.append("### {} — {}".format(phase.get("id"), phase.get("title") or phase.get("id")))
        lines.append("")
        if phase.get("depends_on"):
            lines.append("depends_on: {}".format(", ".join(phase.get("depends_on") or [])))
            lines.append("")
        if phase.get("steps"):
            for s in phase.get("steps") or []:
                lines.append("- [ ] {}".format(s))
            lines.append("")
        if phase.get("claims"):
            lines.append("Claims:")
            lines.append("")
            for c in phase.get("claims") or []:
                covered = _claim_covered(c["id"], run, gates_by_id)
                lines.append("- {} {}: {}".format("(covered)" if covered else "(open)", c["id"], c.get("text")))
            lines.append("")
        if phase.get("gates"):
            lines.append("Gates:")
            lines.append("")
            for g in phase.get("gates") or []:
                status = "passed" if _gate_passed(g, evidence) else "pending"
                proves = ", ".join(g.get("proves") or []) or "(none)"
                lines.append("- [{}] {} — {} — proves: {} — cmd: `{}`".format(
                    "x" if status == "passed" else " ", g["id"], g.get("label"),
                    proves, g.get("cmd") if g.get("cmd") is not None else "(unfrozen)"))
            lines.append("")
    lines.append("## Evidence")
    lines.append("")
    if not evidence:
        lines.append("(no evidence yet)")
    for row in evidence:
        flag = "passing" if row.get("exit_code") == 0 else "failing"
        if row.get("partial"):
            flag += ", partial"
        valid = row_valid.get(row.get("id"))
        if valid:
            state = "valid"
        elif row.get("partial"):
            state = "partial (not counted)"
        elif row.get("exit_code") != 0:
            state = "failed (not counted)"
        else:
            state = "superseded-by-command-change"
        lines.append("- {} rev={} {} [{}] gates: {} — claims: {} — command: `{}`".format(
            row.get("id"), row.get("rev"), flag, state,
            ", ".join(row.get("gates") or []), ", ".join(row.get("claims") or []) or "(none)",
            row.get("command") or ""))
        if row.get("log"):
            lines.append("  - log: {}".format(row.get("log")))
        if row.get("out"):
            tail = str(row.get("out")).strip().splitlines()
            if tail:
                lines.append("  - out: {}".format(tail[-1][:200]))
    lines.append("")
    lines.append("## Open")
    lines.append("")
    if not run.get("open"):
        lines.append("(none)")
    for q in run.get("open") or []:
        closed = q.get("closed_at") is not None or q.get("answer") is not None or q.get("evidence") is not None
        lines.append("- {} {}: {} — settled_by: {} — answer: {} — evidence: {} — closed_at: {}".format(
            q.get("id"), "(closed)" if closed else "(open)", q.get("question"),
            q.get("settled_by") or "", q.get("answer") if q.get("answer") is not None else "(none)",
            q.get("evidence") if q.get("evidence") is not None else "(none)",
            q.get("closed_at") if q.get("closed_at") is not None else "(none)"))
    lines.append("")
    lines.append("## Notes")
    lines.append("")
    if not run.get("notes"):
        lines.append("(none)")
    for n in run.get("notes") or []:
        lines.append("- [{}] {}".format(n.get("kind") or "note", n.get("text") or ""))
    lines.append("")
    return "\n".join(lines)


_SHAPE_SECTION_ALIASES = {
    "question": "question",
    "answer": "answer",
    "findings": "findings",
    "not wanted": "not_wanted",
    "not_wanted": "not_wanted",
    "decisions": "decisions",
    "open": "open",
}


def render_shaping_markdown(shape):
    """Canonical editable Markdown for a shaping dict (exact round-trip)."""
    slug = str(shape.get("slug") or "")
    shape_id = str(shape.get("id") or "")
    lines = ["<!-- riel-shape id:{} -->".format(shape_id), ""]
    lines.append("# Shaping: {}".format(slug))
    lines.append("")
    lines.append("## Question")
    lines.append("")
    lines.append(str(shape.get("question") or "").strip())
    lines.append("")
    lines.append("## Answer")
    lines.append("")
    lines.append(str(shape.get("answer") or "").strip())
    lines.append("")
    decided_by = str(shape.get("decided_by") or "").strip()
    if decided_by:
        lines.append("- decided_by: {}".format(decided_by))
        lines.append("")
    lines.append("## Findings")
    lines.append("")
    for f in shape.get("findings") or []:
        fid = str(f.get("id") or "").strip() or "F1"
        title = str(f.get("title") or "").strip()
        lines.append("### {} — {}".format(fid, title) if title else "### {}".format(fid))
        lines.append("")
        body = str(f.get("body") or "").strip()
        if body:
            lines.append(body)
            lines.append("")
        source = str(f.get("source") or "").strip()
        if source:
            lines.append("- source: {}".format(source))
            lines.append("")
    for heading, key in (("## Not wanted", "not_wanted"),
                         ("## Decisions", "decisions"),
                         ("## Open", "open")):
        items = [str(x).strip() for x in (shape.get(key) or []) if str(x).strip()]
        if not items:
            continue
        lines.append(heading)
        lines.append("")
        for item in items:
            lines.append("- {}".format(item))
        lines.append("")
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"


def parse_shaping_markdown(text, slug):
    """Tolerant parser for `.riel/shapings/<slug>.md` (hand-edited allowed)."""
    text = text or ""
    m = re.search(r"<!--\s*riel-shape\s+id:([^\s>]+)\s*-->", text)
    if m and m.group(1).strip():
        shape_id = m.group(1).strip()
    else:
        shape_id = "shp_" + hashlib.sha256(str(slug).encode("utf-8")).hexdigest()[:8]
    cleaned = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    sections = {}
    current = None
    for raw in cleaned.splitlines():
        line = raw.rstrip("\r")
        hm = re.match(r"^\s*##\s+(.+?)\s*$", line)
        if hm:
            key = _SHAPE_SECTION_ALIASES.get(hm.group(1).strip().lower())
            current = key if key else "_ignore"
            if key:
                sections.setdefault(key, [])
            continue
        if current and current != "_ignore":
            sections[current].append(line)

    def _clean_block(key):
        block = list(sections.get(key) or [])
        while block and not block[0].strip():
            block.pop(0)
        while block and not block[-1].strip():
            block.pop()
        return block

    question = "\n".join(_clean_block("question")).strip()
    answer_lines = []
    decided_by = ""
    for line in _clean_block("answer"):
        dm = re.match(r"^\s*-?\s*decided_by\s*:\s*(.*)$", line, flags=re.I)
        if dm:
            if not decided_by:
                decided_by = dm.group(1).strip()
            continue
        answer_lines.append(line)
    while answer_lines and not answer_lines[0].strip():
        answer_lines.pop(0)
    while answer_lines and not answer_lines[-1].strip():
        answer_lines.pop()
    answer = "\n".join(answer_lines).strip()

    findings = []

    def _finalize(cur):
        if cur is None:
            return
        body_lines = cur["body_lines"]
        while body_lines and not body_lines[0].strip():
            body_lines.pop(0)
        while body_lines and not body_lines[-1].strip():
            body_lines.pop()
        findings.append({
            "id": cur["id"],
            "title": cur["title"],
            "body": "\n".join(body_lines).strip(),
            "source": cur["source"],
        })

    cur = None
    for line in sections.get("findings") or []:
        hm = re.match(r"^\s*###\s+(.*?)\s*$", line)
        if hm:
            _finalize(cur)
            rest = hm.group(1).strip()
            mf = re.match(r"^F(\d+)(?:\s*[—–\-:]\s*|\s+|$)(.*)$", rest)
            if mf:
                fid = "F" + mf.group(1)
                title = mf.group(2).strip()
            else:
                fid = "F{}".format(len(findings) + 1)
                title = rest
            cur = {"id": fid, "title": title, "body_lines": [], "source": ""}
            continue
        if cur is None:
            continue
        sm = re.match(r"^\s*(?:-\s*)?source\s*:\s*(.*?)\s*$", line, flags=re.I)
        if sm:
            val = sm.group(1).strip()
            if len(val) >= 2 and val.startswith("`") and val.endswith("`"):
                val = val[1:-1].strip()
            if val and not cur["source"]:
                cur["source"] = val
            continue
        if re.match(r"^\s*[-*]\s+", line):
            continue
        cur["body_lines"].append(line)
    _finalize(cur)

    def _bullets(key):
        out = []
        for line in sections.get(key) or []:
            bm = re.match(r"^\s*[-*]\s+(.*?)\s*$", line)
            if bm and bm.group(1).strip():
                out.append(bm.group(1).strip())
        return out

    return {
        "id": shape_id,
        "slug": slug,
        "question": question,
        "answer": answer,
        "decided_by": decided_by,
        "findings": findings,
        "not_wanted": _bullets("not_wanted"),
        "decisions": _bullets("decisions"),
        "open": _bullets("open"),
    }


def _save_run(worktree, run):
    """Persist run JSON atomically (runs are JSON-only; no .md is written)."""
    run = _normalize_meta(run)
    runs_dir = _runs_dir(worktree)
    json_path = os.path.join(runs_dir, run["slug"] + ".json")
    _atomic_write(json_path, json.dumps(run, ensure_ascii=False, indent=2) + "\n")


def _save_shape(worktree, shape):
    """Persist the editable shaping Markdown (shapings are .md-only)."""
    shapings_dir = _shapings_dir(worktree)
    md_path = os.path.join(shapings_dir, shape["slug"] + ".md")
    _atomic_write(md_path, render_shaping_markdown(shape))


def _save_project(worktree, project, nodes_status=None):
    """Persist project JSON atomically (project.md is never written)."""
    root = _riel_root(worktree)
    json_path = os.path.join(root, "project.json")
    _atomic_write(json_path, json.dumps(project, ensure_ascii=False, indent=2) + "\n")


def _list_run_slugs(worktree):
    runs_dir = _runs_dir(worktree)
    if not os.path.isdir(runs_dir):
        return []
    return sorted(f[:-5] for f in os.listdir(runs_dir)
                  if f.endswith(".json") and not f.startswith(".") and
                  os.path.isfile(os.path.join(runs_dir, f)))


def _load_run(worktree, selector=None):
    slug = selector
    if not slug:
        slugs = _list_run_slugs(worktree)
        if not slugs:
            raise EngineError("no contracts in .riel/runs/")
        if len(slugs) > 1:
            raise EngineError("several contracts exist (slugs: {}); pass slug".format(", ".join(slugs)))
        slug = slugs[0]
    _validate_slug(slug)
    path = os.path.join(_runs_dir(worktree), slug + ".json")
    data = _read_json(path)
    if data is None:
        raise EngineError("run '{}' not found at .riel/runs/{}.json".format(slug, slug))
    if not isinstance(data, dict) or data.get("format") != RUN_FORMAT:
        raise EngineError("run '{}' is not a {} file".format(slug, RUN_FORMAT))
    data.setdefault("slug", slug)
    return _normalize_meta(data)


def _parse_project_results_sync(worktree, runs_index=None, force_write=False):
    """Sync `project.json` results with linked runs. Returns updated project or None."""
    root = _riel_root(worktree)
    ppath = os.path.join(root, "project.json")
    project = _read_json(ppath)
    if not isinstance(project, dict) or project.get("format") != PROJECT_FORMAT:
        return None
    if runs_index is None:
        runs_index = {}
        for slug in _list_run_slugs(worktree):
            try:
                r = _read_json(os.path.join(_runs_dir(worktree), slug + ".json"))
            except EngineError:
                continue
            if isinstance(r, dict) and r.get("format") == RUN_FORMAT:
                runs_index[slug] = r
    results = project.setdefault("results", {})
    changed = False
    now = _now()
    for node in project.get("nodes") or []:
        nid = node.get("id")
        linked = []
        if node.get("shaping"):
            for slug, r in runs_index.items():
                shp = r.get("shaping")
                sslug = shp.get("slug") if isinstance(shp, dict) else shp
                if sslug == node.get("shaping"):
                    linked.append(slug)
        if node.get("run"):
            if node["run"] in runs_index and node["run"] not in linked:
                linked.append(node["run"])
            elif node["run"] not in runs_index and nid in results and results[nid].get("run") == node["run"]:
                pass
        done_run = None
        active_run = None
        for slug in linked:
            r = runs_index[slug]
            if r.get("lifecycle") == "done" or _status_of(r, None).get("done"):
                done_run = done_run or slug
            elif r.get("lifecycle") in ("active", "paused", "draft"):
                active_run = active_run or slug
        if done_run:
            cur = results.get(nid)
            if not (isinstance(cur, dict) and cur.get("outcome") == "done" and cur.get("run") == done_run):
                results[nid] = {"run": done_run, "outcome": "done", "by": None, "at": now}
                changed = True
        elif active_run:
            cur = results.get(nid)
            if isinstance(cur, dict) and cur.get("outcome") == "done" and cur.get("run") == active_run:
                results.pop(nid, None)
                changed = True
    if changed or force_write:
        project["updated_at"] = now
        _save_project(worktree, project)
    return project


def _next_archive_ts(worktree):
    root = _archive_dir(worktree)
    os.makedirs(root, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    base = os.path.join(root, stamp)
    candidate = base
    n = 2
    while os.path.exists(candidate):
        candidate = "{}-{}".format(base, n)
        n += 1
    return candidate


# --------------------------------------------------- shape source checks --

def _findings_normalize(value):
    out = []
    seq = 0
    for item in value or []:
        if isinstance(item, dict):
            seq += 1
            fid = item.get("id") or "F{}".format(seq)
            out.append({"id": str(fid), "title": str(item.get("title") or "").strip(),
                        "body": str(item.get("body") or "").strip(),
                        "source": str(item.get("source") or "").strip()})
        else:
            seq += 1
            out.append({"id": "F{}".format(seq), "title": str(item or "").strip(),
                        "body": "", "source": ""})
    seen = {}
    for f in out:
        fid = f["id"]
        if fid in seen:
            n = 2
            while "{}-{}".format(fid, n) in seen:
                n += 1
            fid = "{}-{}".format(fid, n)
            f["id"] = fid
        seen[fid] = True
    return out


def _str_list(value):
    out = []
    for item in value or []:
        if isinstance(item, dict):
            parts = [str(v).strip() for v in item.values() if str(v).strip()]
            out.append(" — ".join(parts) if parts else _canonical_json(item))
        else:
            text = str(item or "").strip()
            if text:
                out.append(text)
    return out


def _looks_like_file_ref(source, worktree):
    s = str(source or "").strip()
    if not s:
        return False
    if s.startswith("repo@") or s.startswith("repository@"):
        return True
    if _NON_FILE_RE.match(s) or "://" in s:
        return False
    if _LINE_REF_RE.match(s):
        return True
    candidate = s.split()[0] if (" " in s and "/" in s.split()[0]) else s
    if " " not in candidate:
        if "/" in candidate:
            return True
        if os.path.isfile(os.path.join(worktree, candidate)):
            return True
        if _EXT_RE.search(candidate):
            return True
    return False


def _parse_source(source):
    s = str(source or "").strip().strip("`").strip()
    if not s:
        return None
    m = re.match(r"^(?:repo|repository)@([^:\s]+):(\S+)$", s)
    if m:
        return _parse_ref_tail(m.group(1), m.group(2))
    m = _LINE_REF_RE.match(s)
    if m:
        return _parse_ref_tail(None, s)
    first = s.split()[0]
    if os.sep not in first and "/" not in first and not _EXT_RE.search(first):
        return None
    pieces = first.split("#", 1)
    sym = pieces[1] if len(pieces) > 1 else ""
    m = re.match(r"^(.+?)(?::(\d+)(?:-(\d+))?)?$", pieces[0])
    if not m:
        return None
    return (None, m.group(1), int(m.group(2)) if m.group(2) else None,
            int(m.group(3)) if m.group(3) else None, sym)


def _parse_ref_tail(rev, rest):
    pieces = rest.split("#", 1)
    sym = pieces[1] if len(pieces) > 1 else ""
    m = re.match(r"^(.+?):(\d+)(?:-(\d+))?$", pieces[0])
    if m:
        return (rev, m.group(1), int(m.group(2)), int(m.group(3)) if m.group(3) else None, sym)
    return (rev, pieces[0], None, None, sym)


def _symbol_pattern(symbol):
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(symbol) + r"(?![A-Za-z0-9_])")


def _check_source(fid, source, worktree, cache):
    issues, warnings = [], []
    parsed = _parse_source(source)
    if parsed is None:
        return issues, warnings
    rev, rel_path, start_line, end_line, symbol = parsed
    if not rel_path:
        return issues, warnings
    real_base = os.path.realpath(worktree)
    if os.path.isabs(rel_path):
        issues.append("{} source path escapes worktree: {}".format(fid, rel_path))
        return issues, warnings
    target = os.path.realpath(os.path.join(real_base, rel_path))
    rel = os.path.relpath(target, real_base)
    if rel == os.pardir or rel.startswith(os.pardir + os.sep):
        issues.append("{} source path escapes worktree: {}".format(fid, rel_path))
        return issues, warnings
    use_rev = bool(rev) and str(rev).upper() != "HEAD"
    key = (rel_path, rev if use_rev else "HEAD")
    if key in cache:
        file_text, why = cache[key]
    else:
        why = None
        if use_rev:
            try:
                proc = subprocess.run(["git", "show", "{}:{}".format(rev, rel_path)],
                                      cwd=worktree, capture_output=True, text=True, timeout=5)
            except (OSError, subprocess.TimeoutExpired) as exc:
                file_text, why = None, "unreadable at {} ({})".format(rev, exc)
            else:
                if proc.returncode == 0:
                    file_text = proc.stdout
                else:
                    file_text, why = None, "not found at revision {}".format(rev)
        else:
            try:
                with open(target, "r", encoding="utf-8", errors="replace") as fh:
                    file_text = fh.read()
            except OSError as exc:
                file_text, why = None, "unreadable ({})".format(exc)
        cache[key] = (file_text, why)
    if file_text is None:
        if use_rev:
            issues.append("{} source file not found in revision {}: {} ({})".format(
                fid, rev, rel_path, why))
        elif not os.path.isfile(target):
            issues.append("{} source file not found in worktree: {}".format(fid, rel_path))
        else:
            issues.append("{} source file unreadable ({}): {}".format(
                fid, rel_path, why or "error"))
        return issues, warnings
    lines = file_text.splitlines()
    range_ok = True
    if start_line is not None:
        if start_line < 1 or start_line > len(lines):
            range_ok = False
            issues.append("{} source line {} out of bounds for {} (1..{})".format(
                fid, start_line, rel_path, len(lines)))
        elif end_line is not None and (end_line < start_line or end_line > len(lines)):
            range_ok = False
            issues.append("{} source line range {}-{} out of bounds for {} (1..{})".format(
                fid, start_line, end_line, rel_path, len(lines)))
    if symbol:
        sym_re = _symbol_pattern(symbol)
        if not sym_re.search(file_text):
            issues.append("{} source symbol #{} not found in {}".format(fid, symbol, rel_path))
        elif start_line is not None and range_ok:
            hi = end_line if end_line is not None else start_line
            window = "\n".join(lines[start_line - 1:hi])
            if not sym_re.search(window):
                warnings.append("{} source symbol #{} found in {} outside lines {}-{}".format(
                    fid, symbol, rel_path, start_line, hi))
    return issues, warnings


# ----------------------------------------------------- shape actions -----

def _shape_spec_from_args(args, existing=None):
    spec = args.get("spec")
    if spec is None:
        spec = {}
    if not isinstance(spec, dict):
        raise EngineError("spec must be an object")
    merged = dict(spec)
    for key in ("question", "answer", "decided_by", "findings", "not_wanted",
                "decisions", "open"):
        if key in args and args.get(key) is not None and key not in merged:
            merged[key] = args.get(key)
    base = dict(existing or {})
    base.update(merged)
    return base


def _shape_md_path(worktree, slug):
    return os.path.join(_shapings_dir(worktree), slug + ".md")


def _read_shape_md(worktree, slug):
    path = _shape_md_path(worktree, slug)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        raise EngineError("shaping '{}' not found at .riel/shapings/{}.md".format(slug, slug))
    except OSError as exc:
        raise EngineError("cannot read shaping '{}': {}".format(slug, exc))
    return text, path


def _shape_response_dict(worktree, parsed, slug):
    path_rel = ".riel/shapings/{}.md".format(slug)
    mtime = None
    try:
        mtime = os.path.getmtime(_shape_md_path(worktree, slug))
    except OSError:
        mtime = _now()
    shape = dict(parsed)
    shape["slug"] = slug
    shape["format"] = SHAPE_FORMAT
    shape["path"] = path_rel
    shape["created_at"] = mtime
    shape["updated_at"] = mtime
    return shape


def _run_shape(worktree, action, args):
    if action not in SHAPE_ACTIONS:
        raise EngineError("unknown shape action '{}' — accepted: {}".format(
            action, ", ".join(SHAPE_ACTIONS)))
    if action == "list":
        shapes = []
        sdir = _shapings_dir(worktree)
        if os.path.isdir(sdir):
            for f in sorted(os.listdir(sdir)):
                if not f.endswith(".md") or f.startswith("."):
                    continue
                fpath = os.path.join(sdir, f)
                if not os.path.isfile(fpath):
                    continue
                try:
                    with open(fpath, "r", encoding="utf-8") as fh:
                        text = fh.read()
                    data = parse_shaping_markdown(text, f[:-3])
                    mtime = os.path.getmtime(fpath)
                except (OSError, EngineError):
                    continue
                shapes.append({
                    "slug": f[:-3],
                    "id": data.get("id"),
                    "question": data.get("question"),
                    "answer": data.get("answer"),
                    "decided_by": data.get("decided_by"),
                    "findings_count": len(data.get("findings") or []),
                    "open_count": len(data.get("open") or []),
                    "updated_at": mtime,
                })
        return {"ok": True, "shapes": shapes}

    if action in ("create", "update"):
        slug_in = args.get("slug")
        if action == "create":
            spec = _shape_spec_from_args(args)
            slug = slug_in or _derive_slug(str(spec.get("question") or ""))
            slug = _validate_slug(slug)
            md_path = _shape_md_path(worktree, slug)
            existing = None
            if os.path.isfile(md_path):
                if not args.get("force"):
                    raise EngineError(
                        "shaping '{}' already exists — pass force=true to overwrite".format(slug))
                try:
                    with open(md_path, "r", encoding="utf-8") as fh:
                        existing = parse_shaping_markdown(fh.read(), slug)
                except OSError:
                    existing = None
            question = str(spec.get("question") or "").strip()
            answer = str(spec.get("answer") or "").strip()
            if not question:
                raise EngineError("shape.question is required and must be non-empty")
            if not answer:
                raise EngineError("shape.answer is required and must be non-empty")
            findings = _findings_normalize(spec.get("findings"))
            shape = {
                "format": SHAPE_FORMAT,
                "id": (existing.get("id") if isinstance(existing, dict) and existing.get("id")
                       else _new_shaping_id(worktree)),
                "slug": slug,
                "question": question,
                "answer": answer,
                "decided_by": str(spec.get("decided_by") or "").strip(),
                "findings": findings,
                "not_wanted": _str_list(spec.get("not_wanted")),
                "decisions": _str_list(spec.get("decisions")),
                "open": _str_list(spec.get("open")),
            }
            issues, warnings = _validate_shape_dict(worktree, shape)
            if issues:
                raise EngineError("invalid shaping: " + "; ".join(issues))
            with _Locked(worktree):
                _save_shape(worktree, shape)
            out = _shape_response_dict(worktree, shape, slug)
            return {"ok": True, "shape": out, "valid": True, "warnings": warnings}
        slug = slug_in
        if not slug:
            raise EngineError("shape update requires slug")
        slug = _validate_slug(slug)
        with _Locked(worktree):
            text, _path = _read_shape_md(worktree, slug)
            existing = parse_shaping_markdown(text, slug)
            spec = _shape_spec_from_args(args, existing)
            shape = dict(existing)
            for key in ("question", "answer"):
                if key in spec and spec[key] is not None:
                    val = str(spec[key]).strip()
                    if not val:
                        raise EngineError("shape.{} must be non-empty".format(key))
                    shape[key] = val
            if "decided_by" in spec and spec["decided_by"] is not None:
                shape["decided_by"] = str(spec["decided_by"]).strip()
            if "findings" in spec and spec["findings"] is not None:
                shape["findings"] = _findings_normalize(spec["findings"])
            for key in ("not_wanted", "decisions", "open"):
                if key in spec and spec[key] is not None:
                    shape[key] = _str_list(spec[key])
            shape["id"] = existing.get("id")
            shape["slug"] = slug
            shape["format"] = SHAPE_FORMAT
            issues, warnings = _validate_shape_dict(worktree, shape)
            if issues and not args.get("allow_invalid"):
                raise EngineError("invalid shaping: " + "; ".join(issues))
            _save_shape(worktree, shape)
            out = _shape_response_dict(worktree, shape, slug)
        return {"ok": True, "shape": out, "valid": not issues, "warnings": warnings,
                "issues": issues}

    slug = args.get("slug") or args.get("file")
    if not slug:
        raise EngineError("shape {} requires slug".format(action))
    slug = _validate_slug(slug)
    text, _path = _read_shape_md(worktree, slug)
    parsed = parse_shaping_markdown(text, slug)
    issues, warnings = _validate_shape_dict(worktree, parsed)
    res = {"ok": True, "valid": not issues, "issues": issues, "warnings": warnings}
    if action == "status":
        res.update({
            "shape": _shape_response_dict(worktree, parsed, slug),
            "path": ".riel/shapings/{}.md".format(slug),
            "markdown": text,
        })
    return res


def _new_shaping_id(worktree):
    existing = set()
    sdir = _shapings_dir(worktree)
    if os.path.isdir(sdir):
        for f in os.listdir(sdir):
            if f.endswith(".md"):
                try:
                    with open(os.path.join(sdir, f), "r", encoding="utf-8") as fh:
                        data = parse_shaping_markdown(fh.read(), f[:-3])
                except (OSError, EngineError):
                    continue
                if isinstance(data, dict) and data.get("id"):
                    existing.add(data["id"])
    for _ in range(100):
        cand = "shp_" + secrets.token_hex(4)
        if cand not in existing:
            return cand
    return "shp_" + secrets.token_hex(8)[:8]


# --------------------------------------------------- project actions -----

def _project_nodes_normalize(nodes_in):
    nodes = []
    for i, node in enumerate(nodes_in or []):
        if not isinstance(node, dict):
            raise EngineError("project node {} must be an object".format(i + 1))
        nid = node.get("id") or "S{}".format(i + 1)
        nid = str(nid).strip()
        if not nid:
            raise EngineError("project node id must be non-empty")
        title = str(node.get("title") or "").strip()
        if not title:
            raise EngineError("project node {} needs a title".format(nid))
        deps = node.get("depends_on") or []
        if isinstance(deps, str):
            deps = [d for d in re.split(r"[\s,]+", deps) if d]
        if not isinstance(deps, list):
            raise EngineError("node {} depends_on must be a list".format(nid))
        deps = [str(d).strip() for d in deps if str(d).strip()]
        deps = list(dict.fromkeys(deps))
        item = {"id": nid, "title": title,
                "question": str(node.get("question") or title).strip() or title,
                "depends_on": deps}
        if node.get("shaping"):
            item["shaping"] = str(node["shaping"]).strip()
        if node.get("run"):
            item["run"] = str(node["run"]).strip()
        nodes.append(item)
    return nodes


def _project_validate_nodes(worktree, nodes):
    issues = []
    if not nodes:
        issues.append("project needs at least one node")
        return issues
    ids = [n["id"] for n in nodes]
    if len(set(ids)) != len(ids):
        issues.append("duplicate node id")
    idset = set(ids)
    for n in nodes:
        for d in n["depends_on"]:
            if d == n["id"]:
                issues.append("node {} depends on itself".format(n["id"]))
            elif d not in idset:
                issues.append("node {} depends_on unknown node '{}'".format(n["id"], d))
        shp = n.get("shaping")
        if shp:
            spath = os.path.join(_shapings_dir(worktree), str(shp) + ".md")
            if not os.path.isfile(spath):
                issues.append("node {} shaping '{}' not found at .riel/shapings/{}.md".format(
                    n["id"], shp, shp))
    try:
        _topo_sort_check([{"id": n["id"], "depends_on": n["depends_on"]} for n in nodes])
    except EngineError as exc:
        issues.append(str(exc))
    return issues


def _project_status_block(worktree):
    ppath = os.path.join(_riel_root(worktree), "project.json")
    project = _read_json(ppath)
    if not isinstance(project, dict):
        raise EngineError("no project file at .riel/project.json")
    runs_index = {}
    for slug in _list_run_slugs(worktree):
        try:
            r = _read_json(os.path.join(_runs_dir(worktree), slug + ".json"))
        except EngineError:
            continue
        if isinstance(r, dict) and r.get("format") == RUN_FORMAT:
            runs_index[slug] = r
    results = project.get("results") or {}
    nodes = project.get("nodes") or []
    node_by_id = {n["id"]: n for n in nodes}

    def linked_runs(node):
        linked = []
        if node.get("shaping"):
            for slug, r in runs_index.items():
                shp = r.get("shaping")
                sslug = shp.get("slug") if isinstance(shp, dict) else shp
                if sslug == node.get("shaping"):
                    linked.append(slug)
        if node.get("run"):
            if node["run"] not in linked:
                linked.append(node["run"])
        return linked

    def resolved_by_successor(by, seen=None):
        seen = set() if seen is None else seen
        if not by or by in seen:
            return False
        seen.add(by)
        r = runs_index.get(by)
        if isinstance(r, dict) and (r.get("lifecycle") == "done" or _status_of(r, None).get("done")):
            return True
        if isinstance(r, dict) and r.get("lifecycle") == "superseded":
            return resolved_by_successor(r.get("superseded_by"), seen)
        try:
            pr = _read_json(os.path.join(_runs_dir(worktree), str(by) + ".json"))
        except EngineError:
            pr = None
        if isinstance(pr, dict):
            if pr.get("lifecycle") == "done" or _status_of(pr, None).get("done"):
                return True
            if pr.get("lifecycle") == "superseded":
                return resolved_by_successor(pr.get("superseded_by"), seen)
        return False

    statuses = {}

    def compute(nid, stack=None):
        if nid in statuses:
            return statuses[nid]
        if nid not in node_by_id:
            return "pending"
        stack = set() if stack is None else stack
        if nid in stack:
            return "pending"
        stack.add(nid)
        node = node_by_id[nid]
        res = results.get(nid) if isinstance(results, dict) else None
        linked = linked_runs(node)
        done_any = any(isinstance(runs_index.get(s), dict) and
                       (runs_index[s].get("lifecycle") == "done" or _status_of(runs_index[s], None).get("done"))
                       for s in linked)
        active_any = any(isinstance(runs_index.get(s), dict) and
                         runs_index[s].get("lifecycle") in ("active", "paused", "draft")
                         for s in linked)
        outcome = res.get("outcome") if isinstance(res, dict) else None
        if outcome == "done" or done_any:
            st = "done"
        elif outcome == "superseded" and (resolved_by_successor(res.get("by")) or done_any):
            st = "done"
        elif outcome == "superseded":
            # waiting on successor
            if active_any:
                st = "active"
            elif any(compute(d, stack) != "done" for d in node.get("depends_on") or []):
                st = "blocked"
            else:
                st = "pending"
        elif active_any:
            st = "active"
        elif any(compute(d, stack) != "done" for d in node.get("depends_on") or []):
            st = "blocked"
        else:
            st = "pending"
        statuses[nid] = st
        return st

    for n in nodes:
        compute(n["id"])
    nodes_out = []
    for n in nodes:
        linked = linked_runs(n)
        link = None
        for s in linked:
            if isinstance(runs_index.get(s), dict):
                link = s
                break
        if link is None and linked:
            link = linked[0]
        nodes_out.append({
            "id": n["id"],
            "title": n.get("title"),
            "question": n.get("question"),
            "shaping": n.get("shaping"),
            "depends_on": n.get("depends_on") or [],
            "status": statuses.get(n["id"], "pending"),
            "run": link,
            "done": statuses.get(n["id"]) == "done",
        })
    all_done = all(n["done"] for n in nodes_out) if nodes_out else False
    next_id = None
    order = _topo_phases([{"id": n["id"], "depends_on": n.get("depends_on") or []} for n in nodes])
    for nid in order:
        if statuses.get(nid) == "pending":
            next_id = nid
            break
    if next_id is None:
        next_id = "done" if all_done else "blocked"
    return {
        "project": project,
        "title": project.get("title"),
        "done": all_done,
        "next": next_id,
        "nodes": nodes_out,
        "path": ".riel/project.json",
    }


def _run_project(worktree, action, args):
    if action not in PROJECT_ACTIONS:
        raise EngineError("unknown project action '{}' — accepted: {}".format(
            action, ", ".join(PROJECT_ACTIONS)))
    ppath = os.path.join(_riel_root(worktree), "project.json")
    if action == "create":
        spec = args.get("spec")
        if spec is None:
            spec = {"title": args.get("title"), "nodes": args.get("nodes")}
        if not isinstance(spec, dict):
            raise EngineError("spec must be an object")
        nodes_in = spec.get("nodes")
        if not isinstance(nodes_in, list) or not nodes_in:
            raise EngineError("project.nodes must be a non-empty list")
        nodes = _project_nodes_normalize(nodes_in)
        issues = _project_validate_nodes(worktree, nodes)
        if issues:
            raise EngineError("invalid project: " + "; ".join(issues))
        if os.path.isfile(ppath) and not args.get("force"):
            raise EngineError("project already exists at .riel/project.json — pass force=true to overwrite")
        now = _now()
        project = {
            "format": PROJECT_FORMAT,
            "title": str(spec.get("title") or args.get("title") or "").strip(),
            "nodes": nodes,
            "results": {},
            "created_at": now,
            "updated_at": now,
        }
        with _Locked(worktree):
            _save_project(worktree, project)
        block = _project_status_block(worktree)
        return {"ok": True, "project": {
            "title": block["title"], "done": block["done"], "next": block["next"],
            "nodes": block["nodes"], "path": block["path"]}}
    if action == "update":
        spec = args.get("spec") if isinstance(args.get("spec"), dict) else {}
        title = args.get("title") if args.get("title") is not None else spec.get("title")
        nodes_in = args.get("nodes") if args.get("nodes") is not None else spec.get("nodes")
        with _Locked(worktree):
            project = _read_json(ppath)
            if not isinstance(project, dict) or project.get("format") != PROJECT_FORMAT:
                raise EngineError("no project file at .riel/project.json")
            if title is not None:
                project["title"] = str(title).strip()
            if nodes_in is not None:
                if not isinstance(nodes_in, list) or not nodes_in:
                    raise EngineError("project.nodes must be a non-empty list")
                nodes = _project_nodes_normalize(nodes_in)
                issues = _project_validate_nodes(worktree, nodes)
                if issues:
                    raise EngineError("invalid project: " + "; ".join(issues))
                project["nodes"] = nodes
            project["format"] = PROJECT_FORMAT
            project["updated_at"] = _now()
            project.setdefault("results", {})
            _save_project(worktree, project)
        block = _project_status_block(worktree)
        return {"ok": True, "project": {
            "title": block["title"], "done": block["done"], "next": block["next"],
            "nodes": block["nodes"], "path": block["path"]}}
    if action == "validate":
        spec = args.get("spec")
        if isinstance(spec, dict) and spec.get("nodes") is not None:
            try:
                nodes = _project_nodes_normalize(spec.get("nodes"))
                issues = _project_validate_nodes(worktree, nodes)
            except EngineError as exc:
                issues = [str(exc)]
            return {"ok": True, "valid": not issues, "issues": issues, "warnings": []}
        project = _read_json(ppath)
        if not isinstance(project, dict):
            raise EngineError("no project file at .riel/project.json")
        nodes = project.get("nodes") or []
        issues = _project_validate_nodes(worktree, nodes)
        return {"ok": True, "valid": not issues, "issues": issues, "warnings": []}
    _parse_project_results_sync(worktree)
    block = _project_status_block(worktree)
    return {"ok": True, "project": {
        "title": block["title"], "done": block["done"], "next": block["next"],
        "nodes": block["nodes"], "path": block["path"]}}


# ------------------------------------------------------ note actions -----

def _norm_gate_id(value):
    s = str(value).strip()
    if GATE_ID_RE.match(s):
        return s
    if s.startswith("G") and s[1:].isdigit():
        return "G{}".format(int(s[1:]))
    if s.isdigit():
        return "G{}".format(int(s))
    return s


def _norm_q_id(value):
    if isinstance(value, int):
        return "Q{}".format(value)
    s = str(value).strip()
    if Q_ID_RE.match(s):
        return s
    if s.upper().startswith("Q") and s[1:].isdigit():
        return "Q{}".format(int(s[1:]))
    if s.isdigit():
        return "Q{}".format(int(s))
    return s


def _norm_ev_id(value):
    if isinstance(value, int):
        return "E{}".format(value)
    s = str(value).strip()
    if EV_ID_RE.match(s):
        return s
    if s.upper().startswith("E") and s[1:].isdigit():
        return "E{}".format(int(s[1:]))
    if s.isdigit():
        return "E{}".format(int(s))
    return s


def _timeout_for_group(gates, args):
    t = args.get("timeout")
    if t is not None:
        try:
            t = float(t)
        except (TypeError, ValueError):
            raise EngineError("timeout must be a positive number")
        if t <= 0:
            raise EngineError("timeout must be a positive number")
        return t
    gts = [g.get("timeout") for g in gates if g.get("timeout") is not None]
    if gts:
        return float(min(gts))
    dt = args.get("default_timeout")
    if dt is not None:
        try:
            dt = float(dt)
        except (TypeError, ValueError):
            dt = None
        if dt and dt > 0:
            return dt
    raw = os.environ.get("RIEL_NOTE_TIMEOUT")
    if raw:
        try:
            val = float(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return DEFAULT_TIMEOUT


def _run_gate_command(command, worktree, timeout):
    try:
        proc = subprocess.Popen(
            command, shell=True, cwd=worktree, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, start_new_session=True)
    except OSError as exc:
        raise EngineError("could not run command: {}".format(exc))
    try:
        raw, _ = proc.communicate(timeout=timeout)
        return proc.returncode, raw or ""
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (AttributeError, ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                pass
        try:
            raw, _ = proc.communicate(timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            raw = ""
        raw = ((raw or "").rstrip() + "\n[timeout after {}s]".format(
            "{:g}".format(timeout))).strip()
        return 124, raw


def _note_write(worktree, action, args):
    slug = args.get("slug") or args.get("run")
    gates_in = args.get("gates")
    if isinstance(gates_in, str):
        gates_in = [g for g in re.split(r"[\s,]+", gates_in) if g]
    if gates_in is not None and not isinstance(gates_in, list):
        raise EngineError("gates must be a list of gate ids")
    gates_in = gates_in or []
    command = args.get("command")
    covering = args.get("covering")
    claims_filter = args.get("claims")
    if isinstance(claims_filter, str):
        claims_filter = [c for c in re.split(r"[\s,]+", claims_filter) if c]
    if claims_filter is not None and not isinstance(claims_filter, list):
        raise EngineError("claims must be a list")
    partial = bool(args.get("partial", False))
    text = args.get("text")
    decision = args.get("decision")
    open_q = args.get("open")
    close_q = args.get("close")
    settled_by = args.get("settled_by")
    answer = args.get("answer")
    evidence_in = args.get("evidence")

    has_gates = bool(gates_in)
    has_note_text = (text is not None and str(text).strip() != "") or \
                    (decision is not None and str(decision).strip() != "")
    has_open = open_q is not None and str(open_q).strip() != ""
    has_close = close_q is not None and str(close_q).strip() != ""
    cats = []
    if has_gates:
        cats.append("gates")
    if has_note_text:
        cats.append("note_text")
    if has_open:
        cats.append("open")
    if has_close:
        cats.append("close")
    if len(cats) > 1:
        raise EngineError("one note, one kind: cannot mix {} with {}".format(cats[0], cats[1]))
    if not cats:
        raise EngineError("nothing to note — pass gates, text/decision, open or close")

    if has_close:
        if (answer is None or not str(answer).strip()) and evidence_in is None:
            raise EngineError("close Q needs answer or evidence")
    else:
        if answer is not None:
            raise EngineError("answer is only valid with close")
        if evidence_in is not None:
            raise EngineError("evidence is only valid with close")
    if not has_gates:
        if covering is not None:
            raise EngineError("covering is only valid with gates")
        if args.get("partial"):
            raise EngineError("partial is only valid with gates")
        if command is not None:
            raise EngineError("command is only valid with gates")
        if args.get("timeout") is not None:
            raise EngineError("timeout is only valid with gates")
        if claims_filter is not None:
            raise EngineError("claims is only valid with gates")

    # ---- text / decision note ----
    if has_note_text:
        if text is not None and decision is not None and str(text).strip() != str(decision).strip():
            raise EngineError("pass text or decision, not both")
        body = str(decision if decision is not None else text).strip()
        kind = "decision" if decision is not None else "note"
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            if run.get("lifecycle") in ("superseded", "abandoned"):
                raise EngineError("run is {} — cannot add notes".format(run.get("lifecycle")))
            run.setdefault("notes", []).append({"ts": _now(), "kind": kind, "text": body})
            run["notes"] = run["notes"][-MAX_NOTES:]
            run["updated_at"] = _now()
            _save_run(worktree, run)
            status = _status_of(run, _git_state(worktree), False, worktree)
        return {"ok": True, "passed": True, "contract": status}

    # ---- open question ----
    if has_open:
        question = str(open_q).strip()
        if not question:
            raise EngineError("open question must be non-empty")
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            if run.get("lifecycle") in ("superseded", "abandoned"):
                raise EngineError("run is {} — cannot open questions".format(run.get("lifecycle")))
            existing = run.setdefault("open", [])
            nums = [int(q["id"][1:]) for q in existing if Q_ID_RE.match(str(q.get("id") or ""))]
            qid = "Q{}".format(max(nums, default=0) + 1)
            existing.append({
                "id": qid,
                "question": question,
                "settled_by": str(settled_by or "").strip(),
                "answer": None,
                "evidence": None,
                "closed_at": None,
            })
            run["updated_at"] = _now()
            _save_run(worktree, run)
            status = _status_of(run, _git_state(worktree), False, worktree)
        return {"ok": True, "question_id": qid, "passed": True, "contract": status}

    # ---- close question ----
    if has_close:
        qid = _norm_q_id(close_q)
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            if run.get("lifecycle") in ("superseded", "abandoned"):
                raise EngineError("run is {} — cannot close questions".format(run.get("lifecycle")))
            q = None
            for item in run.get("open") or []:
                if item.get("id") == qid:
                    q = item
                    break
            if q is None:
                raise EngineError("unknown question {}".format(qid))
            if (q.get("closed_at") is not None or q.get("answer") is not None
                    or q.get("evidence") is not None):
                raise EngineError("{} already closed".format(qid))
            ans = str(answer).strip() if answer is not None else ""
            ev_id = None
            if evidence_in is not None:
                ev_id = _norm_ev_id(evidence_in)
                ev = None
                for row in run.get("evidence") or []:
                    if row.get("id") == ev_id:
                        ev = row
                        break
                if ev is None:
                    raise EngineError("evidence {} not found".format(ev_id))
                if ev.get("exit_code") != 0 or ev.get("partial"):
                    raise EngineError("evidence {} is not a passing row".format(ev_id))
                gates_by_id = {g["id"]: g for g in _all_gates(run)}
                for gid in ev.get("gates") or []:
                    gate = gates_by_id.get(gid)
                    if gate is None or not _row_valid_for_gate(ev, gate):
                        raise EngineError(
                            "evidence {} is stale for gate {} (command changed)".format(ev_id, gid))
            if not ans and not ev_id:
                raise EngineError("close Q needs answer or evidence")
            if ans:
                q["answer"] = ans
            if ev_id:
                q["evidence"] = ev_id
            q["closed_at"] = _now()
            run["updated_at"] = _now()
            _save_run(worktree, run)
            status = _status_of(run, _git_state(worktree), False, worktree)
        return {"ok": True, "question_id": qid, "passed": True, "contract": status}

    # ---- gate evidence run ----
    run = _load_run(worktree, slug)
    lifecycle = run.get("lifecycle")
    if lifecycle == "paused":
        raise EngineError("run is paused — resume it first")
    if lifecycle == "draft":
        raise EngineError("run is draft — activate it or pass activate: true")
    if lifecycle == "done":
        raise EngineError("run is done — reopen with update only if the plan changes")
    if lifecycle != "active":
        raise EngineError("run is {} — gate evidence needs an active run".format(lifecycle))

    gate_ids = []
    for g in gates_in:
        gid = _norm_gate_id(g)
        if gid not in gate_ids:
            gate_ids.append(gid)
    gates_by_id = {g["id"]: g for p in run.get("phases") or [] for g in p.get("gates") or []}
    for gid in gate_ids:
        if gid not in gates_by_id:
            raise EngineError("unknown gate '{}' — gates: {}".format(
                gid, ", ".join(sorted(gates_by_id)) or "(none)"))
    target_gates = [gates_by_id[g] for g in gate_ids]

    frozen = [g for g in target_gates if _norm_ws(g.get("cmd"))]
    unfrozen = [g for g in target_gates if not _norm_ws(g.get("cmd"))]
    frozen_cmds = []
    for g in frozen:
        c = _norm_ws(g["cmd"])
        if c not in [x[0] for x in frozen_cmds]:
            frozen_cmds.append((c, g["cmd"]))
    if len(frozen_cmds) == 1 and not unfrozen:
        cmd0 = frozen_cmds[0][0]
        if command is not None and _norm_ws(command) != cmd0:
            raise EngineError("gate {} is frozen to {!r} — got {!r} (omit command for frozen gates)".format(
                frozen[0]["id"], frozen[0]["cmd"], command))
    elif len(frozen_cmds) > 1 and command is not None and _norm_ws(command) != "":
        raise EngineError("several frozen gate commands in this note — omit command")
    if unfrozen and (command is None or str(command).strip() == ""):
        raise EngineError("gate(s) {} have no frozen cmd — pass command".format(
            ", ".join(g["id"] for g in unfrozen)))

    groups = []
    for norm_cmd, exact_cmd in frozen_cmds:
        gs = [g for g in frozen if _norm_ws(g["cmd"]) == norm_cmd]
        groups.append({"cmd": exact_cmd, "norm": norm_cmd, "gates": gs})
    if unfrozen:
        ucmd = str(command)
        unorm = _norm_ws(ucmd)
        found = None
        for grp in groups:
            if grp["norm"] == unorm:
                found = grp
                break
        if found is not None:
            found["gates"].extend(unfrozen)
        else:
            groups.append({"cmd": ucmd, "norm": unorm, "gates": unfrozen})

    groups_proves = {}
    for grp in groups:
        union = []
        for g in grp["gates"]:
            for c in g.get("proves") or []:
                if c not in union:
                    union.append(c)
        groups_proves[grp["norm"]] = union
    all_proves_union = []
    for grp in groups:
        for c in groups_proves[grp["norm"]]:
            if c not in all_proves_union:
                all_proves_union.append(c)
    if claims_filter is not None:
        filter_ids = [str(c).strip() for c in claims_filter if str(c).strip()]
        bad = [c for c in filter_ids if c not in all_proves_union]
        if bad:
            raise EngineError("claim(s) {} not in proves of given gates".format(", ".join(bad)))
        claims_filter = filter_ids

    executed = []
    for grp in groups:
        timeout = _timeout_for_group(grp["gates"], args)
        exit_code, raw_text = _run_gate_command(grp["cmd"], worktree, timeout)
        executed.append({
            "cmd": grp["cmd"], "norm": grp["norm"], "gates": grp["gates"],
            "exit_code": exit_code, "raw": raw_text, "timeout": timeout,
        })

    git_info = _git_state(worktree)
    now = _now()
    results = []
    with _Locked(worktree):
        run2 = _load_run(worktree, slug)
        if run2.get("lifecycle") != "active":
            raise EngineError("run lifecycle changed while running ({}) — re-run".format(
                run2.get("lifecycle")))
        gates_by_id2 = {g["id"]: g for p in run2.get("phases") or [] for g in p.get("gates") or []}
        for grp in groups:
            for g in grp["gates"]:
                live = gates_by_id2.get(g["id"])
                if live is None or _norm_ws(live.get("cmd")) != _norm_ws(g.get("cmd")):
                    raise EngineError("gate command changed while running — re-run")
        next_n = 1 + max((int(str(e["id"])[1:]) for e in run2.get("evidence") or []
                          if str(e.get("id", "")).startswith("E") and str(e["id"])[1:].isdigit()),
                         default=0)
        log_dir = _logs_dir(worktree)
        for idx, grp in enumerate(executed):
            eid = "E{}".format(next_n + idx)
            exit_code = grp["exit_code"]
            raw_text = grp["raw"]
            passed_group = (exit_code == 0 and not partial)
            union = []
            for g in grp["gates"]:
                for c in g.get("proves") or []:
                    if c not in union:
                        union.append(c)
            if passed_group:
                if claims_filter is not None:
                    row_claims = [c for c in claims_filter if c in union]
                else:
                    row_claims = list(union)
            else:
                row_claims = []
            cover = str(covering).strip() if covering else ", ".join(
                g.get("label") or g["id"] for g in grp["gates"])
            log_rel = None
            if raw_text:
                os.makedirs(log_dir, exist_ok=True)
                log_abs = os.path.join(log_dir, eid + ".log")
                _atomic_write(log_abs, raw_text)
                log_rel = _rel_riel(worktree, log_abs)
            row = {
                "id": eid,
                "rev": run2.get("rev", 1),
                "gates": [g["id"] for g in grp["gates"]],
                "claims": row_claims,
                "command": grp["cmd"],
                "exit_code": exit_code,
                "partial": partial,
                "covering": cover,
                "tree": git_info["tree_sha"] if git_info is not None else None,
                "ts": now,
                "out": raw_text[-OUT_TAIL_CHARS:],
                "log": log_rel,
            }
            run2.setdefault("evidence", []).append(row)
            results.append({
                "evidence": eid,
                "gates": [g["id"] for g in grp["gates"]],
                "claims": row_claims,
                "command": grp["cmd"],
                "exit_code": exit_code,
                "passed": passed_group,
                "out_tail": raw_text[-NOTE_SNIPPET_CHARS:],
            })
        scope_v = _scope_violations_for(run2.get("scope_baseline"), git_info, run2.get("scope"))
        pre_status = _status_of(run2, git_info, False, worktree)
        if (run2.get("lifecycle") == "active" and pre_status["done"]
                and not scope_v):
            run2["lifecycle"] = "done"
        run2["updated_at"] = now
        _save_run(worktree, run2)
        status = _status_of(run2, git_info, include_todos=True, worktree=worktree)
        _parse_project_results_sync(worktree)
    passed_all = all(r["exit_code"] == 0 and not partial for r in results)
    first_exit = results[0]["exit_code"] if len(results) == 1 else (0 if passed_all else 1)
    return {
        "ok": True,
        "passed": passed_all,
        "gate_passed": passed_all,
        "exit_code": first_exit,
        "evidence_ids": [r["evidence"] for r in results],
        "results": results,
        "contract": status,
        "scope_violations": status.get("scope_violations", []),
    }


# ------------------------------------------------------ run actions ------

def _reopened_gates(before_run, after_run):
    before_gates = {g["id"]: g for g in _all_gates(before_run)}
    ev = after_run.get("evidence") or []
    reopened = []
    for g in _all_gates(after_run):
        gid = g["id"]
        was = _gate_passed(before_gates.get(gid, {}), before_run.get("evidence") or []) if gid in before_gates else False
        now_passed = _gate_passed(g, ev)
        if was and not now_passed:
            reopened.append(gid)
    return reopened


def _formula_ok(run, git_info):
    ev = run.get("evidence") or []
    gates = _all_gates(run)
    claims = _all_claims(run)
    gates_by_id = {g["id"]: g for g in gates}
    if not (len(claims) > 0 or len(gates) > 0):
        return False
    if not all(_gate_passed(g, ev) for g in gates):
        return False
    if not all(_claim_covered(c["id"], run, gates_by_id) for c in claims):
        return False
    if _scope_violations_for(run.get("scope_baseline"), git_info, run.get("scope")):
        return False
    return True


def _run_actions(worktree, action, args):
    if action not in RUN_ACTIONS:
        raise EngineError("unknown run action '{}' — accepted: {}".format(
            action, ", ".join(RUN_ACTIONS)))

    if action == "list":
        include_todos = bool(args.get("include_todos", False))
        git_info = _git_state(worktree)
        contracts = []
        for slug in _list_run_slugs(worktree):
            try:
                run = _load_run(worktree, slug)
            except EngineError:
                continue
            contracts.append(_status_of(run, git_info, include_todos=include_todos, worktree=worktree))
        return {"ok": True, "contracts": contracts}

    if action == "status":
        include_todos = bool(args.get("include_todos", False))
        include_markdown = args.get("include_markdown") is True
        slug = args.get("slug") or args.get("run")
        git_info = _git_state(worktree)
        run = _load_run(worktree, slug)
        res = {"ok": True, "contract": _status_of(run, git_info, include_todos=include_todos,
                                                  worktree=worktree)}
        if include_markdown:
            res["markdown"] = _render_run_md(run)
        return res

    if action == "create":
        spec = args.get("spec")
        if spec is None:
            raise EngineError("run create requires spec")
        slug_in = args.get("slug")
        if slug_in:
            slug = _validate_slug(str(slug_in).strip())
        else:
            objective = spec.get("objective") if isinstance(spec, dict) else ""
            slug = _validate_slug(_derive_slug(str(objective or "")))
        warnings = []
        activate = bool(args.get("activate", True))
        run = _build_run_from_spec(worktree, slug, spec, activate, warnings)
        json_path = os.path.join(_runs_dir(worktree), slug + ".json")
        with _Locked(worktree):
            existing = _read_json(json_path)
            if existing is not None and not args.get("force"):
                raise EngineError("run '{}' already exists — pass force=true or riel_run update".format(slug))
            if existing is not None:
                dest = os.path.join(_next_archive_ts(worktree), RUNS_DIR)
                os.makedirs(dest, exist_ok=True)
                for name in (slug + ".json", slug + ".md"):
                    src = os.path.join(_runs_dir(worktree), name)
                    if os.path.isfile(src):
                        shutil.copy2(src, os.path.join(dest, name))
            git_info = _git_state(worktree)
            if activate and git_info is not None:
                run["scope_baseline"] = dict(git_info["blobs"])
            _save_run(worktree, run)
            _parse_project_results_sync(worktree)
            status = _status_of(run, _git_state(worktree), bool(args.get("include_todos")), worktree)
        return {"ok": True, "contract": status, "warnings": warnings,
                "path": ".riel/runs/{}.json".format(slug)}

    if action == "validate":
        spec = args.get("spec")
        slug = args.get("slug") or args.get("run")
        if isinstance(spec, dict):
            issues, warnings = _validate_spec_for_run(worktree, spec)
            return {"ok": True, "valid": not issues, "issues": issues, "warnings": warnings}
        if not slug:
            raise EngineError("run validate needs spec or slug")
        run = _load_run(worktree, slug)
        issues, warnings = _validate_run_dict(worktree, run)
        return {"ok": True, "valid": not issues, "issues": issues, "warnings": warnings}

    if action == "update":
        slug = args.get("slug") or args.get("run")
        if not slug:
            raise EngineError("run update requires slug")
        slug = _validate_slug(slug)
        spec = args.get("spec")
        if spec is None:
            spec = {}
        if not isinstance(spec, dict):
            raise EngineError("spec must be an object")
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            if run.get("lifecycle") in ("superseded", "abandoned"):
                raise EngineError("run is {} — create a new one or archive it".format(run.get("lifecycle")))
            before = json.loads(json.dumps(run))
            spec_issues = _placeholder_issues("spec", spec)
            if spec_issues:
                raise EngineError("; ".join(spec_issues))
            for key in ("title", "objective", "context", "deliverable"):
                if key in spec and spec[key] is not None:
                    val = str(spec[key]).strip()
                    if key == "objective" and not val:
                        raise EngineError("objective cannot be empty")
                    if key == "title" and not val:
                        val = run.get("title")
                    run[key] = val
            for key in ("constraints", "do_not"):
                if key in spec and spec[key] is not None:
                    run[key] = _coerce_list(spec[key])
            scope_changed = False
            if "scope" in spec or "allow" in spec or "deny" in spec:
                new_scope = _normalize_scope(spec)
                scope_changed = new_scope != (run.get("scope") or {"allow": [], "deny": []})
                run["scope"] = new_scope
            if "phases" in spec and spec["phases"] is not None:
                phases = _load_spec_phases({"phases": spec["phases"]}, worktree)
                if phases:
                    run["phases"] = phases
            if "shaping" in spec:
                shaping, sha = _resolve_shaping_for_run(worktree, spec.get("shaping"))
                run["shaping"] = shaping
                run["shaping_sha"] = sha
            activate = args.get("activate")
            if activate and run.get("lifecycle") == "draft":
                run["lifecycle"] = "active"
                if run.get("scope_baseline") is None:
                    gi = _git_state(worktree)
                    if gi is not None:
                        run["scope_baseline"] = dict(gi["blobs"])
            if scope_changed or args.get("reset_baseline"):
                gi = _git_state(worktree)
                run["scope_baseline"] = dict(gi["blobs"]) if gi is not None else None
            run["rev"] = int(run.get("rev", 0)) + 1
            run["updated_at"] = _now()
            gi = _git_state(worktree)
            post_status = _status_of(run, gi, False, worktree)
            lc = run.get("lifecycle")
            formula_ok = _formula_ok(run, gi)
            if lc == "done" and not formula_ok:
                run["lifecycle"] = "active"
            elif lc == "active" and formula_ok:
                run["lifecycle"] = "done"
            _save_run(worktree, run)
            _parse_project_results_sync(worktree)
            status = _status_of(run, gi, bool(args.get("include_todos")), worktree)
            reopened = _reopened_gates(before, run)
            assert post_status is not None
        return {"ok": True, "contract": status, "reopened_gates": reopened}

    if action == "activate":
        slug = args.get("slug") or args.get("run")
        if not slug:
            raise EngineError("run activate requires slug")
        slug = _validate_slug(slug)
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            lc = run.get("lifecycle")
            if lc == "active":
                return {"ok": True, "contract": _status_of(run, _git_state(worktree),
                                                          bool(args.get("include_todos")), worktree)}
            if lc != "draft":
                raise EngineError("run is {} — cannot activate".format(lc))
            gi = _git_state(worktree)
            run["lifecycle"] = "active"
            run["scope_baseline"] = dict(gi["blobs"]) if gi is not None else None
            run["updated_at"] = _now()
            if _formula_ok(run, gi):
                run["lifecycle"] = "done"
            _save_run(worktree, run)
            _parse_project_results_sync(worktree)
            status = _status_of(run, _git_state(worktree), bool(args.get("include_todos")), worktree)
        return {"ok": True, "contract": status}

    if action == "pause":
        slug = args.get("slug") or args.get("run")
        if not slug:
            raise EngineError("run pause requires slug")
        slug = _validate_slug(slug)
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            if run.get("lifecycle") != "active":
                raise EngineError("run is {} — only active runs can be paused".format(run.get("lifecycle")))
            run["lifecycle"] = "paused"
            run["lifecycle_reason"] = str(args.get("reason") or "").strip() or None
            run["updated_at"] = _now()
            _save_run(worktree, run)
            status = _status_of(run, _git_state(worktree), bool(args.get("include_todos")), worktree)
        return {"ok": True, "contract": status}

    if action == "resume":
        slug = args.get("slug") or args.get("run")
        if not slug:
            raise EngineError("run resume requires slug")
        slug = _validate_slug(slug)
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            lc = run.get("lifecycle")
            if lc not in ("paused", "draft"):
                raise EngineError("run is {} — cannot resume".format(lc))
            gi = _git_state(worktree)
            run["lifecycle"] = "active"
            run["lifecycle_reason"] = None
            if lc == "draft" and run.get("scope_baseline") is None and gi is not None:
                run["scope_baseline"] = dict(gi["blobs"])
            if _formula_ok(run, gi):
                run["lifecycle"] = "done"
            run["updated_at"] = _now()
            _save_run(worktree, run)
            _parse_project_results_sync(worktree)
            status = _status_of(run, _git_state(worktree), bool(args.get("include_todos")), worktree)
        return {"ok": True, "contract": status}

    if action == "supersede":
        slug = args.get("slug") or args.get("run")
        by = args.get("by")
        if not slug or not by:
            raise EngineError("run supersede requires slug and by")
        slug = _validate_slug(str(slug))
        by = _validate_slug(str(by))
        if slug == by:
            raise EngineError("run cannot supersede itself")
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            if not os.path.isfile(os.path.join(_runs_dir(worktree), by + ".json")):
                raise EngineError("successor run '{}' does not exist".format(by))
            if run.get("lifecycle") == "abandoned":
                raise EngineError("run is abandoned — cannot supersede")
            run["lifecycle"] = "superseded"
            run["superseded_by"] = by
            run["lifecycle_reason"] = str(args.get("reason") or "").strip() or None
            run["updated_at"] = _now()
            _save_run(worktree, run)
            project = _read_json(os.path.join(_riel_root(worktree), "project.json"))
            if isinstance(project, dict) and project.get("format") == PROJECT_FORMAT:
                results = project.setdefault("results", {})
                for node in project.get("nodes") or []:
                    nid = node.get("id")
                    linked = node.get("run") == slug
                    if not linked and node.get("shaping") and run.get("shaping"):
                        shp = run.get("shaping")
                        sslug = shp.get("slug") if isinstance(shp, dict) else shp
                        linked = (sslug == node.get("shaping"))
                    if linked:
                        results[nid] = {"run": slug, "outcome": "superseded",
                                        "by": by, "at": _now()}
                project["updated_at"] = _now()
                _save_project(worktree, project)
            status = _status_of(run, _git_state(worktree), bool(args.get("include_todos")), worktree)
        return {"ok": True, "contract": status}

    if action == "abandon":
        slug = args.get("slug") or args.get("run")
        if not slug:
            raise EngineError("run abandon requires slug")
        slug = _validate_slug(str(slug))
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            run["lifecycle"] = "abandoned"
            run["lifecycle_reason"] = str(args.get("reason") or "").strip() or None
            run["updated_at"] = _now()
            _save_run(worktree, run)
            status = _status_of(run, _git_state(worktree), bool(args.get("include_todos")), worktree)
        return {"ok": True, "contract": status}

    if action == "archive":
        slug = args.get("slug") or args.get("run")
        if not slug:
            raise EngineError("run archive requires slug")
        slug = _validate_slug(str(slug))
        with _Locked(worktree):
            run = _load_run(worktree, slug)
            project = _read_json(os.path.join(_riel_root(worktree), "project.json"))
            if isinstance(project, dict) and project.get("format") == PROJECT_FORMAT:
                results = project.setdefault("results", {})
                if run.get("lifecycle") == "done" or _status_of(run, None).get("done"):
                    for node in project.get("nodes") or []:
                        nid = node.get("id")
                        linked = node.get("run") == slug
                        if not linked and node.get("shaping") and run.get("shaping"):
                            shp = run.get("shaping")
                            sslug = shp.get("slug") if isinstance(shp, dict) else shp
                            linked = (sslug == node.get("shaping"))
                        if linked and not (isinstance(results.get(nid), dict)
                                           and results[nid].get("outcome") == "done"
                                           and results[nid].get("run") == slug):
                            results[nid] = {"run": slug, "outcome": "done", "by": None, "at": _now()}
                project["updated_at"] = _now()
                _save_project(worktree, project)
            dest_root = _next_archive_ts(worktree)
            dest = os.path.join(dest_root, RUNS_DIR)
            os.makedirs(dest, exist_ok=True)
            runs_dir = _runs_dir(worktree)
            for name in (slug + ".json", slug + ".md"):
                src = os.path.join(runs_dir, name)
                if os.path.isfile(src):
                    shutil.move(src, os.path.join(dest, name))
            archived_to = ".riel/archive/" + os.path.basename(dest_root)
        return {"ok": True, "archived_slug": slug, "archived_to": archived_to}

    if action == "slice":
        slug = args.get("slug") or args.get("run")
        phase_ref = args.get("phase")
        if not slug:
            raise EngineError("run slice requires slug")
        slug = _validate_slug(str(slug))
        run = _load_run(worktree, slug)
        if run.get("lifecycle") in ("superseded", "abandoned"):
            raise EngineError("run is {} — cannot slice".format(run.get("lifecycle")))
        phases = run.get("phases") or []
        if phase_ref is None:
            raise EngineError("run slice requires phase")
        phase = None
        if isinstance(phase_ref, int) or (isinstance(phase_ref, str) and phase_ref.strip().isdigit()):
            idx = int(phase_ref)
            if 1 <= idx <= len(phases):
                phase = phases[idx - 1]
        if phase is None:
            for p in phases:
                if p["id"] == str(phase_ref).strip():
                    phase = p
                    break
        if phase is None:
            raise EngineError("unknown phase '{}' — phases: {}".format(
                phase_ref, ", ".join(p["id"] for p in phases)))
        return {"ok": True, "slice": {
            "slug": run.get("slug"),
            "title": run.get("title"),
            "objective": run.get("objective"),
            "context": run.get("context"),
            "deliverable": run.get("deliverable"),
            "constraints": run.get("constraints") or [],
            "do_not": run.get("do_not") or [],
            "scope": run.get("scope") or {"allow": [], "deny": []},
            "phase": {
                "id": phase["id"],
                "title": phase.get("title"),
                "steps": phase.get("steps") or [],
                "depends_on": phase.get("depends_on") or [],
                "claims": phase.get("claims") or [],
                "gates": phase.get("gates") or [],
            },
        }}

    raise EngineError("unknown run action '{}'".format(action))


# ------------------------------------------------------ clean action -----

def _copy_verified(src_dir, dest_dir, skip=()):
    copied = []
    for root, dirs, files in os.walk(src_dir):
        top = os.path.abspath(root) == os.path.abspath(src_dir)
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))
                   and not (top and d in skip)]
        for name in sorted(files):
            src = os.path.join(root, name)
            if os.path.islink(src):
                continue
            rel = os.path.relpath(src, src_dir)
            dst = os.path.join(dest_dir, rel)
            os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
            shutil.copy2(src, dst)
            if os.path.getsize(src) != os.path.getsize(dst):
                raise EngineError("archive verification failed for {} — nothing was removed".format(rel))
            if _sha256_file(src) != _sha256_file(dst):
                raise EngineError("archive verification failed for {} — nothing was removed".format(rel))
            copied.append(rel)
    return copied


def _run_clean(worktree, action, args):
    if action not in CLEAN_ACTIONS:
        raise EngineError("unknown clean action '{}' — accepted: {}".format(
            action, ", ".join(CLEAN_ACTIONS)))
    riel_dir = _riel_root(worktree)
    if not os.path.isdir(riel_dir):
        return {"ok": True, "cleaned": False, "message": "nothing to clean", "worktree": worktree}
    force = bool(args.get("force", False))
    with _Locked(worktree):
        entries = [e for e in sorted(os.listdir(riel_dir)) if e not in (LOCK_NAME, ARCHIVE_DIR)]
        if not entries:
            return {"ok": True, "cleaned": False, "message": "nothing to clean", "worktree": worktree}
        dest = None
        if not force:
            root = _archive_dir(worktree)
            if os.path.islink(root):
                raise EngineError("archive root is a symlink: {} — refusing to write through it".format(root))
            stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
            dest = os.path.join(root, stamp)
            n = 2
            while os.path.exists(dest):
                dest = os.path.join(root, "{}-{}".format(stamp, n))
                n += 1
            os.makedirs(dest, exist_ok=True)
            _copy_verified(riel_dir, dest, skip=(ARCHIVE_DIR, LOCK_NAME))
        for name in entries:
            path = os.path.join(riel_dir, name)
            if os.path.islink(path):
                os.unlink(path)
            elif os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.unlink(path)
        archived_to = (".riel/archive/" + os.path.basename(dest)) if dest else None
    if force:
        return {"ok": True, "cleaned": True, "archived": False,
                "message": "wiped .riel/ (force=true; no new archive written)"}
    return {"ok": True, "cleaned": True, "archived": True,
            "archived_to": archived_to,
            "restore": "cp -a {}/. {}/.riel/".format(archived_to, worktree)}


# ----------------------------------------------------------- dispatch ----

_RESOURCES = {
    "run": (RUN_ACTIONS, _run_actions),
    "shape": (SHAPE_ACTIONS, _run_shape),
    "project": (PROJECT_ACTIONS, _run_project),
    "note": (NOTE_ACTIONS, _note_write),
    "clean": (CLEAN_ACTIONS, _run_clean),
}


def dispatch(request, worktree):
    """Single entry point. Never raises: every failure is `{ok: False, error}`."""
    try:
        if not isinstance(request, dict):
            return {"ok": False, "error": "request must be an object"}
        if not isinstance(worktree, str) or not worktree.strip():
            return {"ok": False, "error": "worktree is not a directory: {}".format(worktree)}
        wt = os.path.abspath(os.path.expanduser(worktree))
        if not os.path.isdir(wt):
            return {"ok": False, "error": "worktree is not a directory: {}".format(worktree)}
        resource = request.get("resource")
        action = request.get("action")
        args = request.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return {"ok": False, "error": "args must be an object"}
        if resource not in _RESOURCES:
            return {"ok": False, "error": "unknown resource '{}' — accepted: {}".format(
                resource, ", ".join(_RESOURCES))}
        actions, fn = _RESOURCES[resource]
        if action not in actions:
            return {"ok": False, "error": "unknown {} action '{}' — accepted: {}".format(
                resource, action, ", ".join(actions))}
        result = fn(wt, action, args)
        if not isinstance(result, dict):
            return {"ok": False, "error": "internal: handler did not return an object"}
        result.setdefault("ok", True)
        json.dumps(result, ensure_ascii=False)
        return result
    except EngineError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": "internal: {}".format(exc)}


# --------------------------------------------------------------- CLI -----

def _main(argv):
    if "--version" in argv:
        print(VERSION)
        return 0
    worktree = None
    request_text = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--worktree" and i + 1 < len(argv):
            worktree = argv[i + 1]
            i += 2
            continue
        if request_text is None and not arg.startswith("--"):
            request_text = arg
        i += 1
    if worktree is None and request_text is None:
        print(json.dumps({"ok": False, "error": "usage: run.py --worktree DIR 'JSON_REQUEST' | --version"}))
        return 1
    try:
        request = json.loads(request_text) if request_text is not None else None
    except Exception as exc:
        print(json.dumps({"ok": False, "error": "invalid JSON request: {}".format(exc)}))
        return 1
    result = dispatch(request, worktree if worktree is not None else "")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
