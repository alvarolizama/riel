"""The worktree's CONTRACTS for the desktop chip — safe, bounded reads.

Stdlib only, and importable without FastAPI so the repo suite can test it
directly. Canonical state lives in `.riel/runs/slug.json` only: v6.1 writes no
`.md` beside it. The Markdown the dialog renders is rendered IN MEMORY by the
engine — `read_run` asks for it with `run status` + `include_markdown: true`
in the SAME call that returns the status object.

Two answers, two shapes:

* `read_runs(worktree)` → the LISTING the chip's counter and dialog list use:
  `{present, worktree, contracts, active, pending, total, …}`. Each contract
  carries its slug, engine status and pending counts — no markdown, so the
  listing stays light however many tracks there are.
* `read_run(worktree, slug)` → ONE contract: the engine-rendered markdown
  (capped) for the dialog plus the engine's own status object.

The engine is reached through `tools._call_engine` — in-process dispatch when
available, with the CLI subprocess fallback otherwise. The worktree is
symlink-resolved and every contract file must land inside it after resolution.
Nothing here reads or requires a `.md` file under `.riel/runs/`: existence is
the canonical `.json` (or the engine's answer), never a Markdown view.

Never raises: the caller is an HTTP route and the chip must degrade to
"no contracts" instead of a 500.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

try:  # a package import when the host loaded us as one …
    from .. import tools
except ImportError:  # … and a by-path load when it did not (repo suite, dashboard)
    import importlib.util as _ilu

    _spec = _ilu.spec_from_file_location(
        "riel_dashboard_load", str(Path(__file__).resolve().parent.parent / "_load.py"))
    if _spec is None or _spec.loader is None:  # pragma: no cover - defensive
        raise RuntimeError("cannot load _load.py beside the dashboard")
    _load = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_load)
    tools = _load.sibling("riel_plugin_tools", "tools.py")

PLUGIN_DIR = Path(__file__).resolve().parent.parent
ENGINE = PLUGIN_DIR / "engine" / "run.py"
TIMEOUT_SECS = 15
# A contract is working memory for the task in flight, not a book — if the
# view ever grows past this, the dialog still opens, it just stops at the cap.
MAX_RUN_CHARS = 262_144
_RUNS_PARTS = (".riel", "runs")


def _blank(worktree: str) -> dict:
    return {"present": False, "worktree": worktree, "markdown": "", "chars": 0,
            "status": None, "updated": None, "stale_secs": None}


def _blank_listing(worktree: str) -> dict:
    return {"present": False, "worktree": worktree, "contracts": [],
            "active": 0, "pending": 0, "total": 0,
            "updated": None, "stale_secs": None}


def _resolve(worktree: str) -> tuple:
    """(root, error) — the worktree symlink-resolved, or the reason it is junk."""
    raw = str(worktree or "").strip()
    if not raw:
        # An empty value must NOT fall back to the gateway's cwd.
        return "", "worktree is required"
    try:
        root = os.path.realpath(os.path.abspath(os.path.expanduser(raw)))
    except (OSError, ValueError) as exc:
        return "", f"worktree is unusable: {exc}"
    if not os.path.isdir(root):
        return root, "worktree is not a directory"
    return root, ""


def _clean_slug(slug) -> str:
    name = str(slug or "").strip()
    if name.endswith(".json"):
        name = name[:-5]
    elif name.endswith(".md"):
        name = name[:-3]
    return name


def _contract_path(root: str, slug: str):
    """(path, error) — one contract's canonical JSON, refusing symlink escapes."""
    name = _clean_slug(slug)
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return None, "slug must be a bare contract name"
    folder = Path(root).joinpath(*_RUNS_PARTS)
    candidate = folder / (name + ".json")
    try:
        if candidate.is_symlink() or folder.is_symlink():
            return None, "the contract path contains a symlink"
        resolved = Path(os.path.realpath(candidate))
    except (OSError, ValueError) as exc:
        return None, f"contract path is unusable: {exc}"
    if not str(resolved).startswith(str(root) + os.sep):
        return None, "the contract path escapes the worktree (symlink)"
    if not resolved.is_file():
        return None, ""
    return resolved, ""


def _contract_paths(root: str) -> list:
    """[(slug, json_path)] for every contract in .riel/runs/ (views are ignored)."""
    folder = Path(root).joinpath(*_RUNS_PARTS)
    try:
        if folder.is_symlink() or not folder.is_dir():
            return []
        names = sorted(p.name for p in folder.iterdir())
    except (OSError, ValueError):
        return []
    out = []
    for name in names:
        if not name.endswith(".json"):
            continue
        slug = name[:-5]
        path, error = _contract_path(root, slug)
        if path is not None and not error:
            out.append((slug, path))
    return out


def _engine_list(root: str, timeout: int = TIMEOUT_SECS) -> dict:
    """The engine's `run list` result, `{"error": ...}` when it fails."""
    try:
        result = tools._call_engine("run", "list", {}, root, timeout=timeout)
    except Exception as exc:
        return {"error": f"the engine's list call failed: {exc}"}
    if not isinstance(result, dict):
        return {"error": "the engine's list call did not return an object"}
    if not result.get("ok"):
        return {"error": (
            str(result.get("error") or "").strip()
            or "the engine's list call failed"
        )}
    return result


