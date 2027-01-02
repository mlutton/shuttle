# Decision records

A record here says why something in Shuttle is the way it is: the context, what was decided, what else was considered and why it was not taken, and what the decision costs. Each is a short rendering of the maintainers' decision notes.

The maintainers' notes are the source for the reasons. A correction is a pull request here; the maintainers carry an accepted correction back to the notes, and the record is rendered again from them. A record states its own status: what of it is built as of a named commit of `main`. That part is checked against the repository and goes stale as the code changes.

Where the notes say a reason was not recorded, the record says so; it does not supply one.

Records 0007 to 0010 were written with the change they record. Records 0001 to 0006 were last rendered on 2026-11-28, against `main` at `71aa930`; records 0002, 0003 and 0004 were amended on 2026-11-30 (see each one's amendment section), and record 0002 again on 2026-12-12 ("Amendment: the scope tool is told not to expand `$`"), which the maintainers are to carry back to their notes. Record 0006 was amended on 2026-12-16 ("Amendment: a run killed hard keeps nothing of its run area"), which the maintainers are to carry back too. Record 0002 was amended on 2026-12-26 ("Amendment: the stop and status forms are built"), to be carried back as well. Record 0008 was amended on 2027-01-01 ("Amendment: every report counts until its own reset"), which the maintainers are to carry back to their notes. Records 0002 and 0001 were amended on 2027-01-01 ("Amendment: a run with an endpoint has a network of its own"), which the maintainers are to carry back to their notes.

- [0001](0001-the-reach-is-hidden-unless-declared.md): the executor's reach is hidden unless declared.
- [0002](0002-the-boundary-is-a-scope-around-bubblewrap.md): the boundary is a systemd user scope around bubblewrap.
- [0003](0003-one-run-is-one-session-and-a-fix-is-a-new-run.md): one run is one session, and a fix is a new run.
- [0004](0004-a-run-can-carry-a-memory-cap.md): a run can carry a memory cap, held by the scope.
- [0005](0005-a-run-sweeps-the-areas-of-runs-that-are-gone.md): a run sweeps the run areas of runs that are gone.
- [0006](0006-a-run-keeps-its-evidence.md): a run keeps its evidence: the executor's output, standard error, final message and session record.
- [0007](0007-a-limit-on-runs-at-once-is-a-lock-per-slot.md): a limit on runs at once is a lock held per slot, set by a file root owns.
- [0008](0008-a-pool-can-be-paced-against-an-even-weekly-burn.md): a pool can be paced against an even burn of the weekly quota, by a margin in the limits file.
- [0009](0009-a-run-holds-a-liveness-file-in-the-records-folder.md): a run holds a liveness file in the records folder, and a killed run is closed as lost.
- [0010](0010-the-sweep-over-records-closes-the-runs-a-killed-shuttle-left-open.md): the sweep over records closes the runs a killed Shuttle left open.
