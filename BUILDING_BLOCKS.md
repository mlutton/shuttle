# Shuttle building blocks

The patterns this repository's code reuses. A change follows them and departs only on the owner's ruling, named in its pull request.
A rule whose `Record:` is `CODING_STANDARDS_SHARED.md` allows no departure, because that file does not let a repository loosen it.
A rule changes by its own pull request.
`Code:` is where the pattern lives. `Record:` is the file that states the rule or its reason, or `none`. `Check:` is how the rule is held: a test or
check (`in part` when it holds only part of the rule).

## Layers

- **B1.** The core is pure functions over plain data: it reads no file, clock, environment or process.
  Code: `shuttle/core/decisions.py`. Record: `CODING_STANDARDS_SHARED.md`.
  Check: `tests/by_value/test_rules.py`, in part.
- **B2.** A run's shell works through the operations it is handed: it gathers facts, asks the core and acts; a new decision goes in the core.
  Code: `shuttle/shell/run.py`, `shuttle/world/real.py`. Record: `CODING_STANDARDS_SHARED.md`.
  Check: `tests/by_value/test_rules.py`, in part.
- **B3.** A run takes its steps in the order of one table in the core; the shell binds a function to each name.
  Code: `shuttle/core/steps.py`. Record: `none`.
  Check: `tests/by_value/test_step_table.py`, in part.
- **B4.** New shell code that starts a scoped process asks the scope module, which is handed the means to start one.
  Code: `shuttle/shell/scoped_run.py`, `shuttle/shell/cli.py`. Record: `docs/decisions/0002-the-boundary-is-a-scope-around-bubblewrap.md`.
  Check: `tests/by_value/test_only_the_scope_module_starts_a_scope.py`, in part.

## Drivers

- **B5.** A driver is a module of pure functions behind one interface, and one table maps a document's name to it.
  Code: `shuttle/core/drivers/interface.py`, `shuttle/core/drivers/table.py`. Record: `docs/runs.md`.
  Check: `tests/by_value/test_executor_drivers.py`, in part.
- **B6.** The shell gets the driver a document names from one module, so no step names a driver.
  Code: `shuttle/shell/the_driver.py`. Record: `docs/runs.md`.
  Check: `tests/by_value/test_executor_drivers.py`, in part.
- **B7.** A driver asks for its run-area setup as data; the core turns it into a plan and the shell carries it out.
  Code: `shuttle/core/run_area.py`, `shuttle/shell/set_up_run_area.py`. Record: `docs/boundary.md`.
  Check: `tests/by_value/test_run_area.py`, in part.
- **B8.** A line of the executor tool's output is untrusted: a driver reads it with one reader, which returns a JSON object or nothing.
  Code: `shuttle/core/line_reader.py`. Record: `none`.
  Check: `tests/by_value/test_line_reader.py`, `tests/by_value/test_drivers_read_lines_one_way.py`.

## The boundary

- **B9.** A scope is stopped by name, seen empty and asked why it ended, and its name can be found again.
  Code: `shuttle/shell/scoped_run.py`, `shuttle/core/scope_names.py`. Record: `docs/decisions/0002-the-boundary-is-a-scope-around-bubblewrap.md`.
  Check: `tests/by_value/test_scoped_run.py`, `tests/by_value/test_scope_names.py`.
- **B10.** The time limit has one owner, the scope; the wait keeps no deadline of its own.
  Code: `shuttle/core/boundary.py`, `shuttle/shell/wait_for_the_end.py`. Record: `docs/decisions/0002-the-boundary-is-a-scope-around-bubblewrap.md`.
  Check: `tests/by_value/test_waiting.py`, in part.
- **B11.** What the executor sees is hidden unless declared; of the host's files it writes the run area and, unless the document says not, the place.
  Code: `shuttle/core/boundary.py`, `shuttle/core/refusals.py`. Record: `docs/decisions/0001-the-reach-is-hidden-unless-declared.md`.
  Check: `tests/boundary/test_reach.py`, `tests/boundary/test_changes_to_place.py`, `tests/by_value/test_refusals.py`.
- **B12.** A memory cap is held by the scope, and a document naming one is refused where the machine cannot hold it.
  Code: `shuttle/core/boundary.py`, `shuttle/core/refusals.py`. Record: `docs/decisions/0004-a-run-can-carry-a-memory-cap.md`.
  Check: `tests/by_value/test_memory_limit.py`.
- **B13.** A new git command of Shuttle's own runs in the environment `git_environment` in `shuttle/core/place.py` builds, never the caller's.
  Code: `shuttle/core/place.py`, `shuttle/world/git.py`. Record: `shuttle/core/place.py`.
  Check: `tests/by_value/test_place.py`, `tests/by_value/test_fingerprints_flow.py`, in part.

## The run area

- **B14.** A statement is copied to the document's location only if `stop_is_confirmed` holds and the location's parent resolves as it did at the start.
  Code: `shuttle/shell/move_kept_files.py`, `shuttle/core/statement.py`, `shuttle/core/steps.py`. Record: `docs/records.md`.
  Check: `tests/by_value/test_statement.py`, `tests/by_value/test_a_call_that_may_still_be_writing.py`, in part.
- **B15.** A new step removes nothing in the place; the setup call removes one name Shuttle chose, through a handle held before the call.
  Code: `shuttle/shell/setup_call.py`. Record: `docs/decisions/0003-one-run-is-one-session-and-a-fix-is-a-new-run.md`.
  Check: `tests/by_value/test_closing_call.py`, in part.
