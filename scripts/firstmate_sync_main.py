#!/usr/bin/env python3
"""Guarded fast-forward landing for the local firstmate checkout."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


HOME = Path.home()
DEFAULT_BRANCH = "main"
ENV_REPO = "FIRSTMATE_REPO_DIR"
ENV_STATE = "FIRSTMATE_DEPLOY_STATE"
DEFAULT_REPO = HOME / "firstmate"
DEFAULT_STATE = HOME / ".local/state/firstmate/landing.json"
MANUAL_PATHS = {
    "docs/local-dev/firstmate-sync-main.service",
    "docs/local-dev/firstmate-sync-main.timer",
    "scripts/firstmate_sync_main.py",
}


class Stopped(Exception):
    """The landing needs manual attention."""


def is_sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{40}", value) is not None


def run(*args, cwd=None, capture=False):
    return subprocess.run(
        args,
        cwd=cwd,
        check=True,
        stdout=subprocess.PIPE if capture else None,
    ).stdout


def git(repo, *args):
    return run("git", *args, cwd=repo, capture=True)


def git_paths(repo, *args):
    return [os.fsdecode(path) for path in git(repo, *args, "-z").split(b"\0") if path]


def sha_at(repo, ref):
    return git(repo, "rev-parse", "--verify", ref).decode().strip()


def is_ancestor(repo, ancestor, descendant):
    return (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", ancestor, descendant],
            cwd=repo,
        ).returncode
        == 0
    )


def changed_paths(repo, old, target):
    return git_paths(repo, "diff", "--no-renames", "--name-only", old, target)


def needs_manual_deployment(path):
    return (
        path in MANUAL_PATHS
        or path.startswith(("bin/", "src/"))
        or path.endswith((".service", ".timer"))
    )


def check_on_default_branch(repo):
    branch = git(repo, "branch", "--show-current").decode().strip()
    if branch != DEFAULT_BRANCH:
        raise Stopped(f"The checkout must be on {DEFAULT_BRANCH} (currently on '{branch}').")


def check_clean_tracked(repo):
    check_on_default_branch(repo)
    if git(repo, "status", "--porcelain", "--untracked-files=no"):
        raise Stopped("The checkout has tracked local changes. Use PR-MERGE-RUNBOOK.md.")


def check_checkout(repo, current, target):
    check_clean_tracked(repo)
    if not is_ancestor(repo, current, target):
        raise Stopped(f"The checkout cannot fast-forward to origin/{DEFAULT_BRANCH}.")
    for name in git_paths(
        repo, "diff", "--diff-filter=A", "--no-renames", "--name-only", current, target
    ):
        path = repo / name
        if os.path.lexists(path) or any(
            parent != repo
            and (parent.is_symlink() or (parent.exists() and not parent.is_dir()))
            for parent in path.parents
        ):
            raise Stopped(f"An incoming path intersects a local file: {name}.")


def load_state(path):
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise Stopped(f"Could not read landing state at {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise Stopped(f"Landing state at {path} must be a JSON object.")
    return data


def write_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
        json.dump(state, temp)
        temp.write("\n")
    os.replace(temp.name, path)


def complete_pending(repo, state_path, expected_sha):
    if not is_sha(expected_sha):
        raise Stopped("Expected a full 40-character commit SHA for --complete-pending.")
    check_on_default_branch(repo)
    current = sha_at(repo, "HEAD")
    if current != expected_sha:
        raise Stopped(f"Checkout HEAD is {current[:12]}, not {expected_sha[:12]}.")
    state = load_state(state_path)
    pending = state.get("pending")
    if pending:
        if not isinstance(pending, dict) or not is_sha(pending.get("to")):
            raise Stopped("Pending landing state is malformed.")
        if not is_ancestor(repo, pending["to"], current):
            raise Stopped(
                f"HEAD {current[:12]} does not include pending target {pending['to'][:12]}."
            )
    write_state(state_path, {"deployed": current})
    print(f"firstmate-sync-main: acknowledged manual landing at {current[:12]}")


def synchronize(repo, state_path, check_only=False):
    git(repo, "fetch", "--quiet", "origin", DEFAULT_BRANCH)
    current = sha_at(repo, "HEAD")
    remote = sha_at(repo, f"origin/{DEFAULT_BRANCH}")
    state = load_state(state_path)
    pending = state.get("pending")
    deployed = state.get("deployed") if is_sha(state.get("deployed")) else None

    if pending:
        if (
            not isinstance(pending, dict)
            or not is_sha(pending.get("from"))
            or not is_sha(pending.get("to"))
        ):
            raise Stopped("Pending landing state is malformed.")
        old, target = pending["from"], pending["to"]
        if not (is_ancestor(repo, old, current) and is_ancestor(repo, current, target)):
            raise Stopped(
                f"Pending landing {old[:12]} -> {target[:12]} was superseded by {current[:12]}. "
                f"Finish PR-MERGE-RUNBOOK.md and run --complete-pending {current}."
            )
        if not is_ancestor(repo, target, remote):
            raise Stopped(f"origin/{DEFAULT_BRANCH} diverged from pending target {target[:12]}.")
    else:
        if current == remote:
            if deployed is None and not check_only:
                write_state(state_path, {"deployed": current})
            print(f"firstmate-sync-main: up to date at {current[:12]}")
            return
        old = deployed if (deployed and is_ancestor(repo, deployed, current)) else current
        target = remote

    check_checkout(repo, current, target)
    paths = changed_paths(repo, old, target)
    manual = [path for path in paths if needs_manual_deployment(path)]
    if manual:
        sample = ", ".join(manual[:3])
        raise Stopped(
            f"{old[:12]}..{target[:12]} changes manual-only paths ({sample}). "
            "Use PR-MERGE-RUNBOOK.md (including /updatefirstmate)."
        )

    print(
        f"firstmate-sync-main: target {old[:12]} -> {target[:12]} ({len(paths)} file(s))",
        flush=True,
    )
    if check_only:
        return

    next_state = {"pending": {"from": old, "to": target}}
    if deployed:
        next_state["deployed"] = deployed
    write_state(state_path, next_state)
    if current != target:
        git(repo, "merge", "--ff-only", "--no-overwrite-ignore", target)
    write_state(state_path, {"deployed": target})
    print(f"firstmate-sync-main: landed {target[:12]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify next target without landing")
    mode.add_argument(
        "--complete-pending",
        metavar="SHA",
        help="acknowledge a manual landing at HEAD SHA",
    )
    args = parser.parse_args()

    repo = Path(os.environ.get(ENV_REPO, DEFAULT_REPO)).resolve()
    state = Path(os.environ.get(ENV_STATE, DEFAULT_STATE))
    try:
        if args.complete_pending:
            complete_pending(repo, state, args.complete_pending)
        else:
            synchronize(repo, state, args.check)
    except Stopped as exc:
        print(f"firstmate-sync-main: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
