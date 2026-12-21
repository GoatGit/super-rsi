#!/usr/bin/env python3
"""Exogenous state machine and four-tier lexicographic gate for Super RSI."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

MODES = ("heal", "perf", "joint", "harden")
DIRECTIONS = ("lower", "higher")
MOVE_TYPES = ("keep", "narrow", "pivot")
REVIEW_STATUSES = ("approved", "rejected", "degraded")
FINDING_SEVERITIES = ("P0", "P1", "P2")
FINDING_STATUSES = ("open", "fixed", "deferred", "wontfix")
SAFE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
NUMBER_RE = re.compile(r"[-+]?(?:\d+\.\d+|\d+\.?|\.\d+)(?:[eE][-+]?\d+)?")
LOG_TAIL_CHARS = 2000

IGNORED_HASH_PARTS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    ".super-rsi",
    "node_modules",
    ".vite",
    ".turbo",
    ".next",
    ".nuxt",
    ".parcel-cache",
    ".svelte-kit",
    "dist",
    "build",
    "out",
    "target",
    ".wrangler",
    ".venv",
    "venv",
}
IGNORED_HASH_SUFFIXES = (".pyc", ".pyo", ".DS_Store", ".tsbuildinfo")

PROXIMAL_SCALE = {
    "keep": 0.02,
    "narrow": 0.02,
    "pivot": 0.12,
}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_safe_name(value: str, label: str) -> str:
    cleaned = value.strip().lower()
    if not SAFE_NAME_RE.fullmatch(cleaned):
        raise SystemExit(
            f"ERROR: invalid {label} '{value}'; use lowercase alphanumeric, '-' or '_', starting with [a-z0-9]"
        )
    return cleaned


def run_git(
    cwd: Path,
    args: list[str],
    *,
    check: bool = True,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        text=True,
        capture_output=True,
        env=merged_env,
        check=False,
    )
    if check and proc.returncode != 0:
        raise SystemExit(f"ERROR: git {' '.join(args)} failed: {(proc.stderr or proc.stdout).strip()}")
    return proc


def _resolve_commit_env(worktree: Path) -> dict[str, str]:
    """Preserve configured git author/committer identity; fall back only if unset."""
    env: dict[str, str] = {}
    cfg_name = run_git(worktree, ["config", "user.name"], check=False).stdout.strip()
    cfg_email = run_git(worktree, ["config", "user.email"], check=False).stdout.strip()
    if not os.environ.get("GIT_AUTHOR_NAME") and not cfg_name:
        env["GIT_AUTHOR_NAME"] = "super-rsi"
    if not os.environ.get("GIT_AUTHOR_EMAIL") and not cfg_email:
        env["GIT_AUTHOR_EMAIL"] = "super-rsi@local"
    if not os.environ.get("GIT_COMMITTER_NAME") and not cfg_name:
        env["GIT_COMMITTER_NAME"] = "super-rsi"
    if not os.environ.get("GIT_COMMITTER_EMAIL") and not cfg_email:
        env["GIT_COMMITTER_EMAIL"] = "super-rsi@local"
    return env


def _ensure_git_info_exclude(repo_root: Path, pattern: str = ".super-rsi/") -> bool:
    """Add pattern to <git-common-dir>/info/exclude without touching user's .gitignore."""
    proc = run_git(repo_root, ["rev-parse", "--git-common-dir"], check=False)
    if proc.returncode != 0 or not proc.stdout.strip():
        return False
    common_dir = Path(proc.stdout.strip())
    if not common_dir.is_absolute():
        common_dir = (repo_root / common_dir).resolve()
    exclude_file = common_dir / "info" / "exclude"
    try:
        exclude_file.parent.mkdir(parents=True, exist_ok=True)
        existing = exclude_file.read_text(encoding="utf-8") if exclude_file.exists() else ""
        lines = [line.strip() for line in existing.splitlines()]
        if pattern in lines or pattern.rstrip("/") in lines:
            return False
        sep = "" if (not existing or existing.endswith("\n")) else "\n"
        exclude_file.write_text(existing + sep + pattern + "\n", encoding="utf-8")
        return True
    except OSError:
        return False


def run_shell_cmd(cwd: Path, cmd: str, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            cmd,
            cwd=str(cwd),
            shell=True,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=124,
            stdout=out,
            stderr=(err + f"\ncommand timed out after {timeout}s").strip(),
        )


def _cmd_tail(proc: subprocess.CompletedProcess[str], limit: int = LOG_TAIL_CHARS) -> str:
    parts: list[str] = []
    if proc.stdout and proc.stdout.strip():
        parts.append(proc.stdout.strip())
    if proc.stderr and proc.stderr.strip():
        parts.append(proc.stderr.strip())
    combined = "\n".join(parts)
    if len(combined) <= limit:
        return combined
    return combined[-limit:]


def _write_cmd_log(log_path: Path, cmd: str, proc: subprocess.CompletedProcess[str]) -> str:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    body = (
        f"$ {cmd}\n"
        f"exit_code={proc.returncode}\n"
        f"--- stdout ---\n{proc.stdout or ''}\n"
        f"--- stderr ---\n{proc.stderr or ''}\n"
    )
    log_path.write_text(body, encoding="utf-8")
    return str(log_path)


def state_path(run_dir: Path) -> Path:
    return run_dir / "state.json"


