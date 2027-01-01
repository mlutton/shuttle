# Shuttle

The words for what a Shuttle run starts, what it can reach and what it leaves behind.

## Language

### Reach and boundary

**Reach**:
What the executor can see and write. Any path in it is writable (the executor can read and change it), read-only (it can read and not change it) or hidden (it cannot see it).
_Avoid_: isolation (it names the goal; reach names the thing listed, tested and printed)

**Scope**:
The group that holds everything a run starts; it owns the run's lifetime and its limits. A gate and the closing freeze run in a scope with no box.
_Avoid_: boundary or box, for the scope alone

**Box**:
Where the reach is applied.
_Avoid_: boundary or scope, for the box alone

**Strict box**:
A box a run document asks for in which no further user namespace can be made.
_Avoid_: sandbox, for a strict box

**Boundary**:
The scope and the box together, around the executor.
_Avoid_: scope or box, for the two together

### What a run is made of

**Step**:
One of the ordered actions of a run. It runs or is skipped according to what earlier steps found,
and its failure becomes a fact of the run.

**Executor**:
The program a run exists to run: an AI coding agent or a plain command.

**Gate**:
A command that must answer yes before the executor starts.

**Closing freeze**:
A fixed snapshot of the place's files, taken once the executor has ended.

**Setup call**:
The first call of a run of three parts: the rules of the run, a request to restate them and the readiness checks of the kind, sent before the instruction. Shuttle decides each check from what it observed, and the run ends before the instruction if one failed, the place changed, the call gave no session id or the run's limit passed. Its reply (a restatement and the check results) is kept and its shape recorded; a wrong shape does not stop the run. A run of one call has no setup call.

**Closing call**:
The last call of a run of three parts (or the second of a run of two calls, for a kind with no setup call): after the closing freeze, the same session is asked again, with the place read-only, and its reply is the statement. The instruction call before it is the caller's text alone; its reply is the caller's answer. A run that makes one call has no closing call.
_Avoid_: closing questions or retro (the call asks for the statement and nothing else), and session, for what a run is (a run is one command; the session is the tool's, and it lasts for the run's calls only)

**Driver**:
What Shuttle uses to start one kind of executor, set up what it needs and read what it left behind.

**Place**:
The caller's linked working copy of its repository, made for one run; it is the executor's working directory.

**Destination**:
Where a request says a run's changes are to go: nowhere (when it names none), a branch of the repository named from the request id, or a branch the request names. A named branch takes only the changes of a run that ended by itself.

**Statement**:
What the executor says about its work at the end of a run, in the shape the request carried. Shuttle keeps it and judges its shape, and reads no field of it. A kind of run that expects none has none.

**Run area**:
A private folder made for one run, holding what the executor needs that is not the place.

**Lock**:
The file beside a run's run area (the area's name and `.lock`) and the exclusive hold its Shuttle keeps on it for the whole run. The kernel lets go of the hold when the process ends, however it ends, so a free lock is how a later run knows the run's Shuttle is gone.
_Avoid_: lock file, for the hold

**Pool**:
The runs whose executor is of one kind, counted together against the host's limit on runs at once. A driver declares its pool; the command driver has none.
_Avoid_: queue (a run over the limit is refused, not held)

**Pace**:
How fast a pool uses the vendor's weekly quota, compared with an even burn over the window. A pool with a margin in the limits file is refused a run while a saved reading, from a run's report and not past its reset, is ahead of the even burn by more than the margin.
_Avoid_: throttle or rate limit (a paced run is refused, with the seconds to wait where waiting helps, never slowed)

**Slot**:
One file of a pool in the slot folder, held by the lock a run's Shuttle keeps on it while its process lives. Only the lock says it is held.
_Avoid_: slot file, for the hold

**Sweep**:
There are two. The run-area sweep is what a real run does just before it makes its own run area: it removes the run areas of runs whose Shuttle is gone (their lock is free and no scope of the run is active), with their lock files, and a lock file with no area beside it and a free lock; nothing else. The sweep over records closes the runs a killed Shuttle left open in a records folder: for each liveness file whose lock it can take it writes a late outcome record (when a request record has none) and removes the file; nothing else. A run does the second once before it makes its liveness file and once after its outcome record is in place, and the sweep form does it by itself. The check form does neither.
_Avoid_: clean-up or tidy (the tear-down removes a run's own area)

**Stop record**:
A file `<request id>.stop.json` that the stop form puts beside a request record. A run that finds it ends as it does for a signal, with reason `stop_record`. The form kills nothing and the run decides when it sees the file.
_Avoid_: stop file or kill (a stop record asks, the run ends itself)

**Liveness file**:
A file `<request id>.liveness.json` that a run makes in the records folder just before it claims its request id and keeps locked until its outcome record is in place. It holds nothing that is read; only the lock says the run's Shuttle is alive. One left with a free lock and no outcome record is a run that was killed: the status form or the sweep over records closes it with a late outcome record, ending `execution_failed`, reason `lost`. It is not the lock beside a run area, which the run-area sweep reads.
_Avoid_: heartbeat or pid file (nothing is written to it or read from it)

**Record**:
A file Shuttle writes about one run: a request record, an outcome record, the stop record the stop form adds, or the late outcome record the status form or the sweep over records writes for a run that was killed.

**Receipt**:
What an outcome record holds under its header: what Shuttle observed of one run and what the executor said. Each field says how its value is known.

**Ending**:
How a run ended, as one word from a fixed list in the receipt, with a reason beside it where it has one. It does not say whether the work is right.

**Anomaly**:
Something Shuttle saw during a run that an ordinary run never produces, listed in the receipt with a fact that lets it be checked. It is recorded and not judged: it changes neither the ending nor any other field.

**Kept file**:
A file Shuttle copies out of the run area into the records folder, unedited (as the file stands when it is copied), before the tear-down removes the area, named `<request id>.<what>.kept`: the executor's statement, its standard output, its standard error, the final message its tool left and the session record its tool wrote (when there is exactly one). The receipt says where each was kept and its hash. Nothing is removed from a kept file, so it can hold anything the executor printed. A run whose Shuttle was killed hard before the move has none from the run area.
_Avoid_: log or artifact

**Endpoint**:
The one host and TCP port a command or pi request names in `executor.settings.endpoint`.
_Avoid_: server or proxy

**Relay**:
The pair of listeners, one in the box and one outside it in the run's scope, that passes a connection made to the box's loopback port on to the endpoint.
_Avoid_: tunnel or proxy