- **B16.** A run removes another run's area only when the area is shown to be Shuttle's, its lock is free and no scope of that run is active.
  Code: `shuttle/core/sweep.py`, `shuttle/shell/sweep_run_areas.py`. Record: `docs/decisions/0005-a-run-sweeps-the-areas-of-runs-that-are-gone.md`.
  Check: `tests/by_value/test_sweep.py`.
- **B32.** A new check of whether everything the executor started was seen to have stopped calls `stop_is_confirmed` in `shuttle/core/steps.py`.
  Code: `shuttle/core/steps.py`. Record: `none`.
  Check: `tests/by_value/test_step_table.py`, `tests/by_value/test_a_call_that_may_still_be_writing.py`, in part.

## Calls and delivery

- **B17.** A run is one session of at most three calls, and a fix is a new run with a new request id.
  Code: `shuttle/core/parts.py`. Record: `docs/decisions/0003-one-run-is-one-session-and-a-fix-is-a-new-run.md`.
  Check: `tests/by_value/test_refusal_flow.py`, in part.
- **B18.** A delivery branch is written by one update that names the value the branch must have.
  Code: `shuttle/shell/delivery.py`, `shuttle/core/delivery.py`. Record: `docs/boundary.md`.
  Check: `tests/by_value/test_delivery_step.py`, `tests/command/test_delivery.py`.

## Records

- **B19.** A record is whole or absent and is written once; in one records folder the first claim of a request id wins.
  Code: `shuttle/shell/records.py`. Record: `docs/records.md`.
  Check: `tests/by_value/test_records.py`.
- **B20.** Each receipt field is a state and a value, so "looked and found nothing" differs from "could not look".
  Code: `shuttle/core/pairs.py`. Record: `contract/README.md`.
  Check: `tests/by_value/test_receipt.py`.
- **B21.** The values the published shapes allow come from tables in the code and in `shuttle/data/`; a changed shape takes a new version.
  Code: `shuttle/core/fixed.py`, `shuttle/data`, `shuttle/core/drivers/table.py`. Record: `contract/README.md`, `docs/records.md`.
  Check: `tests/by_value/test_contract_lock.py`, in part.
- **B22.** The run form's exit code is decided from the receipt of the record it wrote and nothing else; when it wrote none, the code is 1.
  Code: `shuttle/core/exit_codes.py`. Record: `docs/records.md`.
  Check: `tests/by_value/test_run_exit_code.py`, in part.
- **B23.** The executor's output, final message and session record are kept unedited where it cannot see them.
  Code: `shuttle/core/evidence.py`, `shuttle/shell/move_kept_files.py`. Record: `docs/decisions/0006-a-run-keeps-its-evidence.md`.
  Check: `tests/by_value/test_kept_evidence.py`, in part.

## Refusals

- **B24.** Input, gate and pool checks give nothing or a reason, step and text; a driver's, a reason and line. A new check: shell gathers, core judges.
  Code: `shuttle/core/refusals.py`, `shuttle/shell/input_checks.py`, `shuttle/core/drivers/interface.py`. Record: `docs/runs.md`.
  Check: `tests/by_value/test_refusals.py`, in part.
- **B25.** The check form makes a run's document, input, driver, pool, gate, request id and set-up source checks, and launches no executor.
  Code: `shuttle/shell/check_form.py`. Record: `docs/runs.md`.
  Check: `tests/by_value/test_refusal_flow.py`, `tests/command/test_refusals.py`, in part.
- **B31.** A new check of whether a resolved path is a folder or below it calls `inside_folder` in `shuttle/core/refusals.py`.
  Code: `shuttle/core/refusals.py`. Record: `none`.
  Check: `tests/by_value/test_refusals.py`, in part.

## Pools and lost runs

- **B26.** A limit on runs at once is a lock held per slot, set by a file root owns at a path no caller can move.
  Code: `shuttle/core/pools.py`, `shuttle/world/pools.py`. Record: `docs/decisions/0007-a-limit-on-runs-at-once-is-a-lock-per-slot.md`.
  Check: `tests/by_value/test_pools.py`, `tests/boundary/test_pool_slots.py`.
- **B27.** A paced pool is judged from a saved quota reading against an even burn of the weekly window.
  Code: `shuttle/core/quota.py`. Record: `docs/decisions/0008-a-pool-can-be-paced-against-an-even-weekly-burn.md`.
  Check: `tests/by_value/test_quota.py`, in part.
- **B28.** A run holds a lock from its claim to its record; a free lock with a request record and no outcome record is how a lost run is told.
  Code: `shuttle/shell/liveness.py`, `shuttle/core/status.py`. Record: `docs/decisions/0009-a-run-holds-a-liveness-file-in-the-records-folder.md`.
  Check: `tests/by_value/test_status_form.py`.

## Time and names

- **B29.** Observing, moving kept files and tear-down are each bounded in time; the world's operations then refuse one left behind.
  Code: `shuttle/shell/bounded.py`. Record: `docs/runs.md`.
  Check: `tests/by_value/test_phase_limits.py`.
- **B30.** File names are data: a new function in `checks/` that takes a name is registered for the names table and shows it with `escape_name`.
  Code: `checks/names.py`, `tests/hostile/registry.py`. Record: `CODING_STANDARDS.md`.
  Check: `tests/by_value/test_names_table.py`, `tests/by_value/test_name_functions.py`, in part.
