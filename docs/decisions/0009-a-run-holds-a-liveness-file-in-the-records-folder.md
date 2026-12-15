# A run holds a liveness file in the records folder, and a killed run is closed as lost

Status: accepted, 2026-12-15. Built with the change that adds this record: the liveness file, `settle` and the status form. The sweep over records, which calls `settle` for every open request, is [0010](0010-the-sweep-over-records-closes-the-runs-a-killed-shuttle-left-open.md).

## Context

A run killed hard (a `kill -9`, an out-of-memory kill) leaves a request record and no outcome record, and nothing says so. The caller cannot tell it from a run that is still going. [0005](0005-a-run-sweeps-the-areas-of-runs-that-are-gone.md) already tells a gone Shuttle from a live one by a lock, so the lock of 0005 was the first thing to use. It does not serve:

- It is made at the run area's set-up, which comes after the claim of the request id, so a run killed between the claim and set-up has a request record and no lock.
- It sits in the temporary folder, which a command that is given a records folder and a request id is not given.
- Its name carries the run's own part, but the part is not in a form a later command can use to find the folder, and the request record holds it only for a reader who knows to look.
- It is removed at tear-down, before the outcome record is written, so a run between the two looks gone and would be closed as lost while it is still writing its record.

## Decision

A run makes a liveness file, `<request id>.liveness.json`, in the records folder, which every form is given.

1. **Made at the claim.** The run makes and locks the file (the way the run area's lock is made) just before it links the request record into place, after the refusal for a records location that passes through the place (nothing is written for that, the new file included). It holds the lock until its outcome record is written. A killed run leaves the file with a free lock. The file holds nothing that is read.
2. **Removed after the outcome record.** The run removes the file while it still holds the lock, after its last step and after the outcome record is linked into place, on every path including a refused run (only a file this run made). Removing it before would let `status` close the run as lost first, and the run's own write would then lose. When the outcome record could not be written the file is left, with its lock released at exit, so a later `status` closes the run as lost, which is true.
3. **A taken name is settled once.** When the file's name is taken, the run settles that id (item 5) and tries once more. A second refusal is the claim's `request_id_used`, as before. Any other failure to make the file is read as the claim's `unusable`.
4. **The status form.** `python3 -m shuttle status <records folder> <request id>` answers `running`, `ended` or `lost`, exit 0, or refuses, exit 1, with nothing written. It looks at the outcome record, the request record, the liveness file and then the lock, in that order, and decides from those facts alone. A lock held by another process is `running`, whatever the run is doing: its closing freeze and its delivery are inside its life. A lock it can take is a run that is gone. If the file or its lock goes after the first look, it looks at the outcome record once more, which is where the other closer's record is; no record then is a refusal. A guard that cannot establish the fact refuses.
5. **`settle`.** With the lock taken: when an outcome record is there, or there is no request record, remove the file; otherwise write the late outcome record the way every record is written (the first one wins, so a record that appeared meanwhile stands) and then remove the file while still holding the lock. A request record whose header names another id is not closed. The late record is an ordinary outcome record: the request record's header with the outcome type, a new record id, the time and the current record version, the ending `execution_failed` with reason `lost`, the failed step `cannot tell` and every other field `cannot tell`. It adds a record and ends nothing.

## Alternatives considered

- **Use 0005's lock.** Not taken, for the four reasons above.
- **A process id in the record.** Not taken for the reason 0005 gives: ids are reused.
- **An age threshold on the request record's time.** Not taken: a number to tune, and wrong for a long run.
- **Close a run as lost from the run area's sweep.** Not taken: that sweep removes areas and never writes a record, and it runs only at a run's start, in the temporary folder.
- **Say `lost` without writing a record.** Not taken: a second caller, or the usage form, would then see a request with no outcome and could not tell it from a live one. The late record makes the answer the same for every later reader.

## Consequences

- A run killed between making the file and linking the request record leaves a file with no request record. The next run of the same id, or `status` once a request record exists, removes it; one with no request record and no later run stays until then.
- A request record written by a Shuttle from before this change has no liveness file. `status` refuses it: it cannot tell a run that is gone from one that is not.
- The record `status` writes is the only record Shuttle writes for a run it did not make. The usage form counts it as a completed run whose token fields are `cannot tell`.
- Two callers closing the same run at once leave one record. The one that finds the lock held by the other answers `running`, which it cannot tell apart from a live run; asking again answers `lost`.
- The lock is on a regular file in the records folder; a records folder on a filesystem without `flock` would fail every run at its claim, as a temporary folder would for 0005.
