# Shuttle building blocks

The patterns this repository's code reuses. A change follows them, or says in its pull request why it departs; a rule changes by its own pull request.
`Code:` is where the pattern lives. `Record:` is the file that states the rule or its reason, or `none`. `Check:` is how the rule is held: a test or
check (`in part` when it holds only part of the rule), `review` when only a reader can judge it, or `none yet` with what could hold it.

## Layers

- **B1.** Decisions are pure functions over plain data: the core reads no file, clock, environment or process.
  Code: `shuttle/core/decisions.py`. Record: `CODING_STANDARDS_SHARED.md`.
  Check: `tests/by_value/test_rules.py`, in part.
- **B2.** The shell orchestrates a run through the operations it is handed, and hands every decision to the core.
  Code: `shuttle/shell/run.py`, `shuttle/world/real.py`. Record: `CODING_STANDARDS_SHARED.md`.
  Check: `tests/by_value/test_rules.py`, in part.
- **B3.** The steps of a run and their order are written once in the core; the shell binds a function to each name.
  Code: `shuttle/core/steps.py`. Record: `none`.
  Check: `tests/by_value/test_step_table.py`, in part.
- **B4.** Only the scope module is handed the means to start a scoped process; other shell code asks it.
  Code: `shuttle/shell/scoped_run.py`, `shuttle/shell/cli.py`. Record: `docs/decisions/0002-the-boundary-is-a-scope-around-bubblewrap.md`.
  Check: `tests/by_value/test_only_the_scope_module_starts_a_scope.py`.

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
- **B8.** A line of a tool's output is untrusted: one reader returns a JSON object or nothing, and never raises.
  Code: `shuttle/core/line_reader.py`. Record: `none`.
  Check: `tests/by_value/test_line_reader.py`, `tests/by_value/test_drivers_read_lines_one_way.py`.

## The boundary

- **B9.** A scope is stopped by name, seen empty and asked why it ended, and its name can be found again.
  Code: `shuttle/shell/scoped_run.py`, `shuttle/core/scope_names.py`. Record: `docs/decisions/0002-the-boundary-is-a-scope-around-bubblewrap.md`.
  Check: `tests/by_value/test_scoped_run.py`, `tests/by_value/test_scope_names.py`.
- **B10.** The time limit has one owner, the scope; the wait keeps no deadline of its own.
  Code: `shuttle/core/boundary.py`, `shuttle/shell/wait_for_the_end.py`. Record: `docs/decisions/0002-the-boundary-is-a-scope-around-bubblewrap.md`.
  Check: `tests/by_value/test_waiting.py`, in part.
- **B11.** What the executor sees is hidden unless declared, and a document can make nothing writable.
  Code: `shuttle/core/boundary.py`, `shuttle/core/refusals.py`. Record: `docs/decisions/0001-the-reach-is-hidden-unless-declared.md`.
  Check: `tests/boundary/test_reach.py`, `tests/by_value/test_refusals.py`.
- **B12.** A memory cap is held by the scope, and a document naming one is refused where the machine cannot hold it.
  Code: `shuttle/core/boundary.py`, `shuttle/core/refusals.py`. Record: `docs/decisions/0004-a-run-can-carry-a-memory-cap.md`.
  Check: `tests/by_value/test_memory_limit.py`.
- **B13.** No command from any git configuration runs in Shuttle's own git work.
  Code: `shuttle/core/place.py`, `shuttle/world/git.py`. Record: `docs/boundary.md`.
  Check: `tests/command/test_fingerprints.py`, `tests/by_value/test_place.py`, in part.

## The run area

- **B14.** A statement is copied to the document's location only if the stop is confirmed and the location's parent resolves as it did at the start.
  Code: `shuttle/shell/move_kept_files.py`, `shuttle/core/statement.py`. Record: `docs/records.md`.
  Check: `tests/by_value/test_statement.py`, in part.
- **B15.** The one removal Shuttle makes in the place is one name it chose, through a handle held before the call.
  Code: `shuttle/shell/setup_call.py`. Record: `docs/decisions/0003-one-run-is-one-session-and-a-fix-is-a-new-run.md`.
  Check: `tests/by_value/test_closing_call.py`, in part.
- **B16.** A run removes another run's area only when it shows the area is Shuttle's and that nothing is using it.
  Code: `shuttle/core/sweep.py`, `shuttle/shell/sweep_run_areas.py`. Record: `docs/decisions/0005-a-run-sweeps-the-areas-of-runs-that-are-gone.md`.
  Check: `tests/by_value/test_sweep.py`.

