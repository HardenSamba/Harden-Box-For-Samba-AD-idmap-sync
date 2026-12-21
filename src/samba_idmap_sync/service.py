"""The long-running loop of samba-idmap-sync.service. It never imports python3-samba."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path

from samba_idmap_sync import children, decide, health, observation, outcome, sdnotify
from samba_idmap_sync import signals, state
from samba_idmap_sync.action import PROMOTE, Action
from samba_idmap_sync.state import State

SKIP = "skip-handover"


# Reads the role in a child and records it. Returns the new state and, when the
# role could be read, the command to run first.
def check_role(current: State, options: list[str], skip: bool) -> tuple[
        State, Action | None, observation.Observation | None]:
    ok, out, why = children.run(children.program(options, ["role"]), children.ROLE_LIMIT)
    now = time.time()
    if not ok:
        logged = why == current.reasons.get("role") and health.failing(current, "role") \
            and current.marks.get("role_error", 0.0) >= current.started
        if not logged:
            print(f"role: {why}", flush=True)
        failed = replace(current, marks={**current.marks, "role_error": now},
                         reasons={**current.reasons, "role": why})
        return failed, None, None
    seen = observation.from_dict(json.loads(out))
    if list(seen.settings.problems) != current.config_problems:
        for problem in seen.settings.problems:
            print(f"configuration: {problem}", flush=True)
    stepped, action = decide.step(current, seen, now, skip)
    return stepped, action, seen


# Runs commands until none is due, stopping at the first failure. Every outcome is
# written to the journal and to the state file.
def work(current: State, action: Action | None, seen: observation.Observation,
         options: list[str], state_dir: Path) -> State:
    while action is not None:
        ok, out, why = children.run(children.program(options, [action.name, *action.args]),
                                    children.WORK_LIMIT)
        print(f"{action.name} {' '.join(action.args)}: {'done' if ok else why}\n{out}".strip(),
              flush=True)
        current = outcome.record(current, action, ok, why, time.time())
        state.save(state_dir, current)
        if not ok:
            return current
        if action.name == PROMOTE:
            (state_dir / SKIP).unlink(missing_ok=True)
        current, action = decide.step(current, seen, time.time())
    return current


# One line for the unit's status: the mode, the holder and the last failure, if any.
def summary(current: State) -> str:
    failures = [f"{name}: {why}" for name, why in current.reasons.items()
                if health.failing(current, name)]
    notes = failures[:1] + ([current.warning] if current.warning else []) + \
        current.config_problems[:1]
    named = " (named in the configuration)" if current.source == "setting" else ""
    return "; ".join([f"{current.mode or 'starting'}, holder {current.holder}{named}", *notes])


# One turn: a role check, saved and reported at once (the unit is ready after the
# first), the commands it calls for, then a wait that SIGHUP cuts short, making a
# pass and a check due. A skip request lasts only while a promotion is pending.
def turn(current: State, options: list[str], state_dir: Path, wake: int) -> State:
    current, action, seen = check_role(current, options, (state_dir / SKIP).exists())
    state.save(state_dir, current)
    sdnotify.notify(f"READY=1\nSTATUS={summary(current)}")
    if seen is not None and (action is None or action.name != PROMOTE):
        (state_dir / SKIP).unlink(missing_ok=True)
    if seen is not None:
        current = work(current, action, seen, options, state_dir)
        sdnotify.notify(f"STATUS={summary(current)}")
    if signals.wait(wake, current.role_check_seconds):
        current = replace(current, pass_due=True, check_due=True)
    return current


# The loop, until SIGTERM arrives. A pass, or on the holder a check, is due at
# start, so that status, which counts from the start, sees one at once.
def run(options: list[str], state_dir: Path) -> int:
    wake = signals.install()
    current = replace(state.load(state_dir), started=time.time(), pass_due=True,
                      check_due=True)
    try:
        while True:
            current = turn(current, options, state_dir, wake)
    except children.Stopping:
        sdnotify.notify("STOPPING=1")
    return 0