def _engine_status(root: str, slug: str, timeout: int = TIMEOUT_SECS) -> dict:
    """One contract from the engine, IN ONE CALL: status + rendered markdown.

    `{"ok": True, "contract": {...}, "markdown": "..."}` on success;
    `{"ok": False, "error": ...}` when the call fails or the engine refuses
    the slug. Nothing is read from disk here: v6.1 writes no `.md` view.
    """
    try:
        result = tools._call_engine(
            "run", "status",
            {"slug": slug, "include_markdown": True}, root, timeout=timeout)
    except Exception as exc:
        return {"ok": False, "error": f"the engine's status call failed: {exc}"}
    if not isinstance(result, dict):
        return {"ok": False,
                "error": "the engine's status call did not return an object"}
    if not result.get("ok"):
        return {"ok": False, "error": (
            str(result.get("error") or "").strip()
            or "the engine's status call failed"
        )}
    return result


def _pending(state: dict, key: str, done_value: str) -> int:
    """Pending count for one register — dict id→word, else 0."""
    register = state.get(key)
    if isinstance(register, dict):
        return sum(1 for v in register.values() if v != done_value)
    return 0


def _is_active(state: dict) -> bool:
    """A contract is active only when lifecycle is active and it is not done."""
    return state.get("lifecycle") == "active" and not bool(state.get("done"))


def _mtime(path) -> tuple:
    try:
        updated = int(path.stat().st_mtime)
        return updated, max(0, int(time.time()) - updated)
    except OSError:
        return None, None


def read_runs(worktree: str, timeout: int = TIMEOUT_SECS) -> dict:
    """Every contract in the worktree — the chip's counter and dialog list.

    `active` counts active contracts; `pending` counts active contracts with
    pending claims/gates or scope violations, so the chip shows `pending/active`.
    One engine call (`run list`), no tool wrapper, no TodoStore.
    """
    root, error = _resolve(worktree)
    report = _blank_listing(root)
    if error:
        report["error"] = error
        if not root:
            report["worktree"] = ""
        return report
    paths = _contract_paths(root)
    if not paths:
        return report
    listing = _engine_list(root, timeout=timeout)
    if listing.get("error"):
        report["error"] = listing["error"]
        return report
    by_slug = {c.get("slug"): c for c in (listing.get("contracts") or [])
               if isinstance(c, dict)}
    newest, rows = None, []
    for slug, path in paths:
        state = by_slug.get(slug) or {}
        updated, stale = _mtime(path)
        if updated is not None and (newest is None or updated > newest):
            newest = updated
        focus = state.get("focus")
        rows.append({
            "slug": slug,
            "run": os.path.relpath(path, root),
            "status": state,
            "lifecycle": state.get("lifecycle"),
            "active": _is_active(state),
            "done": bool(state.get("done")),
            "pending_claims": _pending(state, "claims", "covered"),
            "pending_gates": _pending(state, "gates", "passed"),
            "current_phase": state.get("current_phase"),
            "ready_phases": list(state.get("ready_phases") or []),
            "next": state.get("next"),
            "revision": state.get("rev", state.get("revision")),
            "scope_violations": list(state.get("scope_violations") or []),
            "stuck_gates": dict(state.get("stuck_gates") or {}),
            "focus": focus if isinstance(focus, dict) else None,
            "updated": updated,
            "stale_secs": stale,
        })
    report["present"] = True
    report["contracts"] = rows
    report["total"] = len(rows)
    report["active"] = sum(1 for r in rows if r["active"])
    report["pending"] = sum(
        1 for r in rows
        if r["active"] and (
            r["pending_claims"]
            or r["pending_gates"]
            or r["scope_violations"]
        )
    )
    report["updated"] = newest
    report["stale_secs"] = max(0, int(time.time()) - newest) if newest else None
    return report


def read_run(worktree: str, slug: str = "", timeout: int = TIMEOUT_SECS) -> dict:
    """ONE contract — engine-rendered markdown + the engine's status.

    ONE engine call (`run status` with `include_markdown: true`) answers both
    `contract` and `markdown`; no `.md` file exists (or is read) under
    `.riel/runs/`. `timeout` bounds that call and the rendered text is capped
    at `MAX_RUN_CHARS`. A worktree without that contract's `.json` is the
    normal `present: False`; an engine refusal (`ok: false`) returns the same
    absent structure with the reason in `error`.
    """
    root, error = _resolve(worktree)
    report = _blank(root)
    if error:
        report["error"] = error
        if not root:
            report["worktree"] = ""
        return report
    if not str(slug or "").strip():
        report["error"] = "slug query parameter is required"
        return report
    path, error = _contract_path(root, slug)
    if error:
        report["error"] = error
        return report
    if path is None:
        return report  # no such contract here: the normal absent case

    report["updated"], report["stale_secs"] = _mtime(path)
    name = _clean_slug(slug)
    detail = _engine_status(root, name, timeout=timeout)
    if not detail.get("ok"):
        report["error"] = detail.get("error") or "the engine's status call failed"
        return report

    text = detail.get("markdown")
    text = text if isinstance(text, str) else ""
    if len(text) > MAX_RUN_CHARS:
        text = text[:MAX_RUN_CHARS] + "\n\n<!-- truncated at 256 KiB -->"

    contract = detail.get("contract")
    if not isinstance(contract, dict):
        contract = {key: value for key, value in detail.items()
                    if key not in ("ok", "markdown")}
    report["present"] = True
    report["slug"] = name
    report["markdown"] = text
    report["chars"] = len(text)
    report["status"] = contract
    return report
