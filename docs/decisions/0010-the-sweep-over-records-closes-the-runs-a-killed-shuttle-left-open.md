# The sweep over records closes the runs a killed Shuttle left open

Status: accepted, 2026-12-15. Built with the change that adds this record.

## Context

[0009](0009-a-run-holds-a-liveness-file-in-the-records-folder.md) lets `status` close one run that was killed, when someone asks about that run. A caller that never asks leaves the request record without an outcome record for good, and the usage form never counts the run. [0005](0005-a-run-sweeps-the-areas-of-runs-that-are-gone.md) already has a sweep that runs at the start of a run and removes what a gone Shuttle left in the temporary folder; it never writes a record and looks at nothing in the records folder.

## Decision

A sweep over records closes every run whose liveness file has a free lock, by what `settle` of 0009 does for one.

1. **An open request is a name.** A name `<request id>.liveness.json` of a valid id in the records folder is an open request, found by listing the folder's names through the held folder, as the usage form lists. A request record with no liveness file is not open: a Shuttle from before 0009 wrote it, and nothing can tell whether it is alive.
2. **One decision.** For each open request the sweep looks at the file (a regular file the user owns, else ignored), tries its lock without waiting, and decides from what it saw: a lock held by another process is `in_use` and nothing more; a lock it cannot try is left; a file that went before the lock is ignored; a lock it takes gives what `settle` gives (remove the file when an outcome record is there or there is no request record, otherwise write the late record and then remove the file, and leave a request record that is not this id's). The decision is a function of those facts alone (`shuttle/core/open_runs.py`); the shell looks, calls it and acts.
3. **Bounds.** At most 25 open requests are looked at per call, in name order, and at most 2 seconds of the steady clock are spent, checked between requests, never inside one. What was not reached is counted and left for the next call. The sweep keeps no count and no memory between calls.
4. **A run sweeps twice, and never between.** The run form sweeps its records location once before it makes its liveness file, so a stale file of its own id is cleared first, and once after its outcome record is in place and its liveness file removed, and only when it wrote an outcome record. Nothing of another run's is touched while this run's request is open. A records location that passes through the place is not swept: the claim refuses it. A location that is not a folder is left to the claim, which refuses it with its own reason. The sweep never changes the run's ending or exit code and never refuses it: a failure is one line on standard error, and what it closed stays closed.
5. **The sweep form.** `python3 -m shuttle sweep <records folder>` runs the same function and prints one JSON document: `closed` (the ids it closed, in order), `open` (how many requests it looked at whose lock is held), `oldest_open_seconds` (the age of the oldest of those from its request record's header time, or null) and `not_reached`. Exit 0. A folder that cannot be opened, or a look that fails part way, is exit 1 with one line on standard error; what was closed stays closed.
6. **What it removes.** Liveness files, and nothing else: no run area, place, destination, branch or record that exists. It writes only late outcome records.

## Alternatives considered

- **A timer.** Not taken: nothing here fires on its own, and a function called at set points of a run needs no state.
- **Sweep between a run's claim and its outcome.** Not taken: a sweep there would take locks while this run's request is open, and the work it does is the work of another run.
- **No bound.** Not taken: a records folder of many thousands of killed runs would hold a run's start for as long as it takes to close them.
- **Close requests with no liveness file after an age.** Not taken, for the reason 0009 gives: an age is a number to tune and wrong for a long run.

## Consequences

- A killed run is closed as lost by the next run that starts or ends in the same records folder, or by the sweep form, not only by `status`. A folder nobody runs in or sweeps keeps its open requests.
- A run's start and end each spend at most 2 seconds of the clock, and at most 25 requests, on the sweep. More than 25 dead runs take more than one call to close.
- The run's own file is removed before the sweep after its outcome record. If that removal failed, the file is seen as one more open request: held, if this process still holds it.
- A live run of another id is counted in `open` and never touched.
