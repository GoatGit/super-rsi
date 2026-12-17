#!/usr/bin/env python3
"""Exogenous state machine and four-tier lexicographic gate for Super RSI."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import random
import re
import statistics
import subprocess
import sys
from pathlib import Path

MODES = ("heal", "perf", "joint")
DIRECTIONS = ("lower", "higher")
MOVE_TYPES = ("keep", "narrow", "pivot")
SAFE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
NUMBER_RE = re.compile(r"[-+]?(?:\d+\.\d+|\d+\.?|\.\d+)(?:[eE][-+]?\d+)?")
IGNORED_HASH_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".git", ".super-rsi"}
IGNORED_HASH_SUFFIXES = (".pyc", ".pyo", ".DS_Store")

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


def _default_commit_env() -> dict[str, str]:
    return {
        "GIT_AUTHOR_NAME": os.environ.get("GIT_AUTHOR_NAME", "super-rsi"),
        "GIT_AUTHOR_EMAIL": os.environ.get("GIT_AUTHOR_EMAIL", "super-rsi@local"),
        "GIT_COMMITTER_NAME": os.environ.get("GIT_COMMITTER_NAME", "super-rsi"),
        "GIT_COMMITTER_EMAIL": os.environ.get("GIT_COMMITTER_EMAIL", "super-rsi@local"),
    }


def run_shell_cmd(cwd: Path, cmd: str, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, cwd=str(cwd), shell=True, text=True, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return subprocess.CompletedProcess(args=cmd, returncode=124, stdout=out, stderr=(err + f"\ncommand timed out after {timeout}s").strip())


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
        append(relative_improvement(bm, cm, direction) if denom <= 1e-12 else ((bm - cm) / denom if is_lower else (cm - bm) / denom))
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
) -> tuple[list[float], str | None]:
    for _ in range(max(0, warmup)):
        warm = run_shell_cmd(worktree, bench_cmd)
        if warm.returncode != 0:
            return [], f"benchmark warmup failed (exit {warm.returncode}): {(warm.stderr or warm.stdout).strip()[:240]}"
    samples: list[float] = []
    for idx in range(max(1, runs)):
        proc = run_shell_cmd(worktree, bench_cmd)
        if proc.returncode != 0:
            return [], f"benchmark run {idx + 1} failed (exit {proc.returncode}): {(proc.stderr or proc.stdout).strip()[:240]}"
        try:
            val = parse_metric_value(proc.stdout + "\n" + proc.stderr, metric_regex)
        except ValueError as exc:
            return [], f"benchmark run {idx + 1} metric parse error: {exc}"
        samples.append(val)
    return samples, None


def run_repro_series(worktree: Path, repro_cmd: str, runs: int) -> dict[str, object]:
    passes = 0
    fails = 0
    last_err = ""
    for _ in range(max(1, runs)):
        proc = run_shell_cmd(worktree, repro_cmd)
        if proc.returncode == 0:
            passes += 1
        else:
            fails += 1
            last_err = (proc.stderr or proc.stdout).strip()[:240]
    total = passes + fails
    return {
        "runs": total,
        "passes": passes,
        "fails": fails,
        "fail_rate": round(fails / total, 6) if total else 0.0,
        "pass_rate": round(passes / total, 6) if total else 0.0,
        "last_failure": last_err,
    }


def branch_worktree_path(state: dict[str, object], branch: str) -> Path:
    branches = state.get("branches", {})
    if not isinstance(branches, dict) or branch not in branches:
        raise SystemExit(f"ERROR: unknown branch '{branch}'; available: {', '.join(sorted(branches.keys())) if isinstance(branches, dict) else 'none'}")
    entry = branches[branch]
    if not isinstance(entry, dict) or not entry.get("worktree"):
        raise SystemExit(f"ERROR: branch '{branch}' has no worktree recorded")
    return Path(str(entry["worktree"]))


def cmd_init(args: argparse.Namespace) -> None:
    repo = Path(args.repo).expanduser().resolve()
    if not repo.exists():
        raise SystemExit(f"ERROR: repository does not exist: {repo}")
    top_proc = run_git(repo, ["rev-parse", "--show-toplevel"])
    repo_root = Path(top_proc.stdout.strip()).resolve()
    base_sha = run_git(repo_root, ["rev-parse", "HEAD"]).stdout.strip()

    raw_run_id = args.run_id or f"{dt.date.today().isoformat()}-{args.mode}"
    run_id = validate_safe_name(raw_run_id, "run-id")
    run_dir = (repo_root / ".super-rsi" / run_id).resolve()
    if run_dir.exists():
        raise SystemExit(f"ERROR: run directory already exists: {run_dir}")
    (run_dir / "rounds").mkdir(parents=True, exist_ok=True)
    worktrees_root = run_dir / "worktrees"
    worktrees_root.mkdir(parents=True, exist_ok=True)

    main_wt = worktrees_root / "main"
    git_branch = f"rsi/{run_id}/main"
    run_git(repo_root, ["worktree", "add", "-b", git_branch, str(main_wt), base_sha])

    state: dict[str, object] = {
        "schema_version": 1,
        "run_id": run_id,
        "created_at": utc_now(),
        "repo_root": str(repo_root),
        "base_sha": base_sha,
        "mode": args.mode,
        "target": args.target,
        "direction": args.direction,
        "metric_name": args.metric_name,
        "target_gain": args.target_gain,
        "eta": args.eta,
        "shrink_factor": args.shrink_factor,
        "max_branches": args.max_branches,
        "max_null_steps": args.max_null_steps,
        "frozen_eval": {
            "immutable_paths": [],
            "hashes": {},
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
                "repro_fixed": False,
                "last_gate": None,
            }
        },
        "rounds": {},
        "rejected_history": [],
    }
    save_state(run_dir, state)
    print(json.dumps({"run_dir": str(run_dir), "worktree": str(main_wt), "base_sha": base_sha}, ensure_ascii=False))


def cmd_freeze_eval(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    main_wt = branch_worktree_path(state, "main")

    immutable_paths: list[str] = []
    for raw_path in args.immutable or []:
        norm_rel, _target = resolve_contained_path(main_wt, raw_path)
        if norm_rel not in immutable_paths:
            immutable_paths.append(norm_rel)

    hashes, missing = collect_path_hashes(main_wt, immutable_paths)
    if missing:
        raise SystemExit(f"ERROR: cannot freeze missing path(s): {', '.join(missing)}")

    frozen = state["frozen_eval"]
    assert isinstance(frozen, dict)
    frozen["immutable_paths"] = immutable_paths
    frozen["hashes"] = hashes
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
                "frozen_file_count": len(hashes),
                "immutable_paths": immutable_paths,
                "test_cmd": frozen["test_cmd"],
                "bench_cmd": frozen["bench_cmd"],
                "diff_cmd": frozen["diff_cmd"],
                "repro_cmd": frozen["repro_cmd"],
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

    baseline_record: dict[str, object] = {"captured_at": utc_now(), "warnings": []}
    warnings: list[str] = []

    repro_cmd = args.repro_cmd or frozen.get("repro_cmd")
    if repro_cmd:
        frozen["repro_cmd"] = str(repro_cmd)
        repro_stats = run_repro_series(main_wt, str(repro_cmd), args.repro_runs)
        baseline_record["repro"] = repro_stats
        if float(repro_stats["fail_rate"]) <= 0.0:
            warnings.append("repro_cmd never failed on baseline; confirm the bug actually reproduces before patching")

    bench_cmd = frozen.get("bench_cmd")
    if bench_cmd:
        samples, err = run_benchmark_series(
            main_wt,
            str(bench_cmd),
            runs=args.runs,
            warmup=args.warmup,
            metric_regex=frozen.get("metric_regex") if isinstance(frozen.get("metric_regex"), str) else None,
        )
        if err:
            raise SystemExit(f"ERROR: baseline benchmark failed: {err}")
        stats = summarize_samples(samples)
        baseline_record["bench_samples"] = samples
        baseline_record["bench_stats"] = stats
        if float(stats["cv"]) > args.max_cv:
            warnings.append(
                f"noisy_baseline: benchmark CV={stats['cv']:.4f} exceeds max_cv={args.max_cv:.4f}; stabilize harness before trusting small gains"
            )
    elif state["mode"] in ("perf", "joint"):
        raise SystemExit("ERROR: perf/joint mode requires --bench-cmd configured via freeze-eval before baseline")

    baseline_record["warnings"] = warnings
    state["baseline"] = baseline_record
    save_state(run_dir, state)
    (run_dir / "rounds" / "00-baseline.json").write_text(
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
    source_sha = str(branches[source_name]["head_sha"])
    repo_root = Path(str(state["repo_root"]))
    run_id = str(state["run_id"])
    wt_path = run_dir / "worktrees" / new_name
    git_branch = f"rsi/{run_id}/{new_name}"
    run_git(repo_root, ["worktree", "add", "-b", git_branch, str(wt_path), source_sha])
    branches[new_name] = {
        "git_branch": git_branch,
        "worktree": str(wt_path),
        "head_sha": source_sha,
        "trust_radius": float(branches[source_name].get("trust_radius", 1.0)),
        "consecutive_null_steps": 0,
        "accepted_rounds": int(branches[source_name].get("accepted_rounds", 0)),
        "best_gain": float(branches[source_name].get("best_gain", 0.0)),
        "repro_fixed": bool(branches[source_name].get("repro_fixed", False)),
        "last_gate": None,
    }
    save_state(run_dir, state)
    print(json.dumps({"branch": new_name, "worktree": str(wt_path), "from_sha": source_sha}, ensure_ascii=False))


def cmd_propose(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    if args.round < 1:
        raise SystemExit("ERROR: --round must be a positive integer")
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
    rounds = state.setdefault("rounds", {})
    assert isinstance(rounds, dict)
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

    content = target.read_bytes()
    file_sha = hashlib.sha256(content).hexdigest()
    branches = state["branches"]
    assert isinstance(branches, dict)
    c_env = _default_commit_env()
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
            run_git(other_wt, ["commit", "--only", "-m", f"super-rsi: promote adversarial cut {norm_rel}", "--", norm_rel], env=c_env)
            b_info["head_sha"] = run_git(other_wt, ["rev-parse", "HEAD"]).stdout.strip()

    frozen = state["frozen_eval"]
    assert isinstance(frozen, dict)
    imm_paths = frozen.setdefault("immutable_paths", [])
    hashes = frozen.setdefault("hashes", {})
    cuts = frozen.setdefault("promoted_cuts", [])
    assert isinstance(imm_paths, list) and isinstance(hashes, dict) and isinstance(cuts, list)
    if norm_rel not in imm_paths:
        imm_paths.append(norm_rel)
    hashes[norm_rel] = file_sha
    cuts.append({"path": norm_rel, "cmd": args.cmd, "sha256": file_sha, "promoted_at": utc_now()})
    save_state(run_dir, state)
    print(json.dumps({"promoted_cut": norm_rel, "cmd": args.cmd, "sha256": file_sha}, ensure_ascii=False, indent=2))


def cmd_verify(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    proposal_path = run_dir / "rounds" / f"{args.round:02d}-proposal.json"
    if not proposal_path.exists():
        raise SystemExit(f"ERROR: missing proposal for round {args.round}; run 'propose' before 'verify'")
    proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
    branch = args.branch or str(proposal["branch"])
    worktree = branch_worktree_path(state, branch)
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

    test_cmd = frozen.get("test_cmd")
    test_result: dict[str, object] | None = None
    if test_cmd:
        proc = run_shell_cmd(worktree, str(test_cmd))
        test_result = {"returncode": proc.returncode, "tail": (proc.stderr or proc.stdout).strip()[-240:]}
        if proc.returncode != 0:
            tier1_errors.append(f"test_cmd_failed: exit {proc.returncode}")

    diff_cmd = frozen.get("diff_cmd")
    diff_result: dict[str, object] | None = None
    if diff_cmd:
        proc = run_shell_cmd(worktree, str(diff_cmd))
        diff_result = {"returncode": proc.returncode, "tail": (proc.stderr or proc.stdout).strip()[-240:]}
        if proc.returncode != 0:
            tier1_errors.append(f"diff_equivalence_failed: exit {proc.returncode}")

    cut_results: list[dict[str, object]] = []
    for cut in frozen.get("promoted_cuts", []):
        if not isinstance(cut, dict) or not cut.get("cmd"):
            continue
        proc = run_shell_cmd(worktree, str(cut["cmd"]))
        cut_results.append({"path": cut.get("path"), "cmd": cut.get("cmd"), "returncode": proc.returncode})
        if proc.returncode != 0:
            tier1_errors.append(f"promoted_cut_failed: {cut.get('path')} (exit {proc.returncode})")

    if args.adversarial_cmd:
        proc = run_shell_cmd(worktree, args.adversarial_cmd)
        cut_results.append({"path": "round_adversarial", "cmd": args.adversarial_cmd, "returncode": proc.returncode})
        if proc.returncode != 0:
            tier1_errors.append(f"active_separating_cut: adversarial command failed (exit {proc.returncode})")

    tier1_pass = not tier1_errors

    # Tier 2: Trust-region gain ratio rho_t & statistical significance
    repro_eval: dict[str, object] | None = None
    bench_eval: dict[str, object] | None = None
    actual_gain = 0.0
    rho_t = 0.0
    repro_fixed = False

    if tier1_pass:
        heal_gain: float | None = None
        perf_gain: float | None = None

        repro_cmd = frozen.get("repro_cmd")
        if mode in ("heal", "joint") and repro_cmd:
            repro_eval = run_repro_series(worktree, str(repro_cmd), args.repro_runs)
            base_repro = baseline.get("repro") if isinstance(baseline.get("repro"), dict) else {}
            base_fail_rate = float(base_repro.get("fail_rate", 1.0))
            cand_fail_rate = float(repro_eval["fail_rate"])
            heal_gain = max(0.0, base_fail_rate - cand_fail_rate)
            repro_fixed = cand_fail_rate == 0.0
            if not repro_fixed:
                tier2_errors.append(
                    f"repro_still_failing: {repro_eval['fails']}/{repro_eval['runs']} runs failed"
                )
            elif heal_gain <= 0.0:
                tier2_errors.append("no_repro_improvement: baseline repro was not failing")
        elif mode == "heal":
            # No separate repro_cmd: passing frozen test_cmd counts as full unit fix gain when diff is valid
            heal_gain = 1.0
            repro_fixed = True

        bench_cmd = frozen.get("bench_cmd")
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
                )
                if b_err:
                    tier2_errors.append(f"benchmark_failed: {b_err}")
                else:
                    base_samples = [float(x) for x in baseline["bench_samples"]]
                    boot = bootstrap_relative_improvement(
                        base_samples,
                        cand_samples,
                        direction,
                        n_boot=args.bootstrap,
                        seed=args.seed,
                    )
                    bench_eval = {
                        "samples": cand_samples,
                        "stats": summarize_samples(cand_samples),
                        "bootstrap": boot,
                    }
                    perf_gain = max(0.0, float(boot["ci_low"]))
                    if float(boot["ci_low"]) < args.min_ci_gain:
                        tier2_errors.append(
                            f"insufficient_ci_gain: 95% CI lower bound {boot['ci_low']:.4f} < min_ci_gain {args.min_ci_gain:.4f}"
                        )

        if mode == "heal":
            actual_gain = heal_gain or 0.0
        elif mode == "perf":
            actual_gain = perf_gain or 0.0
        else:
            actual_gain = perf_gain if perf_gain is not None else (heal_gain or 0.0)

        rho_t = (actual_gain / pred_gain) if pred_gain > 0.0 else 0.0
        if rho_t < args.eta1:
            tier2_errors.append(
                f"trust_region_rejected: rho_t={rho_t:.4f} < eta1={args.eta1:.4f} (actual_gain={actual_gain:.4f}, pred_gain={pred_gain:.4f})"
            )

    tier2_pass = tier1_pass and not tier2_errors

    # Tier 3: Proximal anti-chattering barrier
    prox = compute_proximal_penalty(files_changed, loc_changed, move_type, eta)
    net_proximal_gain = round(actual_gain - float(prox["penalty"]), 6)
    if tier2_pass and (mode in ("perf", "joint") or move_type == "pivot"):
        if net_proximal_gain <= 0.0:
            tier3_errors.append(
                f"proximal_barrier_failed: actual_gain={actual_gain:.4f} <= proximal_penalty={prox['penalty']:.4f} (move_type={move_type}, files={files_changed}, loc={loc_changed})"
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
        "rho_t": round(rho_t, 6),
        "eta1": args.eta1,
        "repro_fixed": repro_fixed,
        "diff_stats": diff_stats,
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

    gate_path = run_dir / "rounds" / f"{args.round:02d}-gate.json"
    gate_path.write_text(json.dumps(gate_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rounds = state.setdefault("rounds", {})
    assert isinstance(rounds, dict)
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
        files_to_stage = [str(f) for f in gate.get("diff_stats", {}).get("files", []) if not _is_ignored_artifact_path(str(f))]
        if files_to_stage:
            run_git(worktree, ["add", "--", *files_to_stage])
        else:
            run_git(worktree, ["add", "-u"])
        msg = args.commit_msg or f"super-rsi(r{args.round:02d}/{branch}): accepted gain={gate['actual_gain']:.4f} rho_t={gate['rho_t']:.2f}"
        run_git(worktree, ["commit", "-m", msg], env=_default_commit_env())
        new_sha = run_git(worktree, ["rev-parse", "HEAD"]).stdout.strip()
        b_info["head_sha"] = new_sha
        b_info["consecutive_null_steps"] = 0
        b_info["accepted_rounds"] = int(b_info.get("accepted_rounds", 0)) + 1
        b_info["best_gain"] = max(float(b_info.get("best_gain", 0.0)), float(gate["actual_gain"]))
        if gate.get("repro_fixed"):
            b_info["repro_fixed"] = True
        b_info["last_gate"] = decision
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

    rounds = state.setdefault("rounds", {})
    assert isinstance(rounds, dict)
    if str(args.round) in rounds and isinstance(rounds[str(args.round)], dict):
        rounds[str(args.round)]["applied"] = True
    save_state(run_dir, state)
    print(json.dumps(action_summary, ensure_ascii=False, indent=2))


def compute_exit_recommendation(state: dict[str, object]) -> dict[str, object]:
    branches = state.get("branches", {})
    assert isinstance(branches, dict)
    mode = str(state.get("mode", "perf"))
    max_null = int(state.get("max_null_steps", 3))
    target_gain = state.get("target_gain")

    any_converged = False
    winning_branch: str | None = None
    best_gain_overall = -1.0
    all_exhausted = bool(branches)

    for b_name, info in branches.items():
        if not isinstance(info, dict):
            continue
        nulls = int(info.get("consecutive_null_steps", 0))
        if nulls < max_null:
            all_exhausted = False
        gain = float(info.get("best_gain", 0.0))
        accepted = int(info.get("accepted_rounds", 0))
        repro_fixed = bool(info.get("repro_fixed", False))
        if accepted > 0 and gain > best_gain_overall:
            best_gain_overall = gain
            winning_branch = b_name
        if mode == "heal" and repro_fixed and accepted > 0:
            any_converged = True
        elif mode == "perf" and target_gain is not None and gain >= float(target_gain):
            any_converged = True
        elif mode == "joint" and repro_fixed and (target_gain is None or gain >= float(target_gain)):
            any_converged = True

    if any_converged:
        exit_state = "final_ready"
        reason = "target acceptance criteria met on verified branch; run Tier 4 independent review before merge"
    elif all_exhausted:
        exit_state = "escalate"
        reason = f"all branches reached max_null_steps ({max_null}); hand conditional tradeoffs to human owner"
    else:
        exit_state = "continue"
        reason = "budget and trust-region capacity remain; pursue highest-value bottleneck or coupled joint block"

    return {
        "exit": exit_state,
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
    payload = {
        "run_id": state["run_id"],
        "mode": state["mode"],
        "target": state["target"],
        "base_sha": state["base_sha"],
        "frozen_file_count": len(frozen.get("hashes", {})),
        "promoted_cuts_count": len(frozen.get("promoted_cuts", [])),
        "branches": state["branches"],
        "rejected_count": len(state.get("rejected_history", [])),
        "three_exit": exit_info,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Super RSI status: {state['run_id']} ({state['mode']})")
        print(f"- Exit recommendation: {exit_info['exit']} ({exit_info['reason']})")
        print(f"- Frozen files: {payload['frozen_file_count']}, Promoted cuts: {payload['promoted_cuts_count']}, Rejections: {payload['rejected_count']}")
        for b_name, info in state["branches"].items():  # type: ignore[union-attr]
            print(
                f"- Branch {b_name}: accepted={info['accepted_rounds']}, best_gain={info['best_gain']}, "
                f"null_steps={info['consecutive_null_steps']}, trust_radius={info['trust_radius']}"
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="initialize a Super RSI run and isolated git worktree")
    p_init.add_argument("repo")
    p_init.add_argument("--mode", choices=MODES, default="perf")
    p_init.add_argument("--target", required=True)
    p_init.add_argument("--run-id")
    p_init.add_argument("--direction", choices=DIRECTIONS, default="lower")
    p_init.add_argument("--metric-name", default="latency_ms")
    p_init.add_argument("--target-gain", type=float, default=None)
    p_init.add_argument("--eta", type=float, default=0.5)
    p_init.add_argument("--shrink-factor", type=float, default=0.6)
    p_init.add_argument("--max-branches", type=int, default=3)
    p_init.add_argument("--max-null-steps", type=int, default=3)
    p_init.set_defaults(func=cmd_init)

    p_freeze = sub.add_parser("freeze-eval", help="lock immutable evaluation files (SHA-256) and exogenous commands")
    p_freeze.add_argument("run_dir")
    p_freeze.add_argument("--immutable", nargs="*", default=[])
    p_freeze.add_argument("--test-cmd")
    p_freeze.add_argument("--bench-cmd")
    p_freeze.add_argument("--diff-cmd")
    p_freeze.add_argument("--repro-cmd")
    p_freeze.add_argument("--metric-regex")
    p_freeze.set_defaults(func=cmd_freeze_eval)

    p_base = sub.add_parser("baseline", help="capture exogenous baseline reproduction and benchmark distribution")
    p_base.add_argument("run_dir")
    p_base.add_argument("--runs", type=int, default=7)
    p_base.add_argument("--warmup", type=int, default=2)
    p_base.add_argument("--max-cv", type=float, default=0.15)
    p_base.add_argument("--repro-cmd")
    p_base.add_argument("--repro-runs", type=int, default=3)
    p_base.set_defaults(func=cmd_baseline)

    p_branch = sub.add_parser("branch", help="create an isolated Pareto archive branch worktree")
    p_branch.add_argument("run_dir")
    p_branch.add_argument("name")
    p_branch.add_argument("--from-branch", default="main")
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
    p_cut.set_defaults(func=cmd_promote_cut)

    p_ver = sub.add_parser("verify", help="run exogenous four-tier lexicographic verification on the branch worktree")
    p_ver.add_argument("run_dir")
    p_ver.add_argument("--round", type=int, required=True)
    p_ver.add_argument("--branch")
    p_ver.add_argument("--runs", type=int, default=7)
    p_ver.add_argument("--warmup", type=int, default=2)
    p_ver.add_argument("--repro-runs", type=int, default=3)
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

    p_status = sub.add_parser("status", help="report branch Pareto state and three-exit recommendation")
    p_status.add_argument("run_dir")
    p_status.add_argument("--json", action="store_true")
    p_status.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