## Calls and delivery

- **B17.** A run is one session of at most three calls, and a fix is a new run with a new request id.
  Code: `shuttle/core/parts.py`. Record: `docs/decisions/0003-one-run-is-one-session-and-a-fix-is-a-new-run.md`.
  Check: `tests/by_value/test_refusal_flow.py`, in part.
- **B18.** A delivery branch is written by one update that names the value the branch must have.
  Code: `shuttle/shell/delivery.py`, `shuttle/core/delivery.py`. Record: `docs/boundary.md`.
  Check: `tests/by_value/test_delivery_step.py`, `tests/command/test_delivery.py`.

## Records

- **B19.** A record is whole or absent and is written once; the first claim of a request id wins.
  Code: `shuttle/shell/records.py`. Record: `docs/records.md`.
  Check: `tests/by_value/test_records.py`.
- **B20.** Each receipt field is a state and a value, so "looked and found nothing" differs from "could not look".
  Code: `shuttle/core/pairs.py`. Record: `contract/README.md`.
  Check: `tests/by_value/test_receipt.py`.
- **B21.** The values a record or document may hold are listed once, and adding one changes the version.
  Code: `shuttle/core/fixed.py`. Record: `docs/records.md`.
  Check: `tests/by_value/test_contract_lock.py`, in part.
- **B22.** The run form's exit code is decided from the written receipt and nothing else.
  Code: `shuttle/core/exit_codes.py`. Record: `docs/records.md`.
  Check: `tests/by_value/test_run_exit_code.py`, in part.
- **B23.** The executor's output, final message and session record are kept unedited where it cannot see them.
  Code: `shuttle/core/evidence.py`, `shuttle/shell/move_kept_files.py`. Record: `docs/decisions/0006-a-run-keeps-its-evidence.md`.
  Check: `tests/by_value/test_kept_evidence.py`, in part.

## Refusals

- **B24.** A check returns nothing or a refusal of a reason, a failed step and one line; the core judges, the shell gathers.
  Code: `shuttle/core/refusals.py`, `shuttle/shell/input_checks.py`. Record: `docs/runs.md`.
  Check: `tests/by_value/test_refusals.py`, in part.
- **B25.** The check form runs every check a run would make before launch, and launches no executor.
  Code: `shuttle/shell/check_form.py`. Record: `docs/runs.md`.
  Check: `tests/by_value/test_refusal_flow.py`, `tests/command/test_refusals.py`, in part.
- **B31.** Whether a resolved path is a folder or below it is answered by one function, `inside_folder` in `shuttle/core/refusals.py`; a new check calls it.
  Code: `shuttle/core/refusals.py`. Record: `none`.
  Check: `tests/by_value/test_refusals.py`, in part.

## Pools and lost runs

- **B26.** A limit on runs at once is a lock held per slot, set by a file root owns at a path no caller can move.
  Code: `shuttle/core/pools.py`, `shuttle/world/pools.py`. Record: `docs/decisions/0007-a-limit-on-runs-at-once-is-a-lock-per-slot.md`.
  Check: `tests/by_value/test_pools.py`, `tests/boundary/test_pool_slots.py`.
- **B27.** A paced pool is judged from a saved quota reading against an even burn of the weekly window.
  Code: `shuttle/core/quota.py`. Record: `docs/decisions/0008-a-pool-can-be-paced-against-an-even-weekly-burn.md`.
  Check: `tests/by_value/test_quota.py`, in part.
- **B28.** A run holds a lock while it lives, and a free lock with no outcome record is how a lost run is told.
  Code: `shuttle/shell/liveness.py`, `shuttle/core/status.py`. Record: `docs/decisions/0009-a-run-holds-a-liveness-file-in-the-records-folder.md`.
  Check: `tests/by_value/test_status_form.py`.

## Time and names

- **B29.** Observing, moving kept files and tear-down are each bounded in time; one left behind is refused any new operation.
  Code: `shuttle/shell/bounded.py`. Record: `docs/runs.md`.
  Check: `tests/by_value/test_phase_limits.py`.
- **B30.** File names are data: a name is made into one line of text that cannot be misread before it is shown.
  Code: `checks/names.py`. Record: `CODING_STANDARDS.md`.
  Check: `tests/by_value/test_names_table.py`, in part.