def load_state(run_dir: Path) -> dict[str, object]:
    path = state_path(run_dir)
    if not path.exists():
        raise SystemExit(f"ERROR: state.json not found in {run_dir}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"ERROR: invalid state.json in {run_dir}")
    return data


def save_state(run_dir: Path, state: dict[str, object]) -> None:
    path = state_path(run_dir)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def resolve_contained_path(base_dir: Path, rel_path: str) -> tuple[str, Path]:
    base = base_dir.resolve()
    target = (base / rel_path).resolve()
    if target != base and base not in target.parents:
        raise SystemExit(f"ERROR: path '{rel_path}' escapes repository root {base}")
    normalized_rel = target.relative_to(base).as_posix()
    return normalized_rel, target


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_path_hashes(worktree: Path, rel_paths: list[str]) -> tuple[dict[str, str], list[str]]:
    hashes: dict[str, str] = {}
    missing: list[str] = []
    root = worktree.resolve()
    for rel in rel_paths:
        norm_rel, target = resolve_contained_path(root, rel)
        if not target.exists():
            missing.append(norm_rel)
            continue
        if target.is_file():
            hashes[norm_rel] = sha256_file(target)
        elif target.is_dir():
            for item in sorted(target.rglob("*")):
                if not item.is_file():
                    continue
                rel_item = item.relative_to(root)
                if any(part in IGNORED_HASH_PARTS for part in rel_item.parts):
                    continue
                if item.name.endswith(IGNORED_HASH_SUFFIXES):
                    continue
                hashes[rel_item.as_posix()] = sha256_file(item)
    return hashes, missing


def verify_immutable_hashes(
    worktree: Path,
    frozen_eval: dict[str, object],
) -> tuple[bool, list[str]]:
    rel_paths = [str(p) for p in frozen_eval.get("immutable_paths", [])]
    expected_hashes = frozen_eval.get("hashes", {})
    if not isinstance(expected_hashes, dict):
        return False, ["frozen_eval.hashes is corrupted"]
    if not rel_paths and not expected_hashes:
        return True, []

    current_hashes, missing = collect_path_hashes(worktree, rel_paths)
    problems: list[str] = []
    for miss in missing:
        problems.append(f"frozen path missing: {miss}")
    for file_rel, expected_sha in sorted(expected_hashes.items()):
        actual_sha = current_hashes.get(str(file_rel))
        if actual_sha is None:
            problems.append(f"frozen file removed: {file_rel}")
        elif actual_sha != expected_sha:
            problems.append(f"frozen file tampered: {file_rel}")
    for file_rel in sorted(current_hashes):
        if file_rel not in expected_hashes:
            problems.append(f"unexpected file added inside frozen path: {file_rel}")
    return (not problems), problems


def parse_metric_value(text: str, metric_regex: str | None = None) -> float:
    if metric_regex:
        matches = list(re.finditer(metric_regex, text, flags=re.MULTILINE))
        if not matches:
            raise ValueError(f"metric regex '{metric_regex}' matched nothing in output")
        match = matches[-1]
        raw = match.group(1) if match.lastindex else match.group(0)
        value = float(raw)
    else:
        matches = NUMBER_RE.findall(text)
        if not matches:
            raise ValueError("no numeric metric value found in benchmark output")
        value = float(matches[-1])
    if not math.isfinite(value):
        raise ValueError(f"non-finite metric value: {value}")
    return value


def summarize_samples(samples: list[float]) -> dict[str, float | int]:
    if not samples:
        return {"count": 0, "median": 0.0, "mean": 0.0, "stdev": 0.0, "cv": 0.0, "p95": 0.0}
    ordered = sorted(samples)
    mean_val = statistics.fmean(ordered)
    med_val = statistics.median(ordered)
    stdev_val = statistics.stdev(ordered) if len(ordered) >= 2 else 0.0
    cv_val = (stdev_val / abs(mean_val)) if abs(mean_val) > 1e-12 else 0.0
    p95_idx = min(len(ordered) - 1, int(math.ceil(0.95 * len(ordered))) - 1)
    return {
        "count": len(ordered),
        "median": round(med_val, 6),
        "mean": round(mean_val, 6),
        "stdev": round(stdev_val, 6),
        "cv": round(cv_val, 6),
        "p95": round(ordered[p95_idx], 6),
        "min": round(ordered[0], 6),
        "max": round(ordered[-1], 6),
    }


def relative_improvement(base_val: float, cand_val: float, direction: str) -> float:
    denom = abs(base_val)
    if denom <= 1e-12:
        if direction == "lower":
            return 1.0 if cand_val < base_val else (-1.0 if cand_val > base_val else 0.0)
        return 1.0 if cand_val > base_val else (-1.0 if cand_val < base_val else 0.0)
    if direction == "lower":
        return (base_val - cand_val) / denom
    return (cand_val - base_val) / denom


def bootstrap_relative_improvement(
    base_samples: list[float],
    cand_samples: list[float],
    direction: str,
    *,
    n_boot: int = 1000,
    seed: int = 42,
) -> dict[str, float]:
    base_med = statistics.median(base_samples)
    cand_med = statistics.median(cand_samples)
    point = relative_improvement(base_med, cand_med, direction)
    rng = random.Random(seed)
    nb, nc = len(base_samples), len(cand_samples)
    nb_mid, nb_odd = nb // 2, bool(nb & 1)
    nc_mid, nc_odd = nc // 2, bool(nc & 1)
    is_lower = direction == "lower"
    choices, sort_fn = rng.choices, sorted
    gains: list[float] = []
    append = gains.append
    for _ in range(max(100, n_boot)):
        b = sort_fn(choices(base_samples, k=nb))
        c = sort_fn(choices(cand_samples, k=nc))
        bm = b[nb_mid] if nb_odd else 0.5 * (b[nb_mid - 1] + b[nb_mid])
        cm = c[nc_mid] if nc_odd else 0.5 * (c[nc_mid - 1] + c[nc_mid])
        denom = abs(bm)
        append(
            relative_improvement(bm, cm, direction)
            if denom <= 1e-12
            else ((bm - cm) / denom if is_lower else (cm - bm) / denom)
        )
    gains.sort()
    lo_idx = max(0, int(0.025 * len(gains)))
    hi_idx = min(len(gains) - 1, int(0.975 * len(gains)))
    return {
        "point_gain": round(point, 6),
        "ci_low": round(gains[lo_idx], 6),
        "ci_high": round(gains[hi_idx], 6),
    }


def compute_proximal_penalty(files_changed: int, loc_changed: int, move_type: str, eta: float) -> dict[str, float]:
    distance = (files_changed / 5.0) + (loc_changed / 200.0)
    scale = PROXIMAL_SCALE.get(move_type, 0.02)
    penalty = scale * (distance ** 2) / (2.0 * max(1e-6, eta))
    return {
        "distance": round(distance, 6),
        "scale": scale,
        "eta": eta,
        "penalty": round(penalty, 6),
    }


def _is_ignored_artifact_path(rel_path: str) -> bool:
    parts = Path(rel_path).parts
    if any(part in IGNORED_HASH_PARTS for part in parts):
        return True
    return rel_path.endswith(IGNORED_HASH_SUFFIXES)


def _is_binary_file(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            chunk = handle.read(8192)
        return b"\x00" in chunk
    except OSError:
        return True


def collect_worktree_diff_stats(worktree: Path) -> dict[str, object]:
    numstat = run_git(worktree, ["diff", "--numstat", "-z", "HEAD"], check=True)
    files_changed: set[str] = set()
    loc_changed = 0
    tokens = numstat.stdout.split("\0")
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        parts = entry.split("\t")
        if len(parts) < 3:
            continue
        added, deleted, filepath = parts[0], parts[1], parts[2]
        if filepath == "" and idx + 1 < len(tokens):
            filepath = tokens[idx + 1]
            idx += 2
        if _is_ignored_artifact_path(filepath):
            continue
        files_changed.add(filepath)
        loc_changed += (int(added) if added.isdigit() else 0) + (int(deleted) if deleted.isdigit() else 0)

    status = run_git(worktree, ["status", "--porcelain", "-z", "--untracked-files=all"], check=True)
    for record in status.stdout.split("\0"):
        if not record.startswith("?? "):
            continue
        rel = record[3:]
        if _is_ignored_artifact_path(rel):
            continue
        files_changed.add(rel)
        target = worktree / rel
        if target.is_file():
            if _is_binary_file(target):
                loc_changed += 1
            else:
                try:
                    loc_changed += len(target.read_text(encoding="utf-8", errors="replace").splitlines())
                except OSError:
                    loc_changed += 1
    return {
        "files_changed": len(files_changed),
        "loc_changed": loc_changed,
        "files": sorted(files_changed),
    }


def run_benchmark_series(
    worktree: Path,
    bench_cmd: str,
    *,
    runs: int,
    warmup: int,
    metric_regex: str | None,
    timeout: int = 300,
) -> tuple[list[float], str | None]:
    for _ in range(max(0, warmup)):
        warm = run_shell_cmd(worktree, bench_cmd, timeout=timeout)
        if warm.returncode != 0:
            return [], f"benchmark warmup failed (exit {warm.returncode}): {_cmd_tail(warm, 500)}"
    samples: list[float] = []
    for idx in range(max(1, runs)):
        proc = run_shell_cmd(worktree, bench_cmd, timeout=timeout)
        if proc.returncode != 0:
            return [], f"benchmark run {idx + 1} failed (exit {proc.returncode}): {_cmd_tail(proc, 500)}"
        try:
            val = parse_metric_value(proc.stdout + "\n" + proc.stderr, metric_regex)
        except ValueError as exc:
            return [], f"benchmark run {idx + 1} metric parse error: {exc}"
        samples.append(val)
    return samples, None


def run_repro_series(
    worktree: Path,
    repro_cmd: str,
    runs: int,
    *,
    timeout: int = 300,
    log_path: Path | None = None,
) -> dict[str, object]:
    passes = 0
    fails = 0
    last_err = ""
    last_proc: subprocess.CompletedProcess[str] | None = None
    for _ in range(max(1, runs)):
        proc = run_shell_cmd(worktree, repro_cmd, timeout=timeout)
        last_proc = proc
        if proc.returncode == 0:
            passes += 1
        else:
            fails += 1
            last_err = _cmd_tail(proc, LOG_TAIL_CHARS)
    total = passes + fails
    res: dict[str, object] = {
        "runs": total,
        "passes": passes,
        "fails": fails,
        "fail_rate": round(fails / total, 6) if total else 0.0,
        "pass_rate": round(passes / total, 6) if total else 0.0,
        "last_failure": last_err,
    }
    if log_path is not None and last_proc is not None:
        res["log"] = _write_cmd_log(log_path, repro_cmd, last_proc)
    return res


def branch_worktree_path(state: dict[str, object], branch: str) -> Path:
    branches = state.get("branches", {})
    if not isinstance(branches, dict) or branch not in branches:
        avail = ", ".join(sorted(branches.keys())) if isinstance(branches, dict) else "none"
        raise SystemExit(f"ERROR: unknown branch '{branch}'; available: {avail}")
    entry = branches[branch]
    if not isinstance(entry, dict) or not entry.get("worktree"):
        raise SystemExit(f"ERROR: branch '{branch}' has no worktree recorded")
    return Path(str(entry["worktree"]))


def _run_setup_hook(worktree: Path, setup_cmd: str | None, timeout: int) -> dict[str, object] | None:
    if not setup_cmd:
        return None
    t0 = time.monotonic()
    proc = run_shell_cmd(worktree, setup_cmd, timeout=timeout)
    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    if proc.returncode != 0:
        raise SystemExit(f"ERROR: --setup-cmd failed (exit {proc.returncode}): {_cmd_tail(proc, 1000)}")
    return {"cmd": setup_cmd, "returncode": proc.returncode, "duration_ms": elapsed_ms}


def cmd_init(args: argparse.Namespace) -> None:
    repo = Path(args.repo).expanduser().resolve()
    if not repo.exists():
        raise SystemExit(f"ERROR: repository does not exist: {repo}")
    top_proc = run_git(repo, ["rev-parse", "--show-toplevel"])
    repo_root = Path(top_proc.stdout.strip()).resolve()
    base_ref = args.base_ref or "HEAD"
    base_sha = run_git(repo_root, ["rev-parse", "--verify", f"{base_ref}^{{commit}}"]).stdout.strip()

    raw_run_id = args.run_id or f"{dt.date.today().isoformat()}-{args.mode}"
    run_id = validate_safe_name(raw_run_id, "run-id")
    if args.run_root:
        run_base = Path(args.run_root).expanduser().resolve()
        run_dir = (run_base / run_id).resolve()
    else:
        run_dir = (repo_root / ".super-rsi" / run_id).resolve()
    if run_dir.exists():
        raise SystemExit(f"ERROR: run directory already exists: {run_dir}")

    # Add .super-rsi/ to local git info/exclude when run_dir lives inside repo_root
    excluded_added = False
    if repo_root in run_dir.parents:
        excluded_added = _ensure_git_info_exclude(repo_root, ".super-rsi/")

    # Warn if primary working tree has uncommitted edits not present in base_sha
    init_warnings: list[str] = []
    dirty_proc = run_git(repo_root, ["status", "--porcelain"], check=False)
    dirty_lines = [
        ln for ln in dirty_proc.stdout.splitlines() if ln.strip() and not ln.strip().endswith(".super-rsi/") and not ln.strip().endswith(".super-rsi")
    ]
    if dirty_lines:
        init_warnings.append(
            f"primary_worktree_dirty: {len(dirty_lines)} uncommitted path(s) in {repo_root} are NOT included in the isolated worktree (branched from {base_sha[:8]})"
        )

    (run_dir / "rounds").mkdir(parents=True, exist_ok=True)
    worktrees_root = run_dir / "worktrees"
    worktrees_root.mkdir(parents=True, exist_ok=True)

    main_wt = worktrees_root / "main"
    git_branch = f"rsi/{run_id}/main"
    run_git(repo_root, ["worktree", "add", "-b", git_branch, str(main_wt), base_sha])

    setup_result = _run_setup_hook(main_wt, args.setup_cmd, timeout=args.timeout)

    if args.min_rounds < 1:
        raise SystemExit("ERROR: --min-rounds must be >= 1")
    if args.max_rounds is not None and args.max_rounds < args.min_rounds:
        raise SystemExit("ERROR: --max-rounds must be >= --min-rounds")

    state: dict[str, object] = {
        "schema_version": 3,
        "run_id": run_id,
        "created_at": utc_now(),
        "repo_root": str(repo_root),
        "base_ref": base_ref,
        "base_sha": base_sha,
        "mode": args.mode,
        "target": args.target,
        "direction": args.direction,
        "metric_name": args.metric_name,
        "target_gain": args.target_gain,
        "min_rounds": args.min_rounds,
        "max_rounds": args.max_rounds,
        "until_saturated": bool(args.until_saturated),
        "eta": args.eta,
        "shrink_factor": args.shrink_factor,
        "max_branches": args.max_branches,
        "max_null_steps": args.max_null_steps,
        "setup_cmd": args.setup_cmd,
        "init_warnings": init_warnings,
        "frozen_eval": {
            "immutable_paths": [],
            "hashes": {},
            "build_cmd": None,
            "test_cmd": None,
            "bench_cmd": None,
            "diff_cmd": None,
            "repro_cmd": None,
            "metric_regex": None,
            "promoted_cuts": [],
        },
        "baseline": None,
        "branches": {
            "main": {
                "git_branch": git_branch,
                "worktree": str(main_wt),
                "head_sha": base_sha,
                "trust_radius": 1.0,
                "consecutive_null_steps": 0,
                "accepted_rounds": 0,
                "best_gain": 0.0,
                "best_step_gain": 0.0,
                "cumulative_gain": 0.0,
                "frontier_bench_samples": None,
                "frontier_bench_stats": None,
                "repro_fixed": False,
                "pending_red_cuts": [],
                "last_gate": None,
            }
        },
        "rounds": {},
        "rejected_history": [],
        "tier_4_review": {
            "status": "pending",
            "reviewer": None,
            "notes": None,
            "branch": None,
            "head_sha": None,
            "updated_at": None,
        },
    }
    save_state(run_dir, state)
    out = {
        "run_dir": str(run_dir),
        "worktree": str(main_wt),
        "base_sha": base_sha,
        "git_info_exclude_updated": excluded_added,
        "setup_result": setup_result,
        "warnings": init_warnings,
    }
    print(json.dumps(out, ensure_ascii=False))


def cmd_freeze_eval(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    main_wt = branch_worktree_path(state, "main")
    frozen = state["frozen_eval"]
    assert isinstance(frozen, dict)

    if args.immutable is not None:
        immutable_paths: list[str] = []
        for raw_path in args.immutable:
            norm_rel, _target = resolve_contained_path(main_wt, raw_path)
            if norm_rel not in immutable_paths:
                immutable_paths.append(norm_rel)
        hashes, missing = collect_path_hashes(main_wt, immutable_paths)
        if missing:
            raise SystemExit(f"ERROR: cannot freeze missing path(s): {', '.join(missing)}")
        frozen["immutable_paths"] = immutable_paths
        frozen["hashes"] = hashes

    if args.build_cmd is not None:
        frozen["build_cmd"] = args.build_cmd
    if args.test_cmd is not None:
        frozen["test_cmd"] = args.test_cmd
    if args.bench_cmd is not None:
        frozen["bench_cmd"] = args.bench_cmd
    if args.diff_cmd is not None:
        frozen["diff_cmd"] = args.diff_cmd
    if args.repro_cmd is not None:
        frozen["repro_cmd"] = args.repro_cmd
    if args.metric_regex is not None:
        frozen["metric_regex"] = args.metric_regex

    save_state(run_dir, state)
    print(
        json.dumps(
            {
                "frozen_file_count": len(frozen.get("hashes", {})),
                "immutable_paths": frozen.get("immutable_paths", []),
                "build_cmd": frozen.get("build_cmd"),
                "test_cmd": frozen.get("test_cmd"),
                "bench_cmd": frozen.get("bench_cmd"),
                "diff_cmd": frozen.get("diff_cmd"),
                "repro_cmd": frozen.get("repro_cmd"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_baseline(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    main_wt = branch_worktree_path(state, "main")
    frozen = state["frozen_eval"]
    assert isinstance(frozen, dict)
    mode = str(state["mode"])
    rounds_dir = run_dir / "rounds"
    rounds_dir.mkdir(parents=True, exist_ok=True)

    baseline_record: dict[str, object] = {"captured_at": utc_now(), "warnings": []}
    warnings: list[str] = []

    build_info: dict[str, object] | None = None
    build_cmd = frozen.get("build_cmd")
    if build_cmd:
        t0 = time.monotonic()
        b_proc = run_shell_cmd(main_wt, str(build_cmd), timeout=args.timeout)
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        b_log = _write_cmd_log(rounds_dir / "00-baseline-build.log", str(build_cmd), b_proc)
        build_info = {
            "returncode": b_proc.returncode,
            "passed": b_proc.returncode == 0,
            "duration_ms": elapsed_ms,
            "log": b_log,
            "tail": _cmd_tail(b_proc, LOG_TAIL_CHARS),
        }
        baseline_record["build"] = build_info
        if b_proc.returncode != 0 and mode in ("perf", "joint"):
            raise SystemExit(f"ERROR: baseline build_cmd failed (exit {b_proc.returncode}); see {b_log}")

    test_info: dict[str, object] | None = None
    test_cmd = frozen.get("test_cmd")
    if test_cmd:
        t0 = time.monotonic()
        t_proc = run_shell_cmd(main_wt, str(test_cmd), timeout=args.timeout)
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        t_log = _write_cmd_log(rounds_dir / "00-baseline-test.log", str(test_cmd), t_proc)
        test_info = {
            "returncode": t_proc.returncode,
            "passed": t_proc.returncode == 0,
            "duration_ms": elapsed_ms,
            "log": t_log,
            "tail": _cmd_tail(t_proc, LOG_TAIL_CHARS),
        }
        baseline_record["test"] = test_info
        if mode == "harden" and not test_info["passed"]:
            warnings.append("harden_baseline_red: frozen test_cmd already fails on baseline; consider --mode heal first")

    repro_stats: dict[str, object] | None = None
    repro_cmd = args.repro_cmd or frozen.get("repro_cmd")
    if repro_cmd:
        frozen["repro_cmd"] = str(repro_cmd)
        repro_stats = run_repro_series(
            main_wt,
            str(repro_cmd),
            args.repro_runs,
            timeout=args.timeout,
            log_path=rounds_dir / "00-baseline-repro.log",
        )
        baseline_record["repro"] = repro_stats
        if float(repro_stats["fail_rate"]) <= 0.0:
            warnings.append("repro_cmd never failed on baseline; confirm the bug actually reproduces before patching")

    has_failing_signal = bool(
        (repro_stats is not None and float(repro_stats["fail_rate"]) > 0.0)
        or (not repro_cmd and test_info is not None and not bool(test_info["passed"]))
        or (not repro_cmd and build_info is not None and not bool(build_info["passed"]))
    )
    baseline_record["has_failing_signal"] = has_failing_signal
    if mode == "heal" and not has_failing_signal:
        warnings.append(
            "baseline_already_green: heal mode observed no failing repro_cmd or failing test_cmd/build_cmd on baseline; "
            "provide a failing --repro-cmd, promote a failing cut (--expect-fail), or use --mode harden"
        )

    bench_cmd = frozen.get("bench_cmd")
    if bench_cmd:
        samples, err = run_benchmark_series(
            main_wt,
            str(bench_cmd),
            runs=args.runs,
            warmup=args.warmup,
            metric_regex=frozen.get("metric_regex") if isinstance(frozen.get("metric_regex"), str) else None,
            timeout=args.timeout,
        )
        if err:
            raise SystemExit(f"ERROR: baseline benchmark failed: {err}")
        stats = summarize_samples(samples)
        baseline_record["bench_samples"] = samples
        baseline_record["bench_stats"] = stats
        # Seed initial rolling frontier on main (and any branch still at 0 accepted rounds)
        branches = state.get("branches", {})
        if isinstance(branches, dict):
            for _b_name, _b_info in branches.items():
                if isinstance(_b_info, dict) and int(_b_info.get("accepted_rounds", 0)) == 0:
                    _b_info["frontier_bench_samples"] = list(samples)
                    _b_info["frontier_bench_stats"] = dict(stats)
        if float(stats["cv"]) > args.max_cv:
            warnings.append(
                f"noisy_baseline: benchmark CV={stats['cv']:.4f} exceeds max_cv={args.max_cv:.4f}; stabilize harness before trusting small gains"
            )
    elif mode in ("perf", "joint"):
        raise SystemExit("ERROR: perf/joint mode requires --bench-cmd configured via freeze-eval before baseline")

    baseline_record["warnings"] = warnings
    state["baseline"] = baseline_record
    save_state(run_dir, state)
    (rounds_dir / "00-baseline.json").write_text(
        json.dumps(baseline_record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(baseline_record, ensure_ascii=False, indent=2))


def cmd_branch(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    branches = state["branches"]
    assert isinstance(branches, dict)
    new_name = validate_safe_name(args.name, "branch")
    if new_name in branches:
        raise SystemExit(f"ERROR: branch '{new_name}' already exists")
    max_branches = int(state.get("max_branches", 3))
    if len(branches) >= max_branches:
        raise SystemExit(f"ERROR: max_branches ({max_branches}) reached; keep Pareto archive bounded")
    source_name = args.from_branch
    if source_name not in branches:
        raise SystemExit(f"ERROR: source branch '{source_name}' does not exist")
    source_info = branches[source_name]
    assert isinstance(source_info, dict)
    source_sha = str(source_info["head_sha"])
    repo_root = Path(str(state["repo_root"]))
    run_id = str(state["run_id"])
    wt_path = run_dir / "worktrees" / new_name
    git_branch = f"rsi/{run_id}/{new_name}"
    run_git(repo_root, ["worktree", "add", "-b", git_branch, str(wt_path), source_sha])

    setup_cmd = None if args.skip_setup else (state.get("setup_cmd") if isinstance(state.get("setup_cmd"), str) else None)
    setup_result = _run_setup_hook(wt_path, setup_cmd, timeout=args.timeout)

    branches[new_name] = {
        "git_branch": git_branch,
        "worktree": str(wt_path),
        "head_sha": source_sha,
        "trust_radius": float(source_info.get("trust_radius", 1.0)),
        "consecutive_null_steps": 0,
        "accepted_rounds": int(source_info.get("accepted_rounds", 0)),
        "best_gain": float(source_info.get("best_gain", 0.0)),
        "best_step_gain": float(source_info.get("best_step_gain", 0.0)),
        "cumulative_gain": float(source_info.get("cumulative_gain", source_info.get("best_gain", 0.0))),
        "frontier_bench_samples": list(source_info["frontier_bench_samples"]) if isinstance(source_info.get("frontier_bench_samples"), list) else None,
        "frontier_bench_stats": dict(source_info["frontier_bench_stats"]) if isinstance(source_info.get("frontier_bench_stats"), dict) else None,
        "repro_fixed": bool(source_info.get("repro_fixed", False)),
        "pending_red_cuts": list(source_info.get("pending_red_cuts", [])),
        "last_gate": None,
    }
    save_state(run_dir, state)
    print(
        json.dumps(
            {"branch": new_name, "worktree": str(wt_path), "from_sha": source_sha, "setup_result": setup_result},
            ensure_ascii=False,
        )
    )


def cmd_propose(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    if args.round < 1:
        raise SystemExit("ERROR: --round must be a positive integer")
    rounds = state.setdefault("rounds", {})
    assert isinstance(rounds, dict)
    existing = rounds.get(str(args.round))
    if isinstance(existing, dict) and existing.get("applied"):
        raise SystemExit(
            f"ERROR: round {args.round} has already been applied; cannot overwrite its proposal. Start round {args.round + 1}."
        )
    if args.pred_gain <= 0.0 or not math.isfinite(args.pred_gain):
        raise SystemExit("ERROR: --pred-gain must be a positive finite number")
    branch = args.branch
    _wt = branch_worktree_path(state, branch)

    alternatives = [item.strip() for item in (args.alternatives or "").split(";") if item.strip()]
    proposal = {
        "round": args.round,
        "branch": branch,
        "created_at": utc_now(),
        "hypothesis": args.hypothesis.strip(),
        "alternatives": alternatives,
        "pred_gain": round(float(args.pred_gain), 6),
        "move_type": args.move_type,
        "max_files": args.max_files,
        "max_loc": args.max_loc,
    }
    proposal_path = run_dir / "rounds" / f"{args.round:02d}-proposal.json"
    proposal_path.write_text(json.dumps(proposal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rounds[str(args.round)] = {"proposal": str(proposal_path), "branch": branch, "gate": None, "applied": False}
    save_state(run_dir, state)
    print(json.dumps(proposal, ensure_ascii=False, indent=2))


def cmd_promote_cut(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    branch_wt = branch_worktree_path(state, args.branch)
    norm_rel, target = resolve_contained_path(branch_wt, args.path)
    if not target.exists() or not target.is_file():
        raise SystemExit(f"ERROR: counterexample file does not exist in branch '{args.branch}': {norm_rel}")

    expect_fail_verified = False
    if args.expect_fail:
        probe = run_shell_cmd(branch_wt, args.cmd, timeout=args.timeout)
        if probe.returncode == 0:
            raise SystemExit(
                f"ERROR: --expect-fail cut '{norm_rel}' already passed on branch '{args.branch}'; "
                f"a separating cut must reproduce a failure before patching"
            )
        expect_fail_verified = True

    content = target.read_bytes()
    file_sha = hashlib.sha256(content).hexdigest()
    branches = state["branches"]
    assert isinstance(branches, dict)
    for b_name, b_info in branches.items():
        if not isinstance(b_info, dict):
            continue
        other_wt = Path(str(b_info["worktree"]))
        if b_name != args.branch:
            dest = other_wt / norm_rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        run_git(other_wt, ["add", "--", norm_rel])
        if run_git(other_wt, ["diff", "--cached", "--quiet", "--", norm_rel], check=False).returncode != 0:
            run_git(
                other_wt,
                ["commit", "--only", "-m", f"super-rsi: promote adversarial cut {norm_rel}", "--", norm_rel],
                env=_resolve_commit_env(other_wt),
            )
            b_info["head_sha"] = run_git(other_wt, ["rev-parse", "HEAD"]).stdout.strip()
        if expect_fail_verified:
            pending = b_info.setdefault("pending_red_cuts", [])
            assert isinstance(pending, list)
            if norm_rel not in pending:
                pending.append(norm_rel)
            b_info["repro_fixed"] = False

    frozen = state["frozen_eval"]
    assert isinstance(frozen, dict)
    imm_paths = frozen.setdefault("immutable_paths", [])
    hashes = frozen.setdefault("hashes", {})
    cuts = frozen.setdefault("promoted_cuts", [])
    assert isinstance(imm_paths, list) and isinstance(hashes, dict) and isinstance(cuts, list)
    if norm_rel not in imm_paths:
        imm_paths.append(norm_rel)
    hashes[norm_rel] = file_sha
    cuts.append(
        {
            "path": norm_rel,
            "cmd": args.cmd,
            "sha256": file_sha,
            "expect_fail_verified": expect_fail_verified,
            "promoted_at": utc_now(),
        }
    )
    save_state(run_dir, state)
    print(
        json.dumps(
            {
                "promoted_cut": norm_rel,
                "cmd": args.cmd,
                "sha256": file_sha,
                "expect_fail_verified": expect_fail_verified,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_verify(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    rounds = state.setdefault("rounds", {})
    assert isinstance(rounds, dict)
    existing_round = rounds.get(str(args.round))
    if isinstance(existing_round, dict) and existing_round.get("applied"):
        raise SystemExit(
            f"ERROR: round {args.round} has already been applied; refusing to overwrite {args.round:02d}-gate.json. "
            f"Start round {args.round + 1} instead."
        )

    proposal_path = run_dir / "rounds" / f"{args.round:02d}-proposal.json"
    if not proposal_path.exists():
        raise SystemExit(f"ERROR: missing proposal for round {args.round}; run 'propose' before 'verify'")
    proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
    branch = args.branch or str(proposal["branch"])
    worktree = branch_worktree_path(state, branch)
    branches = state["branches"]
    assert isinstance(branches, dict)
    b_info = branches[branch]
    assert isinstance(b_info, dict)
    frozen = state["frozen_eval"]
    baseline = state.get("baseline")
    assert isinstance(frozen, dict)
    if not isinstance(baseline, dict):
        raise SystemExit("ERROR: baseline not captured yet; run 'baseline' before 'verify'")

    mode = str(state["mode"])
    direction = str(state["direction"])
    eta = float(state.get("eta", 0.5))
    move_type = str(proposal["move_type"])
    pred_gain = float(proposal["pred_gain"])
    rounds_dir = run_dir / "rounds"
    rprefix = f"{args.round:02d}"

    tier1_errors: list[str] = []
    tier2_errors: list[str] = []
    tier3_errors: list[str] = []

    diff_stats = collect_worktree_diff_stats(worktree)
    files_changed = int(diff_stats["files_changed"])
    loc_changed = int(diff_stats["loc_changed"])

    # Tier 1: Hard constraints F(C)
    if files_changed == 0 and loc_changed == 0:
        tier1_errors.append("empty_diff: no code changes detected in worktree")

    hashes_ok, tamper_problems = verify_immutable_hashes(worktree, frozen)
    if not hashes_ok:
        tier1_errors.extend(f"immutable_eval_tampered: {p}" for p in tamper_problems)

    if move_type != "pivot":
        if files_changed > int(proposal["max_files"]):
            tier1_errors.append(
                f"change_budget_exceeded: files_changed={files_changed} > max_files={proposal['max_files']}"
            )
        if loc_changed > int(proposal["max_loc"]):
            tier1_errors.append(
                f"change_budget_exceeded: loc_changed={loc_changed} > max_loc={proposal['max_loc']}"
            )

    build_cmd = frozen.get("build_cmd")
    build_result: dict[str, object] | None = None
    if build_cmd:
        proc = run_shell_cmd(worktree, str(build_cmd), timeout=args.timeout)
        b_log = _write_cmd_log(rounds_dir / f"{rprefix}-build.log", str(build_cmd), proc)
        build_result = {"returncode": proc.returncode, "log": b_log, "tail": _cmd_tail(proc, LOG_TAIL_CHARS)}
        if proc.returncode != 0:
            tier1_errors.append(f"build_failed: exit {proc.returncode}")

    test_cmd = frozen.get("test_cmd")
    test_result: dict[str, object] | None = None
    if test_cmd:
        proc = run_shell_cmd(worktree, str(test_cmd), timeout=args.timeout)
        t_log = _write_cmd_log(rounds_dir / f"{rprefix}-test.log", str(test_cmd), proc)
        test_result = {"returncode": proc.returncode, "log": t_log, "tail": _cmd_tail(proc, LOG_TAIL_CHARS)}
        if proc.returncode != 0:
            tier1_errors.append(f"test_cmd_failed: exit {proc.returncode}")

    diff_cmd = frozen.get("diff_cmd")
    diff_result: dict[str, object] | None = None
    if diff_cmd:
        proc = run_shell_cmd(worktree, str(diff_cmd), timeout=args.timeout)
        d_log = _write_cmd_log(rounds_dir / f"{rprefix}-diff.log", str(diff_cmd), proc)
        diff_result = {"returncode": proc.returncode, "log": d_log, "tail": _cmd_tail(proc, LOG_TAIL_CHARS)}
        if proc.returncode != 0:
            tier1_errors.append(f"diff_equivalence_failed: exit {proc.returncode}")

    cut_results: list[dict[str, object]] = []
    for idx, cut in enumerate(frozen.get("promoted_cuts", []), start=1):
        if not isinstance(cut, dict) or not cut.get("cmd"):
            continue
        proc = run_shell_cmd(worktree, str(cut["cmd"]), timeout=args.timeout)
        c_log = _write_cmd_log(rounds_dir / f"{rprefix}-cut-{idx:02d}.log", str(cut["cmd"]), proc)
        cut_results.append(
            {
                "path": cut.get("path"),
                "cmd": cut.get("cmd"),
                "returncode": proc.returncode,
                "log": c_log,
                "tail": _cmd_tail(proc, LOG_TAIL_CHARS) if proc.returncode != 0 else "",
            }
        )
        if proc.returncode != 0:
            tier1_errors.append(f"promoted_cut_failed: {cut.get('path')} (exit {proc.returncode})")

    if args.adversarial_cmd:
        proc = run_shell_cmd(worktree, args.adversarial_cmd, timeout=args.timeout)
        a_log = _write_cmd_log(rounds_dir / f"{rprefix}-adversarial.log", args.adversarial_cmd, proc)
        cut_results.append(
            {
                "path": "round_adversarial",
                "cmd": args.adversarial_cmd,
                "returncode": proc.returncode,
                "log": a_log,
                "tail": _cmd_tail(proc, LOG_TAIL_CHARS) if proc.returncode != 0 else "",
            }
        )
        if proc.returncode != 0:
            tier1_errors.append(f"active_separating_cut: adversarial command failed (exit {proc.returncode})")

    tier1_pass = not tier1_errors

    # Tier 2: Trust-region gain ratio rho_t & statistical significance
    repro_eval: dict[str, object] | None = None
    bench_eval: dict[str, object] | None = None
    actual_gain = 0.0
    rho_t = 0.0
    repro_fixed = False
    pending_red_cuts = [str(p) for p in b_info.get("pending_red_cuts", [])] if isinstance(b_info.get("pending_red_cuts"), list) else []

    if tier1_pass:
        heal_gain: float | None = None
        perf_gain: float | None = None

        repro_cmd = frozen.get("repro_cmd")
        if mode in ("heal", "joint", "harden") and repro_cmd:
            repro_eval = run_repro_series(
                worktree,
                str(repro_cmd),
                args.repro_runs,
                timeout=args.timeout,
                log_path=rounds_dir / f"{rprefix}-repro.log",
            )
            base_repro = baseline.get("repro") if isinstance(baseline.get("repro"), dict) else {}
            base_fail_rate = float(base_repro.get("fail_rate", 1.0))
            cand_fail_rate = float(repro_eval["fail_rate"])
            heal_gain = max(0.0, base_fail_rate - cand_fail_rate)
            repro_fixed = cand_fail_rate == 0.0
            if not repro_fixed:
                tier2_errors.append(f"repro_still_failing: {repro_eval['fails']}/{repro_eval['runs']} runs failed")
            elif heal_gain <= 0.0 and not pending_red_cuts:
                tier2_errors.append("no_repro_improvement: baseline repro was not failing")
            elif heal_gain <= 0.0 and pending_red_cuts:
                heal_gain = 1.0
        elif mode == "heal":
            if pending_red_cuts or bool(baseline.get("has_failing_signal")):
                heal_gain = 1.0
                repro_fixed = True
            else:
                tier2_errors.append(
                    "no_failing_baseline: heal mode without --repro-cmd requires a failing baseline test_cmd/build_cmd "
                    "or a promoted failing cut (--expect-fail); use --mode harden for green-baseline adversarial hardening"
                )
        elif mode == "harden":
            if pending_red_cuts:
                heal_gain = 1.0
                repro_fixed = True
            else:
                tier2_errors.append(
                    "no_active_red_cut: harden mode requires promoting a failing adversarial cut via "
                    "'promote-cut --expect-fail' before verifying a fix"
                )

        bench_cmd = frozen.get("bench_cmd")
        perf_cum_gain: float | None = None
        if mode in ("perf", "joint"):
            if not bench_cmd or not isinstance(baseline.get("bench_samples"), list):
                tier2_errors.append("missing_benchmark_baseline: run freeze-eval (--bench-cmd) and baseline first")
            else:
                cand_samples, b_err = run_benchmark_series(
                    worktree,
                    str(bench_cmd),
                    runs=args.runs,
                    warmup=args.warmup,
                    metric_regex=frozen.get("metric_regex") if isinstance(frozen.get("metric_regex"), str) else None,
                    timeout=args.timeout,
                )
                if b_err:
                    tier2_errors.append(f"benchmark_failed: {b_err}")
                else:
                    base_samples = [float(x) for x in baseline["bench_samples"]]
                    raw_frontier = b_info.get("frontier_bench_samples")
                    frontier_samples = (
                        [float(x) for x in raw_frontier]
                        if isinstance(raw_frontier, list) and raw_frontier
                        else base_samples
                    )
                    # Rolling frontier gate: candidate must strictly beat CURRENT branch HEAD frontier
                    step_boot = bootstrap_relative_improvement(
                        frontier_samples,
                        cand_samples,
                        direction,
                        n_boot=args.bootstrap,
                        seed=args.seed,
                    )
                    cum_boot = (
                        step_boot
                        if frontier_samples == base_samples
                        else bootstrap_relative_improvement(
                            base_samples,
                            cand_samples,
                            direction,
                            n_boot=args.bootstrap,
                            seed=args.seed,
                        )
                    )
                    bench_eval = {
                        "samples": cand_samples,
                        "stats": summarize_samples(cand_samples),
                        "frontier_stats": summarize_samples(frontier_samples),
                        "bootstrap": step_boot,
                        "cumulative_bootstrap": cum_boot,
                    }
                    perf_gain = max(0.0, float(step_boot["ci_low"]))
                    perf_cum_gain = max(0.0, float(cum_boot["ci_low"]))
                    if float(step_boot["ci_low"]) < args.min_ci_gain:
                        err_code = (
                            "insufficient_step_ci_gain"
                            if int(b_info.get("accepted_rounds", 0)) > 0
                            else "insufficient_ci_gain"
                        )
                        tier2_errors.append(
                            f"{err_code}: 95% CI lower bound {step_boot['ci_low']:.4f} < min_ci_gain {args.min_ci_gain:.4f}"
                        )

        if mode in ("heal", "harden"):
            actual_gain = heal_gain or 0.0
            cumulative_gain = actual_gain
        elif mode == "perf":
            actual_gain = perf_gain or 0.0
            cumulative_gain = perf_cum_gain if perf_cum_gain is not None else actual_gain
        else:
            actual_gain = perf_gain if perf_gain is not None else (heal_gain or 0.0)
            cumulative_gain = perf_cum_gain if perf_cum_gain is not None else actual_gain

        rho_t = (actual_gain / pred_gain) if pred_gain > 0.0 else 0.0
        if rho_t < args.eta1:
            tier2_errors.append(
                f"trust_region_rejected: rho_t={rho_t:.4f} < eta1={args.eta1:.4f} (actual_gain={actual_gain:.4f}, pred_gain={pred_gain:.4f})"
            )
    else:
        cumulative_gain = 0.0

    tier2_pass = tier1_pass and not tier2_errors

    # Tier 3: Proximal anti-chattering barrier
    prox = compute_proximal_penalty(files_changed, loc_changed, move_type, eta)
    net_proximal_gain = round(actual_gain - float(prox["penalty"]), 6)
    if tier2_pass and (mode in ("perf", "joint") or move_type == "pivot"):
        if net_proximal_gain <= 0.0:
            tier3_errors.append(
                f"proximal_barrier_failed: actual_gain={actual_gain:.4f} <= proximal_penalty={prox['penalty']:.4f} "
                f"(move_type={move_type}, files={files_changed}, loc={loc_changed})"
            )
    tier3_pass = tier2_pass and not tier3_errors

    first_blocking_tier: str | None = None
    if not tier1_pass:
        first_blocking_tier = "tier_1_hard_constraints"
    elif not tier2_pass:
        first_blocking_tier = "tier_2_trust_region"
    elif not tier3_pass:
        first_blocking_tier = "tier_3_proximal_barrier"

    decision = "accept" if first_blocking_tier is None else "null_step_rollback"

    gate_report: dict[str, object] = {
        "round": args.round,
        "branch": branch,
        "verified_at": utc_now(),
        "mode": mode,
        "move_type": move_type,
        "pred_gain": pred_gain,
        "actual_gain": round(actual_gain, 6),
        "step_gain": round(actual_gain, 6),
        "cumulative_gain": round(cumulative_gain, 6),
        "rho_t": round(rho_t, 6),
        "eta1": args.eta1,
        "repro_fixed": repro_fixed,
        "resolved_red_cuts": pending_red_cuts if (decision == "accept" and pending_red_cuts) else [],
        "diff_stats": diff_stats,
        "build_result": build_result,
        "test_result": test_result,
        "diff_result": diff_result,
        "cut_results": cut_results,
        "repro_eval": repro_eval,
        "bench_eval": bench_eval,
        "proximal": {
            **prox,
            "net_proximal_gain": net_proximal_gain,
        },
        "lexicographic_gate": {
            "tier_1_hard_constraints": tier1_pass,
            "tier_2_trust_region": tier2_pass,
            "tier_3_proximal_barrier": tier3_pass,
            "tier_4_independent_review": "pending",
            "first_blocking_tier": first_blocking_tier,
        },
        "errors": {
            "tier_1": tier1_errors,
            "tier_2": tier2_errors,
            "tier_3": tier3_errors,
        },
        "decision": decision,
    }

    gate_path = rounds_dir / f"{rprefix}-gate.json"
    gate_path.write_text(json.dumps(gate_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    round_entry = rounds.setdefault(str(args.round), {})
    assert isinstance(round_entry, dict)
    round_entry["gate"] = str(gate_path)
    round_entry["decision"] = decision
    save_state(run_dir, state)

    if args.json:
        print(json.dumps(gate_report, ensure_ascii=False, indent=2))
    else:
        print(f"Super RSI round {args.round} ({branch}): {decision.upper()}")
        print(
            f"- Tier1={tier1_pass}, Tier2={tier2_pass}, Tier3={tier3_pass} "
            f"(blocking={first_blocking_tier or 'none'})"
        )
        print(
            f"- Gain: pred={pred_gain:.4f}, actual={actual_gain:.4f}, rho_t={rho_t:.4f}, "
            f"prox_penalty={prox['penalty']:.4f}, net={net_proximal_gain:.4f}"
        )
        for err in tier1_errors + tier2_errors + tier3_errors:
            print(f"- error: {err}")

    if decision != "accept":
        raise SystemExit(1)


def cmd_apply_decision(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    rounds = state.setdefault("rounds", {})
    assert isinstance(rounds, dict)
    round_rec = rounds.get(str(args.round))
    if isinstance(round_rec, dict) and round_rec.get("applied"):
        raise SystemExit(f"ERROR: round {args.round} has already been applied")

    gate_path = run_dir / "rounds" / f"{args.round:02d}-gate.json"
    if not gate_path.exists():
        raise SystemExit(f"ERROR: missing gate report for round {args.round}; run 'verify' first")
    gate = json.loads(gate_path.read_text(encoding="utf-8"))
    branch = str(gate["branch"])
    worktree = branch_worktree_path(state, branch)
    branches = state["branches"]
    assert isinstance(branches, dict)
    b_info = branches[branch]
    assert isinstance(b_info, dict)

    decision = str(gate["decision"])
    action_summary: dict[str, object] = {"round": args.round, "branch": branch, "decision": decision}

    if decision == "accept":
        files_to_stage = [
            str(f) for f in gate.get("diff_stats", {}).get("files", []) if not _is_ignored_artifact_path(str(f))
        ]
        if files_to_stage:
            run_git(worktree, ["add", "--", *files_to_stage])
        else:
            run_git(worktree, ["add", "-u"])
        msg = (
            args.commit_msg
            or f"super-rsi(r{args.round:02d}/{branch}): accepted gain={gate['actual_gain']:.4f} rho_t={gate['rho_t']:.2f}"
        )
        run_git(worktree, ["commit", "-m", msg], env=_resolve_commit_env(worktree))
        new_sha = run_git(worktree, ["rev-parse", "HEAD"]).stdout.strip()
        b_info["head_sha"] = new_sha
        b_info["consecutive_null_steps"] = 0
        b_info["accepted_rounds"] = int(b_info.get("accepted_rounds", 0)) + 1
        step_g = float(gate.get("step_gain", gate["actual_gain"]))
        cum_g = float(gate.get("cumulative_gain", gate["actual_gain"]))
        b_info["best_step_gain"] = max(float(b_info.get("best_step_gain", 0.0)), step_g)
        b_info["cumulative_gain"] = max(float(b_info.get("cumulative_gain", 0.0)), cum_g)
        b_info["best_gain"] = max(float(b_info.get("best_gain", 0.0)), cum_g)
        bench_eval = gate.get("bench_eval")
        if isinstance(bench_eval, dict) and isinstance(bench_eval.get("samples"), list):
            b_info["frontier_bench_samples"] = list(bench_eval["samples"])
            if isinstance(bench_eval.get("stats"), dict):
                b_info["frontier_bench_stats"] = dict(bench_eval["stats"])
        if gate.get("repro_fixed"):
            b_info["repro_fixed"] = True
        b_info["pending_red_cuts"] = []
        b_info["last_gate"] = decision
        # Reset Tier 4 review whenever new code is committed so stale approval cannot leak
        state["tier_4_review"] = {
            "status": "pending",
            "reviewer": None,
            "notes": None,
            "branch": branch,
            "head_sha": new_sha,
            "updated_at": utc_now(),
        }
        action_summary["committed_sha"] = new_sha
    else:
        run_git(worktree, ["reset", "--hard", "HEAD"])
        run_git(worktree, ["clean", "-fd", "-e", ".super-rsi"])
        shrink = float(state.get("shrink_factor", 0.6))
        old_radius = float(b_info.get("trust_radius", 1.0))
        new_radius = round(max(0.1, old_radius * shrink), 6)
        b_info["trust_radius"] = new_radius
        b_info["consecutive_null_steps"] = int(b_info.get("consecutive_null_steps", 0)) + 1
        b_info["last_gate"] = decision
        rejected = state.setdefault("rejected_history", [])
        assert isinstance(rejected, list)
        all_errs = (
            list(gate.get("errors", {}).get("tier_1", []))
            + list(gate.get("errors", {}).get("tier_2", []))
            + list(gate.get("errors", {}).get("tier_3", []))
        )
        rejected.append(
            {
                "round": args.round,
                "branch": branch,
                "blocking_tier": gate.get("lexicographic_gate", {}).get("first_blocking_tier"),
                "errors": all_errs,
                "rolled_back_at": utc_now(),
            }
        )
        action_summary["rolled_back_to"] = b_info["head_sha"]
        action_summary["updated_trust_radius"] = new_radius
        action_summary["consecutive_null_steps"] = b_info["consecutive_null_steps"]

    if isinstance(round_rec, dict):
        round_rec["applied"] = True
    save_state(run_dir, state)
    print(json.dumps(action_summary, ensure_ascii=False, indent=2))


def cmd_record_review(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    branch = args.branch
    if not branch:
        exit_info = compute_exit_recommendation(state)
        branch = str(exit_info.get("winning_branch") or "main")
    wt = branch_worktree_path(state, branch)
    head_sha = run_git(wt, ["rev-parse", "HEAD"]).stdout.strip()

    review_record = {
        "status": args.status,
        "reviewer": args.reviewer.strip(),
        "notes": args.notes.strip(),
        "branch": branch,
        "head_sha": head_sha,
        "updated_at": utc_now(),
    }
    state["tier_4_review"] = review_record

    # Reflect Tier 4 review status into the most recent gate file for this branch
    rounds = state.get("rounds", {})
    if isinstance(rounds, dict):
        for r_key in sorted(rounds.keys(), key=lambda x: int(x) if x.isdigit() else 0, reverse=True):
            rec = rounds[r_key]
            if isinstance(rec, dict) and rec.get("branch") == branch and rec.get("gate"):
                g_path = Path(str(rec["gate"]))
                if g_path.exists():
                    g_data = json.loads(g_path.read_text(encoding="utf-8"))
                    if isinstance(g_data, dict) and isinstance(g_data.get("lexicographic_gate"), dict):
                        g_data["lexicographic_gate"]["tier_4_independent_review"] = args.status
                        g_data["tier_4_review"] = review_record
                        g_path.write_text(json.dumps(g_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                break

    save_state(run_dir, state)
    print(json.dumps(review_record, ensure_ascii=False, indent=2))


def compute_exit_recommendation(state: dict[str, object]) -> dict[str, object]:
    branches = state.get("branches", {})
    assert isinstance(branches, dict)
    mode = str(state.get("mode", "perf"))
    max_null = int(state.get("max_null_steps", 3))
    target_gain = state.get("target_gain")
    min_rounds = max(1, int(state.get("min_rounds", 1)))
    raw_max_rounds = state.get("max_rounds")
    max_rounds = int(raw_max_rounds) if raw_max_rounds is not None else None
    until_saturated = bool(state.get("until_saturated", False))

    any_converged = False
    convergence_kind: str | None = None
    winning_branch: str | None = None
    best_gain_overall = -1.0
    all_exhausted = bool(branches)
    any_saturated_winner = False

    for b_name, info in branches.items():
        if not isinstance(info, dict):
            continue
        nulls = int(info.get("consecutive_null_steps", 0))
        if nulls < max_null:
            all_exhausted = False
        gain = float(info.get("cumulative_gain", info.get("best_gain", 0.0)))
        accepted = int(info.get("accepted_rounds", 0))
        repro_fixed = bool(info.get("repro_fixed", False))
        pending_cuts = info.get("pending_red_cuts", [])
        has_pending_cuts = isinstance(pending_cuts, list) and len(pending_cuts) > 0

        if accepted > 0 and gain > best_gain_overall:
            best_gain_overall = gain
            winning_branch = b_name

        meets_min_rounds = accepted >= min_rounds
        is_saturated = nulls >= max_null
        hit_max_rounds = max_rounds is not None and accepted >= max_rounds
        target_ok = target_gain is None or gain >= float(target_gain)
        correctness_ok = (not has_pending_cuts) and (repro_fixed if mode in ("heal", "harden", "joint") else True)

        if accepted > 0 and correctness_ok and hit_max_rounds:
            any_converged = True
            convergence_kind = convergence_kind or "max_rounds_reached"
            continue

        if until_saturated:
            # Keep peeling layers on the rolling frontier until marginal gains saturate
            if accepted > 0 and meets_min_rounds and correctness_ok and target_ok and is_saturated:
                any_converged = True
                convergence_kind = "saturated"
            elif accepted > 0 and correctness_ok and target_ok and is_saturated:
                any_saturated_winner = True
        else:
            if not meets_min_rounds or not correctness_ok:
                continue
            if mode in ("heal", "harden") and accepted > 0:
                any_converged = True
                convergence_kind = convergence_kind or "target_met"
            elif mode == "perf":
                if target_gain is not None and gain >= float(target_gain):
                    any_converged = True
                    convergence_kind = convergence_kind or "target_met"
                elif target_gain is None and accepted > 0 and is_saturated:
                    any_converged = True
                    convergence_kind = "saturated"
            elif mode == "joint" and accepted > 0 and target_ok:
                any_converged = True
                convergence_kind = convergence_kind or "target_met"

    if any_converged:
        exit_state = "final_ready"
        if convergence_kind == "saturated":
            reason = (
                "rolling frontier saturated after verified accepted rounds (no further statistically significant gain); "
                "run Tier 4 independent review before merge"
            )
        elif convergence_kind == "max_rounds_reached":
            reason = (
                f"reached max_rounds ({max_rounds}) on verified branch; run Tier 4 independent review before merge"
            )
        else:
            reason = "target acceptance criteria met on verified branch; run Tier 4 independent review before merge"
    elif all_exhausted and any_saturated_winner:
        exit_state = "final_ready"
        convergence_kind = "saturated"
        reason = (
            "all branches saturated with verified accepted gains; run Tier 4 independent review before merge"
        )
    elif all_exhausted:
        exit_state = "escalate"
        reason = f"all branches reached max_null_steps ({max_null}) without convergence; hand conditional tradeoffs to human owner"
    else:
        exit_state = "continue"
        if until_saturated and winning_branch is not None:
            reason = (
                "until-saturated active: re-profile the new branch HEAD frontier and pursue the next highest-value bottleneck or adversarial cut"
            )
        elif min_rounds > 1 and winning_branch is not None:
            reason = (
                f"min_rounds ({min_rounds}) not yet met; re-profile or attack a new subsystem on the current frontier"
            )
        else:
            reason = "budget and trust-region capacity remain; pursue highest-value bottleneck or coupled joint block"

    return {
        "exit": exit_state,
        "convergence_kind": convergence_kind,
        "reason": reason,
        "winning_branch": winning_branch,
        "best_gain": round(max(0.0, best_gain_overall), 6),
    }


def cmd_status(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    exit_info = compute_exit_recommendation(state)
    frozen = state.get("frozen_eval", {})
    assert isinstance(frozen, dict)
    tier4 = state.get("tier_4_review", {"status": "pending"})
    payload = {
        "run_id": state["run_id"],
        "mode": state["mode"],
        "target": state["target"],
        "base_sha": state["base_sha"],
        "frozen_file_count": len(frozen.get("hashes", {})),
        "promoted_cuts_count": len(frozen.get("promoted_cuts", [])),
        "branches": state["branches"],
        "rejected_count": len(state.get("rejected_history", [])),
        "tier_4_review": tier4,
        "three_exit": exit_info,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Super RSI status: {state['run_id']} ({state['mode']})")
        print(f"- Exit recommendation: {exit_info['exit']} ({exit_info['reason']})")
        print(
            f"- Frozen files: {payload['frozen_file_count']}, Promoted cuts: {payload['promoted_cuts_count']}, "
            f"Rejections: {payload['rejected_count']}, Tier4: {tier4.get('status', 'pending') if isinstance(tier4, dict) else 'pending'}"
        )
        for b_name, info in state["branches"].items():  # type: ignore[union-attr]
            pending_n = len(info.get("pending_red_cuts", [])) if isinstance(info.get("pending_red_cuts"), list) else 0
            print(
                f"- Branch {b_name}: accepted={info['accepted_rounds']}, best_gain={info['best_gain']}, "
                f"null_steps={info['consecutive_null_steps']}, trust_radius={info['trust_radius']}, pending_red_cuts={pending_n}"
            )


def cmd_report(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    exit_info = compute_exit_recommendation(state)
    branch = args.branch or str(exit_info.get("winning_branch") or "main")
    branches = state["branches"]
    assert isinstance(branches, dict)
    b_info = branches[branch]
    assert isinstance(b_info, dict)
    repo_root = Path(str(state["repo_root"]))
    base_sha = str(state["base_sha"])
    head_sha = str(b_info["head_sha"])

    # Primary repository drift detection
    primary_head = run_git(repo_root, ["rev-parse", "HEAD"], check=False).stdout.strip()
    primary_branch = run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"], check=False).stdout.strip()
    drift_commits = 0
    if primary_head and primary_head != base_sha:
        cnt = run_git(repo_root, ["rev-list", "--count", f"{base_sha}..{primary_head}"], check=False).stdout.strip()
        drift_commits = int(cnt) if cnt.isdigit() else 0
    dirty_proc = run_git(repo_root, ["status", "--porcelain"], check=False)
    dirty_count = len(
        [ln for ln in dirty_proc.stdout.splitlines() if ln.strip() and not ln.strip().endswith(".super-rsi/") and not ln.strip().endswith(".super-rsi")]
    )

    wt = Path(str(b_info["worktree"]))
    commits: list[str] = []
    diffstat = ""
    if wt.exists():
        log_proc = run_git(wt, ["log", "--oneline", f"{base_sha}..{head_sha}"], check=False)
        commits = [ln for ln in log_proc.stdout.splitlines() if ln.strip()]
        diffstat = run_git(wt, ["diff", "--stat", f"{base_sha}..{head_sha}"], check=False).stdout.strip()

    tier4 = state.get("tier_4_review", {"status": "pending"})
    t4_status = str(tier4.get("status", "pending")) if isinstance(tier4, dict) else "pending"
    t4_head_matches = isinstance(tier4, dict) and tier4.get("head_sha") == head_sha

    merge_blockers: list[str] = []
    if exit_info["exit"] != "final_ready":
        merge_blockers.append(f"exit_not_final_ready: current exit={exit_info['exit']}")
    if t4_status != "approved" or not t4_head_matches:
        merge_blockers.append(
            f"tier_4_review_incomplete: status={t4_status}, reviewed_head_matches={t4_head_matches}; "
            f"run independent review (or obtain explicit human sign-off if degraded) before merging"
        )
    if drift_commits > 0:
        merge_blockers.append(
            f"primary_branch_drifted: {primary_branch} advanced {drift_commits} commit(s) past base_sha ({base_sha[:8]} -> {primary_head[:8]}); rebase and re-verify before merge"
        )

    frozen = state.get("frozen_eval", {})
    assert isinstance(frozen, dict)

    # Locate latest accepted gate report for this branch to enrich metrics
    latest_accepted_gate: dict[str, object] | None = None
    rounds = state.get("rounds", {})
    if isinstance(rounds, dict):
        for r_key in sorted(rounds.keys(), key=lambda x: int(x) if x.isdigit() else 0, reverse=True):
            rec = rounds[r_key]
            if isinstance(rec, dict) and rec.get("branch") == branch and rec.get("decision") == "accept" and rec.get("gate"):
                g_path = Path(str(rec["gate"]))
                if g_path.exists():
                    latest_accepted_gate = json.loads(g_path.read_text(encoding="utf-8"))
                break

    report_data = {
        "run_id": state["run_id"],
        "mode": state["mode"],
        "target": state["target"],
        "branch": branch,
        "git_branch": b_info["git_branch"],
        "base_sha": base_sha,
        "head_sha": head_sha,
        "commits": commits,
        "diffstat": diffstat,
        "three_exit": exit_info,
        "baseline": state.get("baseline"),
        "latest_accepted_gate": latest_accepted_gate,
        "promoted_cuts": frozen.get("promoted_cuts", []),
        "rejected_history": state.get("rejected_history", []),
        "tier_4_review": tier4,
        "primary_repo_status": {
            "branch": primary_branch,
            "head_sha": primary_head,
            "drifted_from_base": primary_head != base_sha,
            "commits_ahead_of_base": drift_commits,
            "dirty_files_count": dirty_count,
        },
        "merge_blockers": merge_blockers,
        "ready_for_human_merge_approval": not merge_blockers,
    }

    if args.json:
        print(json.dumps(report_data, ensure_ascii=False, indent=2))
        return

    if args.pr_markdown:
        print(_render_pr_markdown(state, report_data))
        return

    print(f"# Super RSI Evidence Packet: {state['run_id']} ({state['mode']})")
    print(f"- Target: {state['target']}")
    print(f"- Winning branch: `{b_info['git_branch']}` (`{base_sha[:8]}..{head_sha[:8]}`, {len(commits)} commit(s))")
    print(f"- Exit state: `{exit_info['exit']}` (best_gain={exit_info['best_gain']})")
    print(f"- Tier 4 review: `{t4_status}` (matches HEAD: {t4_head_matches})")
    print(
        f"- Primary repo `{primary_branch}`: `{primary_head[:8]}` "
        f"(drifted={primary_head != base_sha}, ahead={drift_commits}, dirty_files={dirty_count})"
    )
    print(f"- Promoted cuts: {len(report_data['promoted_cuts'])}, Rollbacks: {len(report_data['rejected_history'])}")
    if commits:
        print("\n## Commits")
        for line in commits:
            print(f"- {line}")
    if diffstat:
        print(f"\n## Diffstat\n```\n{diffstat}\n```")
    if merge_blockers:
        print("\n## Merge Blockers / Warnings")
        for b in merge_blockers:
            print(f"- [!] {b}")
    else:
        print("\nReady for human merge confirmation.")


def _render_pr_markdown(state: dict[str, object], report_data: dict[str, object]) -> str:
    exit_info = report_data["three_exit"]
    assert isinstance(exit_info, dict)
    tier4 = report_data["tier_4_review"]
    t4_status = str(tier4.get("status", "pending")) if isinstance(tier4, dict) else "pending"
    t4_reviewer = str(tier4.get("reviewer") or "—") if isinstance(tier4, dict) else "—"
    baseline = report_data.get("baseline") if isinstance(report_data.get("baseline"), dict) else {}
    gate = report_data.get("latest_accepted_gate") if isinstance(report_data.get("latest_accepted_gate"), dict) else {}
    cuts = report_data.get("promoted_cuts", [])
    rejected = report_data.get("rejected_history", [])
    blockers = report_data.get("merge_blockers", [])
    metric_name = str(state.get("metric_name") or "metric")

    lines: list[str] = [
        f"### Verification Evidence (`{report_data['run_id']}` · `{report_data['mode']}`)",
        "",
        f"**Target**: {report_data['target']}",
        "",
        "| Gate / Metric | Baseline | Final (Accepted) | Status |",
        "| --- | --- | --- | --- |",
    ]

    # Tier 1 summary
    t1_ok = bool(gate.get("lexicographic_gate", {}).get("tier_1_hard_constraints")) if isinstance(gate.get("lexicographic_gate"), dict) else False
    lines.append(
        f"| **Tier 1 — Hard Constraints `F(C)`** | Frozen SHA-256 locked | "
        f"{len(cuts)} promoted cut(s), diff `{gate.get('diff_stats', {}).get('files_changed', 0) if isinstance(gate.get('diff_stats'), dict) else 0}` file(s) / `{gate.get('diff_stats', {}).get('loc_changed', 0) if isinstance(gate.get('diff_stats'), dict) else 0}` LOC | "
        f"{'PASS' if t1_ok else 'PENDING'} |"
    )

    # Repro row if present
    base_repro = baseline.get("repro") if isinstance(baseline.get("repro"), dict) else None
    cand_repro = gate.get("repro_eval") if isinstance(gate.get("repro_eval"), dict) else None
    if base_repro or cand_repro:
        b_txt = f"{base_repro.get('passes', 0)}/{base_repro.get('runs', 0)} pass (`fail_rate={base_repro.get('fail_rate', 0)}`)" if base_repro else "—"
        c_txt = f"{cand_repro.get('passes', 0)}/{cand_repro.get('runs', 0)} pass (`fail_rate={cand_repro.get('fail_rate', 0)}`)" if cand_repro else "—"
        lines.append(f"| **Repro Determinism** | {b_txt} | {c_txt} | {'PASS' if gate.get('repro_fixed') else 'CHECK'} |")

    # Benchmark row if present (show cumulative 95% CI vs Round 0 baseline + latest step gain)
    base_bench = baseline.get("bench_stats") if isinstance(baseline.get("bench_stats"), dict) else None
    cand_bench = gate.get("bench_eval") if isinstance(gate.get("bench_eval"), dict) else None
    if base_bench and cand_bench:
        c_stats = cand_bench.get("stats", {}) if isinstance(cand_bench.get("stats"), dict) else {}
        cum_boot = cand_bench.get("cumulative_bootstrap") if isinstance(cand_bench.get("cumulative_bootstrap"), dict) else cand_bench.get("bootstrap", {})
        ci_lo = float(cum_boot.get("ci_low", 0.0)) * 100.0
        ci_hi = float(cum_boot.get("ci_high", 0.0)) * 100.0
        lines.append(
            f"| **Benchmark (`{metric_name}`)** | median `{base_bench.get('median')}` (CV `{float(base_bench.get('cv', 0.0))*100:.2f}%`) | "
            f"median `{c_stats.get('median')}` (CV `{float(c_stats.get('cv', 0.0))*100:.2f}%`) | "
            f"95% CI `[{ci_lo:.2f}%, {ci_hi:.2f}%]` |"
        )

    # Trust-region & proximal row
    if gate:
        prox = gate.get("proximal", {}) if isinstance(gate.get("proximal"), dict) else {}
        step_g = gate.get("step_gain", gate.get("actual_gain"))
        cum_g = gate.get("cumulative_gain", gate.get("actual_gain"))
        lines.append(
            f"| **Tier 2–3 — Trust-Region & Proximal** | `pred_gain={gate.get('pred_gain')}` | "
            f"`step_gain={step_g}`, `cum_gain={cum_g}`, `rho_t={gate.get('rho_t')}`, `net_gain={prox.get('net_proximal_gain')}` | "
            f"{'PASS' if gate.get('decision') == 'accept' else 'REJECT'} |"
        )

    lines.append(
        f"| **Tier 4 — Independent Review** | — | reviewer: `{t4_reviewer}` | `{t4_status}` |"
    )
    conv_tag = f" ({exit_info['convergence_kind']})" if exit_info.get("convergence_kind") else ""
    branch_info = state.get("branches", {}).get(str(report_data["branch"]), {}) if isinstance(state.get("branches"), dict) else {}
    accepted_n = int(branch_info.get("accepted_rounds", 0)) if isinstance(branch_info, dict) else 0
    lines.append(
        f"| **Accepted Rounds / Rollbacks / Exit** | — | `{accepted_n}` accepted, `{len(rejected)}` rollback(s) | `{exit_info['exit']}`{conv_tag} |"
    )

    if cuts:
        lines.extend(["", "**Promoted Adversarial Cuts (`F(C)`)**:"])
        for cut in cuts:
            if isinstance(cut, dict):
                lines.append(f"- `{cut.get('path')}` (`sha256:{str(cut.get('sha256', ''))[:12]}`)")

    if blockers:
        lines.extend(["", "> [!WARNING]", "> Merge blockers detected:"])
        for b in blockers:
            lines.append(f"> - {b}")

    lines.extend(
        [
            "",
            f"<sub>Branch `{report_data['git_branch']}` (`{str(report_data['base_sha'])[:8]}..{str(report_data['head_sha'])[:8]}`) · "
            "Verified with [Super RSI](https://github.com/GoatGit/super-rsi)</sub>",
        ]
    )
    return "\n".join(lines)


def _detect_repo_stack(repo_root: Path) -> dict[str, object]:
    stack: list[str] = []
    suggested_immutable: list[str] = []
    suggested_setup: str | None = None
    suggested_build: str | None = None
    suggested_test: str | None = None
    is_monorepo = False

    if (repo_root / "pnpm-workspace.yaml").exists():
        stack.append("pnpm-monorepo")
        is_monorepo = True
        suggested_setup = "pnpm install --frozen-lockfile --prefer-offline"
        suggested_build = "pnpm -r build"
        suggested_test = "pnpm test"
    elif (repo_root / "package.json").exists():
        stack.append("node")
        if (repo_root / "pnpm-lock.yaml").exists():
            suggested_setup = "pnpm install --frozen-lockfile --prefer-offline"
            suggested_test = "pnpm test"
        elif (repo_root / "yarn.lock").exists():
            suggested_setup = "yarn install --frozen-lockfile"
            suggested_test = "yarn test"
        else:
            suggested_setup = "npm ci"
            suggested_test = "npm test"
    if (repo_root / "pyproject.toml").exists() or (repo_root / "pytest.ini").exists() or (repo_root / "requirements.txt").exists():
        stack.append("python")
        suggested_test = suggested_test or ("pytest -q" if (repo_root / "pytest.ini").exists() else "python3 -m unittest discover -s tests -v")
    if (repo_root / "Cargo.toml").exists():
        stack.append("rust")
        suggested_build = suggested_build or "cargo check --tests"
        suggested_test = suggested_test or "cargo test"
    if (repo_root / "go.mod").exists():
        stack.append("go")
        suggested_test = suggested_test or "go test ./..."

    for candidate in ("tests", "test", "bench", "benchmarks"):
        if (repo_root / candidate).exists():
            suggested_immutable.append(candidate)

    return {
        "detected_stacks": stack or ["generic"],
        "is_monorepo": is_monorepo,
        "suggested_immutable": suggested_immutable,
        "suggested_setup_cmd": suggested_setup,
        "suggested_build_cmd": suggested_build,
        "suggested_test_cmd": suggested_test,
    }


def cmd_doctor(args: argparse.Namespace) -> None:
    repo = Path(args.repo).expanduser().resolve()
    if not repo.exists():
        raise SystemExit(f"ERROR: repository does not exist: {repo}")
    top_proc = run_git(repo, ["rev-parse", "--show-toplevel"], check=False)
    if top_proc.returncode != 0:
        raise SystemExit(f"ERROR: not a git repository: {repo}")
    repo_root = Path(top_proc.stdout.strip()).resolve()

    git_ver_raw = run_git(repo_root, ["--version"], check=False).stdout.strip()
    ver_nums = [int(x) for x in re.findall(r"\d+", git_ver_raw)[:2]]
    git_ok = len(ver_nums) >= 2 and (ver_nums[0], ver_nums[1]) >= (2, 15)
    py_ok = sys.version_info >= (3, 9)

    head_sha = run_git(repo_root, ["rev-parse", "HEAD"], check=False).stdout.strip()
    branch_name = run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"], check=False).stdout.strip()
    dirty_proc = run_git(repo_root, ["status", "--porcelain"], check=False)
    dirty_files = [
        ln for ln in dirty_proc.stdout.splitlines() if ln.strip() and not ln.strip().endswith(".super-rsi/") and not ln.strip().endswith(".super-rsi")
    ]
    wt_proc = run_git(repo_root, ["worktree", "list", "--porcelain"], check=False)
    wt_count = sum(1 for ln in wt_proc.stdout.splitlines() if ln.startswith("worktree "))
    prunable_count = sum(1 for ln in wt_proc.stdout.splitlines() if ln.startswith("prunable"))

    stack_info = _detect_repo_stack(repo_root)
    warnings: list[str] = []
    if not git_ok:
        warnings.append(f"git_version_too_old: {git_ver_raw} (requires >= 2.15 for worktree)")
    if not head_sha:
        warnings.append("no_commits: repository must have at least one commit before creating isolated worktrees")
    if dirty_files:
        warnings.append(f"primary_worktree_dirty: {len(dirty_files)} uncommitted path(s) will NOT be copied into isolated worktrees")
    if prunable_count > 0:
        warnings.append(f"prunable_worktrees: {prunable_count} stale worktree(s) detected; consider 'git worktree prune'")
    if stack_info["is_monorepo"]:
        warnings.append("large_monorepo_tip: pass --run-root ~/.cache/super-rsi/<repo> so heavy node_modules worktrees live outside repo scanners")

    run_root_hint = f" --run-root ~/.cache/super-rsi/{repo_root.name}" if stack_info["is_monorepo"] else ""
    setup_hint = f' --setup-cmd "{stack_info["suggested_setup_cmd"]}"' if stack_info["suggested_setup_cmd"] else ""
    build_hint = f' --build-cmd "{stack_info["suggested_build_cmd"]}"' if stack_info["suggested_build_cmd"] else ""
    imm_hint = " ".join(stack_info["suggested_immutable"]) if stack_info["suggested_immutable"] else "<tests-path>"
    test_hint = str(stack_info["suggested_test_cmd"] or "<test-cmd>")
    recommended_cmds = [
        f'python3 scripts/rsi_loop.py init "{repo_root}" --mode harden --target "Describe verified goal"{run_root_hint}{setup_hint}',
        f'python3 scripts/rsi_loop.py freeze-eval <run-dir> --immutable {imm_hint}{build_hint} --test-cmd "{test_hint}"',
        "python3 scripts/rsi_loop.py baseline <run-dir>",
    ]

    payload = {
        "repo_root": str(repo_root),
        "ready": bool(git_ok and py_ok and head_sha),
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "git_version": git_ver_raw,
        "branch": branch_name,
        "head_sha": head_sha,
        "dirty_files_count": len(dirty_files),
        "worktree_count": wt_count,
        "prunable_worktrees": prunable_count,
        "stack": stack_info,
        "warnings": warnings,
        "recommended_commands": recommended_cmds,
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    print(f"Super RSI Doctor: {repo_root.name}")
    print(f"- Ready: {'YES' if payload['ready'] else 'NO'} (Python {payload['python_version']}, {git_ver_raw})")
    print(f"- Branch: {branch_name} @ {head_sha[:8] if head_sha else 'NONE'} (dirty files: {len(dirty_files)}, worktrees: {wt_count}, prunable: {prunable_count})")
    print(f"- Detected stack: {', '.join(stack_info['detected_stacks'])}")
    if warnings:
        print("- Warnings:")
        for w in warnings:
            print(f"  - {w}")
    print("- Recommended starter commands:")
    for cmd in recommended_cmds:
        print(f"  {cmd}")


def cmd_cleanup(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    repo_root = Path(str(state["repo_root"]))
    branches = state.get("branches", {})
    assert isinstance(branches, dict)

    removed_worktrees: list[str] = []
    deleted_branches: list[str] = []
    kept_branches: list[str] = []

    for b_name, info in branches.items():
        if not isinstance(info, dict):
            continue
        wt = Path(str(info["worktree"]))
        git_branch = str(info["git_branch"])
        if wt.exists():
            run_git(repo_root, ["worktree", "remove", "--force", str(wt)], check=False)
            if wt.exists():
                shutil.rmtree(wt, ignore_errors=True)
            removed_worktrees.append(str(wt))
        if args.keep_branch and b_name == args.keep_branch:
            kept_branches.append(git_branch)
        else:
            del_proc = run_git(repo_root, ["branch", "-D", git_branch], check=False)
            if del_proc.returncode == 0:
                deleted_branches.append(git_branch)

    run_git(repo_root, ["worktree", "prune"], check=False)

    if args.keep_logs:
        wt_root = run_dir / "worktrees"
        if wt_root.exists():
            shutil.rmtree(wt_root, ignore_errors=True)
    else:
        shutil.rmtree(run_dir, ignore_errors=True)
        parent = run_dir.parent
        if parent.name == ".super-rsi" and parent.exists():
            try:
                parent.rmdir()
            except OSError:
                pass

    print(
        json.dumps(
            {
                "run_id": state["run_id"],
                "removed_worktrees": removed_worktrees,
                "deleted_branches": deleted_branches,
                "kept_branches": kept_branches,
                "logs_retained": bool(args.keep_logs),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def _extract_git_archive(repo_root: Path, commit_sha: str, dest_dir: Path) -> None:
    proc = subprocess.run(
        ["git", "archive", "--format=tar", commit_sha],
        cwd=str(repo_root),
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise SystemExit(f"ERROR: git archive {commit_sha} failed: {err}")
    dest_resolved = dest_dir.resolve()
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as tf:
        for member in tf.getmembers():
            target = (dest_resolved / member.name).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                raise SystemExit(f"ERROR: archive entry escapes destination: {member.name}")
        if hasattr(tarfile, "tar_filter"):
            tf.extractall(dest_resolved, filter="tar")
        else:
            tf.extractall(dest_resolved)


def cmd_preflight(args: argparse.Namespace) -> None:
    repo = Path(args.repo).expanduser().resolve()
    if not repo.exists():
        raise SystemExit(f"ERROR: repository does not exist: {repo}")
    top_proc = run_git(repo, ["rev-parse", "--show-toplevel"])
    repo_root = Path(top_proc.stdout.strip()).resolve()
    ref = args.ref or "HEAD"
    commit_sha = run_git(repo_root, ["rev-parse", "--verify", f"{ref}^{{commit}}"]).stdout.strip()

    dirty_proc = run_git(repo_root, ["status", "--porcelain", "-z"], check=False)
    modified_files: list[str] = []
    untracked_files: list[str] = []
    for rec in dirty_proc.stdout.split("\0"):
        if not rec or len(rec) < 4:
            continue
        code = rec[:2]
        rel = rec[3:]
        if _is_ignored_artifact_path(rel) or rel.rstrip("/") == ".super-rsi":
            continue
        if code == "??":
            untracked_files.append(rel)
        else:
            modified_files.append(rel)

    errors: list[str] = []
    warnings: list[str] = []
    if modified_files or untracked_files:
        msg = (
            f"primary_worktree_dirty: {len(modified_files)} modified and {len(untracked_files)} untracked path(s) "
            f"are excluded from clean git archive ({commit_sha[:8]})"
        )
        if args.fail_on_dirty:
            errors.append(msg)
        else:
            warnings.append(msg)

    missing_paths: list[str] = []
    setup_result: dict[str, object] | None = None
    command_results: list[dict[str, object]] = []

    with tempfile.TemporaryDirectory(prefix="super-rsi-preflight-") as tmp:
        clean_dir = Path(tmp) / "tree"
        clean_dir.mkdir(parents=True, exist_ok=True)
        _extract_git_archive(repo_root, commit_sha, clean_dir)

        for req_path in args.require_path or []:
            norm_rel, target = resolve_contained_path(clean_dir, req_path)
            if not target.exists():
                missing_paths.append(norm_rel)
                errors.append(f"missing_required_path: '{norm_rel}' is not committed in {ref} ({commit_sha[:8]})")

        if args.setup_cmd and not missing_paths:
            t0 = time.monotonic()
            s_proc = run_shell_cmd(clean_dir, args.setup_cmd, timeout=args.timeout)
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            setup_result = {
                "cmd": args.setup_cmd,
                "returncode": s_proc.returncode,
                "duration_ms": elapsed_ms,
                "tail": _cmd_tail(s_proc, LOG_TAIL_CHARS) if s_proc.returncode != 0 else "",
            }
            if s_proc.returncode != 0:
                errors.append(f"setup_cmd_failed: exit {s_proc.returncode}")

        if not (setup_result and setup_result["returncode"] != 0):
            for cmd in args.cmd or []:
                t0 = time.monotonic()
                proc = run_shell_cmd(clean_dir, cmd, timeout=args.timeout)
                elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
                command_results.append(
                    {
                        "cmd": cmd,
                        "returncode": proc.returncode,
                        "duration_ms": elapsed_ms,
                        "tail": _cmd_tail(proc, LOG_TAIL_CHARS) if proc.returncode != 0 else "",
                    }
                )
                if proc.returncode != 0:
                    errors.append(f"preflight_cmd_failed: '{cmd}' exited {proc.returncode}")

    passed = not errors
    payload: dict[str, object] = {
        "repo_root": str(repo_root),
        "ref": ref,
        "commit_sha": commit_sha,
        "passed": passed,
        "modified_files": modified_files,
        "untracked_files": untracked_files,
        "missing_required_paths": missing_paths,
        "setup_result": setup_result,
        "command_results": command_results,
        "warnings": warnings,
        "errors": errors,
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Super RSI Preflight ({repo_root.name} @ {ref} {commit_sha[:8]}): {'PASS' if passed else 'FAIL'}")
        for w in warnings:
            print(f"- warning: {w}")
        if missing_paths:
            print(f"- missing committed paths: {', '.join(missing_paths)}")
        for cr in command_results:
            st = "OK" if cr["returncode"] == 0 else f"FAIL (exit {cr['returncode']})"
            print(f"- cmd [{st}] ({cr['duration_ms']} ms): {cr['cmd']}")
        for e in errors:
            print(f"- error: {e}")

    if not passed:
        raise SystemExit(1)


def _resolve_ledger_paths(repo_arg: str, custom_ledger: str | None) -> tuple[Path, Path, Path]:
    repo = Path(repo_arg).expanduser().resolve()
    if not repo.exists():
        raise SystemExit(f"ERROR: repository does not exist: {repo}")
    top_proc = run_git(repo, ["rev-parse", "--show-toplevel"])
    repo_root = Path(top_proc.stdout.strip()).resolve()
    if custom_ledger:
        json_path = Path(custom_ledger).expanduser().resolve()
    else:
        json_path = (repo_root / ".super-rsi" / "findings.json").resolve()
        _ensure_git_info_exclude(repo_root, ".super-rsi/")
    md_path = json_path.with_suffix(".md")
    return repo_root, json_path, md_path


def _load_ledger(json_path: Path, repo_root: Path) -> dict[str, object]:
    if not json_path.exists():
        return {"schema_version": 1, "repo_root": str(repo_root), "updated_at": utc_now(), "findings": []}
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        raise SystemExit(f"ERROR: corrupted findings ledger: {json_path}")
    return data


def _render_findings_markdown(ledger: dict[str, object]) -> str:
    findings = ledger.get("findings", [])
    assert isinstance(findings, list)
    counts = {st: 0 for st in FINDING_STATUSES}
    for item in findings:
        if isinstance(item, dict):
            st = str(item.get("status", "open"))
            counts[st] = counts.get(st, 0) + 1

    lines = [
        "# Super RSI Findings Ledger",
        "",
        f"- Updated: `{ledger.get('updated_at', '')}`",
        f"- Summary: `open={counts['open']}` · `fixed={counts['fixed']}` · `deferred={counts['deferred']}` · `wontfix={counts['wontfix']}`",
        "",
    ]

    groups = (
        ("Open Findings (Action Required / Next Round Targets)", "open"),
        ("Deferred Findings", "deferred"),
        ("Fixed Findings", "fixed"),
        ("Won't-Fix & Product Decisions (Do Not Re-Flag)", "wontfix"),
    )
    for title, status_key in groups:
        matched = [f for f in findings if isinstance(f, dict) and f.get("status") == status_key]
        lines.append(f"## {title}")
        lines.append("")
        if not matched:
            lines.append("_None._")
            lines.append("")
            continue
        lines.append("| ID | Severity | Subsystem | Summary | Evidence / Rationale | Ref |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for f in matched:
            fid = str(f.get("id", ""))
            sev = str(f.get("severity", ""))
            sub = str(f.get("subsystem", "")).replace("|", "/")
            summ = str(f.get("summary", "")).replace("|", "/")
            ev_parts = []
            if f.get("evidence"):
                ev_parts.append(str(f["evidence"]).replace("|", "/"))
            if f.get("rationale"):
                ev_parts.append(f"Rationale: {str(f['rationale']).replace('|', '/')}")
            ev = " ; ".join(ev_parts) or "—"
            ref = str(f.get("resolved_sha") or f.get("introduced_sha") or "—")[:8]
            lines.append(f"| `{fid}` | **{sev}** | `{sub}` | {summ} | {ev} | `{ref}` |")
        lines.append("")
    return "\n".join(lines)


def _save_ledger(json_path: Path, md_path: Path, ledger: dict[str, object]) -> None:
    ledger["updated_at"] = utc_now()
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(_render_findings_markdown(ledger), encoding="utf-8")


def cmd_finding(args: argparse.Namespace) -> None:
    repo_root, json_path, md_path = _resolve_ledger_paths(args.repo, args.ledger)
    ledger = _load_ledger(json_path, repo_root)
    findings = ledger["findings"]
    assert isinstance(findings, list)

    action = args.finding_action
    if action == "add":
        if args.id:
            fid = args.id.strip()
            if any(isinstance(f, dict) and f.get("id") == fid for f in findings):
                raise SystemExit(f"ERROR: finding id '{fid}' already exists; use 'finding update' instead")
        else:
            existing_nums = []
            for f in findings:
                if isinstance(f, dict):
                    m = re.fullmatch(r"F-(\d+)", str(f.get("id", "")))
                    if m:
                        existing_nums.append(int(m.group(1)))
            fid = f"F-{(max(existing_nums) + 1) if existing_nums else 1:03d}"

        head_sha = args.sha or run_git(repo_root, ["rev-parse", "HEAD"], check=False).stdout.strip()
        record: dict[str, object] = {
            "id": fid,
            "severity": args.severity,
            "status": args.status,
            "subsystem": args.subsystem.strip(),
            "summary": args.summary.strip(),
            "evidence": args.evidence.strip(),
            "rationale": args.rationale.strip(),
            "first_seen_round": args.round,
            "introduced_sha": head_sha or None,
            "resolved_sha": head_sha if args.status == "fixed" else None,
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        findings.append(record)
        _save_ledger(json_path, md_path, ledger)
        print(json.dumps({"finding": record, "ledger_json": str(json_path), "ledger_md": str(md_path)}, ensure_ascii=False, indent=2))
        return

    if action == "update":
        target_rec: dict[str, object] | None = None
        for f in findings:
            if isinstance(f, dict) and f.get("id") == args.id:
                target_rec = f
                break
        if target_rec is None:
            raise SystemExit(f"ERROR: finding id '{args.id}' not found in {json_path}")
        if args.status is not None:
            target_rec["status"] = args.status
        if args.severity is not None:
            target_rec["severity"] = args.severity
        if args.summary is not None:
            target_rec["summary"] = args.summary.strip()
        if args.evidence is not None:
            target_rec["evidence"] = args.evidence.strip()
        if args.rationale is not None:
            target_rec["rationale"] = args.rationale.strip()
        if args.resolved_sha is not None:
            target_rec["resolved_sha"] = args.resolved_sha.strip()
        elif args.status == "fixed" and not target_rec.get("resolved_sha"):
            target_rec["resolved_sha"] = run_git(repo_root, ["rev-parse", "HEAD"], check=False).stdout.strip() or None
        target_rec["updated_at"] = utc_now()
        _save_ledger(json_path, md_path, ledger)
        print(json.dumps({"finding": target_rec, "ledger_json": str(json_path), "ledger_md": str(md_path)}, ensure_ascii=False, indent=2))
        return

    if action == "render":
        _save_ledger(json_path, md_path, ledger)
        print(json.dumps({"ledger_json": str(json_path), "ledger_md": str(md_path), "count": len(findings)}, ensure_ascii=False, indent=2))
        return

    # action == "list"
    filtered = []
    for f in findings:
        if not isinstance(f, dict):
            continue
        if args.status != "all" and f.get("status") != args.status:
            continue
        if args.severity and f.get("severity") != args.severity:
            continue
        if args.subsystem and str(f.get("subsystem", "")).lower() != args.subsystem.strip().lower():
            continue
        filtered.append(f)

    if args.json:
        print(json.dumps({"count": len(filtered), "findings": filtered, "ledger_md": str(md_path)}, ensure_ascii=False, indent=2))
    else:
        print(f"Super RSI Findings ({len(filtered)} matching, ledger={md_path}):")
        if not filtered:
            print("- (none)")
        for f in filtered:
            rat = f" | rationale: {f['rationale']}" if f.get("rationale") else ""
            print(f"- [{f['id']}] ({f['severity']} / {f['status']}) [{f['subsystem']}] {f['summary']}{rat}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="initialize a Super RSI run and isolated git worktree")
    p_init.add_argument("repo")
    p_init.add_argument("--mode", choices=MODES, default="perf")
    p_init.add_argument("--target", required=True)
    p_init.add_argument("--run-id")
    p_init.add_argument("--base-ref", default="HEAD", help="git commit/ref to branch isolated worktree from")
    p_init.add_argument("--run-root", help="optional directory outside repo to store runs and worktrees")
    p_init.add_argument("--setup-cmd", help="optional dependency/bootstrap command run in new worktrees")
    p_init.add_argument("--timeout", type=int, default=300)
    p_init.add_argument("--direction", choices=DIRECTIONS, default="lower")
    p_init.add_argument("--metric-name", default="latency_ms")
    p_init.add_argument("--target-gain", type=float, default=None)
    p_init.add_argument("--min-rounds", type=int, default=1, help="minimum accepted rounds before final_ready")
    p_init.add_argument("--max-rounds", type=int, default=None, help="optional cap on accepted rounds")
    p_init.add_argument(
        "--until-saturated",
        action="store_true",
        help="keep peeling bottlenecks on the rolling frontier until marginal gains saturate (max_null_steps)",
    )
    p_init.add_argument("--eta", type=float, default=0.5)
    p_init.add_argument("--shrink-factor", type=float, default=0.6)
    p_init.add_argument("--max-branches", type=int, default=3)
    p_init.add_argument("--max-null-steps", type=int, default=3)
    p_init.set_defaults(func=cmd_init)

    p_freeze = sub.add_parser("freeze-eval", help="lock immutable evaluation files (SHA-256) and exogenous commands")
    p_freeze.add_argument("run_dir")
    p_freeze.add_argument("--immutable", nargs="*", default=None)
    p_freeze.add_argument("--build-cmd")
    p_freeze.add_argument("--test-cmd")
    p_freeze.add_argument("--bench-cmd")
    p_freeze.add_argument("--diff-cmd")
    p_freeze.add_argument("--repro-cmd")
    p_freeze.add_argument("--metric-regex")
    p_freeze.set_defaults(func=cmd_freeze_eval)

    p_base = sub.add_parser("baseline", help="capture exogenous baseline test, reproduction, and benchmark distribution")
    p_base.add_argument("run_dir")
    p_base.add_argument("--runs", type=int, default=7)
    p_base.add_argument("--warmup", type=int, default=2)
    p_base.add_argument("--max-cv", type=float, default=0.15)
    p_base.add_argument("--repro-cmd")
    p_base.add_argument("--repro-runs", type=int, default=3)
    p_base.add_argument("--timeout", type=int, default=300)
    p_base.set_defaults(func=cmd_baseline)

    p_branch = sub.add_parser("branch", help="create an isolated Pareto archive branch worktree")
    p_branch.add_argument("run_dir")
    p_branch.add_argument("name")
    p_branch.add_argument("--from-branch", default="main")
    p_branch.add_argument("--skip-setup", action="store_true")
    p_branch.add_argument("--timeout", type=int, default=300)
    p_branch.set_defaults(func=cmd_branch)

    p_prop = sub.add_parser("propose", help="pre-register round hypothesis, expected gain, and change budget")
    p_prop.add_argument("run_dir")
    p_prop.add_argument("--round", type=int, required=True)
    p_prop.add_argument("--branch", default="main")
    p_prop.add_argument("--hypothesis", required=True)
    p_prop.add_argument("--pred-gain", type=float, required=True)
    p_prop.add_argument("--move-type", choices=MOVE_TYPES, default="narrow")
    p_prop.add_argument("--max-files", type=int, default=4)
    p_prop.add_argument("--max-loc", type=int, default=150)
    p_prop.add_argument("--alternatives", default="")
    p_prop.set_defaults(func=cmd_propose)

    p_cut = sub.add_parser("promote-cut", help="promote an adversarial counterexample into the frozen hard-constraint set")
    p_cut.add_argument("run_dir")
    p_cut.add_argument("--branch", default="main")
    p_cut.add_argument("--path", required=True)
    p_cut.add_argument("--cmd", required=True)
    p_cut.add_argument("--expect-fail", action="store_true", help="verify the cut fails on current HEAD and queue it for fixing")
    p_cut.add_argument("--timeout", type=int, default=300)
    p_cut.set_defaults(func=cmd_promote_cut)

    p_ver = sub.add_parser("verify", help="run exogenous four-tier lexicographic verification on the branch worktree")
    p_ver.add_argument("run_dir")
    p_ver.add_argument("--round", type=int, required=True)
    p_ver.add_argument("--branch")
    p_ver.add_argument("--runs", type=int, default=7)
    p_ver.add_argument("--warmup", type=int, default=2)
    p_ver.add_argument("--repro-runs", type=int, default=3)
    p_ver.add_argument("--timeout", type=int, default=300)
    p_ver.add_argument("--eta1", type=float, default=0.15)
    p_ver.add_argument("--min-ci-gain", type=float, default=0.03)
    p_ver.add_argument("--bootstrap", type=int, default=1000)
    p_ver.add_argument("--seed", type=int, default=42)
    p_ver.add_argument("--adversarial-cmd")
    p_ver.add_argument("--json", action="store_true")
    p_ver.set_defaults(func=cmd_verify)

    p_apply = sub.add_parser("apply-decision", help="commit an accepted round or execute hard null-step rollback")
    p_apply.add_argument("run_dir")
    p_apply.add_argument("--round", type=int, required=True)
    p_apply.add_argument("--commit-msg")
    p_apply.set_defaults(func=cmd_apply_decision)

    p_rev = sub.add_parser("record-review", help="record Tier 4 independent review status (approved|rejected|degraded)")
    p_rev.add_argument("run_dir")
    p_rev.add_argument("--status", choices=REVIEW_STATUSES, required=True)
    p_rev.add_argument("--reviewer", required=True)
    p_rev.add_argument("--notes", default="")
    p_rev.add_argument("--branch")
    p_rev.set_defaults(func=cmd_record_review)

    p_status = sub.add_parser("status", help="report branch Pareto state and three-exit recommendation")
    p_status.add_argument("run_dir")
    p_status.add_argument("--json", action="store_true")
    p_status.set_defaults(func=cmd_status)

    p_rep = sub.add_parser("report", help="generate merge-readiness evidence packet and primary-branch drift check")
    p_rep.add_argument("run_dir")
    p_rep.add_argument("--branch")
    p_rep.add_argument("--json", action="store_true")
    p_rep.add_argument("--pr-markdown", action="store_true", help="render a ready-to-paste GitHub PR verification table")
    p_rep.set_defaults(func=cmd_report)

    p_doc = sub.add_parser("doctor", help="inspect repository readiness, detect stack, and print recommended Super RSI commands")
    p_doc.add_argument("repo")
    p_doc.add_argument("--json", action="store_true")
    p_doc.set_defaults(func=cmd_doctor)

    p_pre = sub.add_parser("preflight", help="export a clean git archive tree and run build/test/asset release checks")
    p_pre.add_argument("repo")
    p_pre.add_argument("--ref", default="HEAD", help="git ref/commit to export via git archive")
    p_pre.add_argument("--setup-cmd", help="optional dependency install/bootstrap command inside clean archive")
    p_pre.add_argument("--cmd", action="append", default=[], help="verification command to run in clean archive (repeatable)")
    p_pre.add_argument("--require-path", action="append", default=[], help="relative path that must exist in committed archive (repeatable)")
    p_pre.add_argument("--timeout", type=int, default=300)
    p_pre.add_argument("--fail-on-dirty", action="store_true", help="fail if primary working tree has modified or untracked files")
    p_pre.add_argument("--json", action="store_true")
    p_pre.set_defaults(func=cmd_preflight)

    p_find = sub.add_parser("finding", help="manage lightweight cross-round findings ledger (.super-rsi/findings.json & .md)")
    f_sub = p_find.add_subparsers(dest="finding_action", required=True)

    pf_add = f_sub.add_parser("add", help="record a new P0/P1/P2 finding or product decision")
    pf_add.add_argument("repo")
    pf_add.add_argument("--severity", choices=FINDING_SEVERITIES, required=True)
    pf_add.add_argument("--subsystem", required=True)
    pf_add.add_argument("--summary", required=True)
    pf_add.add_argument("--evidence", default="")
    pf_add.add_argument("--status", choices=FINDING_STATUSES, default="open")
    pf_add.add_argument("--rationale", default="")
    pf_add.add_argument("--id")
    pf_add.add_argument("--round", type=int, default=None)
    pf_add.add_argument("--sha")
    pf_add.add_argument("--ledger")
    pf_add.set_defaults(func=cmd_finding)

    pf_upd = f_sub.add_parser("update", help="update status, evidence, or rationale of an existing finding")
    pf_upd.add_argument("repo")
    pf_upd.add_argument("--id", required=True)
    pf_upd.add_argument("--status", choices=FINDING_STATUSES)
    pf_upd.add_argument("--severity", choices=FINDING_SEVERITIES)
    pf_upd.add_argument("--summary")
    pf_upd.add_argument("--evidence")
    pf_upd.add_argument("--rationale")
    pf_upd.add_argument("--resolved-sha")
    pf_upd.add_argument("--ledger")
    pf_upd.set_defaults(func=cmd_finding)

    pf_ls = f_sub.add_parser("list", help="list findings filtered by status, severity, or subsystem")
    pf_ls.add_argument("repo")
    pf_ls.add_argument("--status", choices=("all", *FINDING_STATUSES), default="all")
    pf_ls.add_argument("--severity", choices=FINDING_SEVERITIES)
    pf_ls.add_argument("--subsystem")
    pf_ls.add_argument("--ledger")
    pf_ls.add_argument("--json", action="store_true")
    pf_ls.set_defaults(func=cmd_finding)

    pf_ren = f_sub.add_parser("render", help="re-render .super-rsi/findings.md from findings.json")
    pf_ren.add_argument("repo")
    pf_ren.add_argument("--ledger")
    pf_ren.set_defaults(func=cmd_finding)

    p_clean = sub.add_parser("cleanup", help="remove isolated worktrees, temporary RSI branches, and run artifacts")
    p_clean.add_argument("run_dir")
    p_clean.add_argument("--keep-branch", help="optional branch name (e.g. main) whose git branch should be kept")
    p_clean.add_argument("--keep-logs", action="store_true", help="preserve state.json and rounds/ logs while removing worktrees")
    p_clean.set_defaults(func=cmd_cleanup)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
