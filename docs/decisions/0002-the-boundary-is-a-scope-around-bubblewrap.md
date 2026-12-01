# The boundary is a systemd user scope around bubblewrap

Status: accepted, 2026-11-25 (the choice of mechanism); confirmed 2026-11-27 that the scope stays; amended 2026-11-30 (see "Amendment: the promise, said as the code can keep it"; built by the change that added it). Built as of `main` at `71aa930`, with the stop and status forms not built and no real Codex run made in the boundary as it now is.

## Context

A caller needs a run to start one executor (once per call; a run takes one call, or two when its closing call is made) and to know, from the run itself, that everything the executor started has ended. A stop by process group misses what is started detached (a new session, a user service, a timer) or through a daemon such as a terminal-multiplexer server, so the design relied on a control group, or something like it, that is stopped and then seen empty, to confirm that a run "stops everything it started". That reliance was not tested for mechanisms beyond those in the trial below. What the box lets the executor see and write is a separate decision: [0001](0001-the-reach-is-hidden-unless-declared.md).

## Decision

Shuttle starts the executor in a systemd user scope and, inside it, runs bubblewrap with its own process space that dies with its parent. The scope holds the time limit (its maximum runtime) and, when the input document names one, a memory cap ([0004](0004-a-run-can-carry-a-memory-cap.md)), and is stopped by name and seen empty; the box holds the reach. Together they are the boundary (`GLOSSARY.md`). The boundary belongs to execution, not to each driver. The time limit has one owner, the scope: the command observes why the scope ended and names the ending; it has no second deadline.

Built as of `71aa930`: the executor is launched with `systemd-run --user --scope` with `RuntimeMaxSec` and `TimeoutStopSec=3s` (and `MemoryMax` and `MemorySwapMax` when the document names a memory cap) around `bwrap --unshare-pid --die-with-parent`; the run stops the scope by name, sees it empty and reads from it why it ended, and a reason it cannot read is "execution failed".

## Alternatives considered

- **A plain process group.** Not taken. In a trial on 2026-11-24 a `setsid` double fork, a `systemd-run` started from inside, a private terminal-multiplexer server started inside, and a scheduled timer all survived the stop unseen.
- **A scope alone.** Not taken. In the same trial the `systemd-run` and timer escapes survived the stop and the scope's emptiness check did not notice them, and killing the parent of `systemd-run --scope` left the executor running with the scope active.
- **A transient systemd service instead of a scope.** The trial measured it: the same survivors as the scope. Whether it was weighed against the scope beyond that table was not recorded.
- **Bubblewrap alone.** Not taken, because the scope tracks everything a run starts, ends all of it and holds the time limit. In the trial, bubblewrap alone left no survivor except through the multiplexer socket, and its parent-death test left none. It remains the fallback if Shuttle must ever run without a user systemd.
- **Each driver owning its whole launch.** Considered and rejected: each driver would re-implement stopping and confirming.
- **A container runtime (docker, podman) and other isolation tools (firejail, Landlock).** Whether any of these was weighed is not recorded. The trial did not probe docker or podman, and the other tools were not reached.

## Evidence and its limits

All of it is single runs on one machine, and the trial's causes are guesses.

- In bubblewrap and in a scope around bubblewrap, the `systemd-run` and timer escapes could not start, because the user bus was unreachable. The trial calls this a side effect of an error, not a designed rule.
- A process started through a multiplexer socket outside the boundary survived in every mechanism except one that also hid `/tmp` and the user's runtime folder. The two were hidden together, never separately, so which mattered is not known.
- A prototype of the Codex driver, run once in the scope-around-bubblewrap boundary, tested parent death with a plain `sleep`, not Codex: killing the parent left nothing alive and the scope inactive; timing and process counts were not saved. In the same prototype a write outside the place was refused with Codex, only with Codex's temporary-folder exclusion set. That prototype bound the whole filesystem writable, which the boundary no longer does.
- No source shows the parent-death test of the combined boundary with the real Codex.

## Consequences

- It needs a machine with a user systemd, `systemd-run`, `systemctl`, `bwrap` and user namespaces. Where bubblewrap never started the executor, the run ends "could not start" with reason `launch_failed`. The tests that run a real script in the boundary skip without it, and the hosted check sets `SHUTTLE_REQUIRE_BOUNDARY` so a missing boundary fails there.
- A process started through a socket outside the boundary can survive the stop. The user's systemd and D-Bus sockets are hidden in the box as built, which closes the route found; whether it closes every such route was not tested.
- The scope's emptiness check cannot see a survivor outside the scope, and no process boundary covers network side effects.
- The grace between asking and killing does not reach the executor: on a stop bubblewrap exits at once and takes its namespace with it. Left as it is until a real Codex run shows the tool needs time to clean up.
- The receipt's `signal` reads "cannot tell" for every run inside the boundary, because bubblewrap reports "killed by signal n" and "exited 128+n" identically.
- The scope tool expands `$` in the command it is given, so Shuttle doubles every `$`; the option that turns this off needs systemd 254.
- The stop and status forms are not built.
- It is not a security sandbox.

## Amendment: the promise, said as the code can keep it

The Context says a caller needs to know, from the run itself, "that everything the executor started has ended", and the design relied on a scope that is stopped and then seen empty. No module can keep "everything started has ended" if Shuttle itself is killed hard: the run that would stop the scope is gone, and the scope is left as it was. What the code keeps, and what this record, the README and the code now say, is the decision of 2026-11-30: every scope a run makes is **ended by this module or by the scope's own limit, and findable by name**. "This module" is the run's scope module (`shuttle/shell/scoped_run.py`), which stops each scope by name and sees it empty, or records it as not seen empty; a scope Shuttle could not stop, or was killed before it could, is ended by its own limit (its maximum runtime). A scope's name carries the request id and the run's part, and the sweep of a later run ([0005](0005-a-run-sweeps-the-areas-of-runs-that-are-gone.md)) finds a gone run's scopes by that pattern and leaves an area whose scope is still active. This replaces "everything the executor started has ended" where the Context says it. The mechanism and the rest of the Decision are as they were, and so is every other sentence of this record, which keeps its original wording; where the Context or the alternatives say a scope "stops everything" the executor started, they describe what the scope does while Shuttle is there to ask it to.

What the change that made this amendment adds, so the promise has no site outside it: every site that runs a scope (a gate, the setup call, the freeze after it, the instruction call, the closing freeze, the closing call, and the run's clean-up) lists its box among the boxes not seen empty when it was not seen empty, a stop that raised included, in one sentence; and a freeze whose box was not seen empty ends the run with its stop not confirmed, as a call's does (a gate not seen empty stays a failed gate). This is built by that change and is not part of the list built as of `71aa930` above.

Route: a correction, as `docs/decisions/README.md` describes one (a pull request here, which the maintainers carry back to their notes), and not a re-render from the notes. The sentence was wrong about what any module can do, which is a fact the record is checked against; the wording that replaces it is a decision of 2026-11-30. It is written as a dated amendment section, in the form record 0003 uses, so the original wording stays readable and the section says what replaced it.

## Amendment: the scope module starts the gate and the freezes itself

Decided 2026-12-01, built in part by the change that added this section. Until now each site built the command of its scope and started the process inside a `launch` function it handed to the scope module (`shuttle/shell/scoped_run.py`), so a site could start a process in a scope the module did not know, or leave one unnamed. The module now starts the process itself: the site hands it a small piece of data, a `GateRun` or a `FreezeRun` (`shuttle/core/scope_runs.py`), and the module builds the scope's command from it (`scope_command`, a pure function) and makes the start call, `processes.start` for a gate and `git.freeze` for a freeze, with the same world calls in the same order as before: the clock is read for the scope, then the gate's report is opened or the freeze's place resolved, then the start. A run of the wrong kind for its scope is refused with `WrongRun` before the world is asked anything. This replaces, for those sites only, the earlier arrangement in which the site's `launch` held the command. Nothing else in this record changes, and no record field changes: the change was compared with the one before by faulting every call position of every world operation, over a full run of a gate, a setup call, a setup freeze, an instruction call, a closing freeze and a closing call.

Built for the gate, the setup freeze and the closing freeze. A function for the scope of a gate, a freeze or a setup freeze is refused (`WrongRun`), as is a run of the wrong kind for its scope, each before the world is asked anything. Temporary until the calls that start a tool in the box (the instruction call, the setup call and the closing call) are moved the same way: those three sites still hand the module a `launch` function that builds the command and makes the start, which the module takes for the scopes of those three calls only; and `begin` still takes `capped` and `start_reported` for them (the gate site passes `start_reported` as well, for the gate's start line, and keeps doing so). The module's docstring says the same. The one thing of the instruction call that has moved already is the two clock reads that stamp its start (`started_at`, `clock_start`): the module makes them, at the position they always had, and gives them through `Scopes.start_times`.

Some pure work moved with the sites, from inside the old launch to just before `scopes.start`: at the gate, the reads of the gate's `limit_seconds`, `command` and `arguments`; at the freeze, the choice of the limit (`freeze_limit_seconds` or `time_limit_seconds`); and the instruction call's `launch_argv` now runs after its two stamp reads. None of these touches the world, and the input checks refuse a document where one could fail, so the order of world calls is as it was. Were one to fail, it would now fail before the scope was started, where the old launch failed after it and a stop was sent; nothing has been started by then.
