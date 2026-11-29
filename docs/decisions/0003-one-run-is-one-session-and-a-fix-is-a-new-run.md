# One run is one session, and a fix is a new run

Status: accepted, 2026-11-24; amended 2026-11-29 (see "Amendment: one run may take two calls"; built by the change that added it) and again by the change that adds the setup call (see "Amendment: a setup call opens the session"; the commit is to be named here when it lands). Partly built as of `main` at `71aa930`: a run starts one executor and ends with it, and a request id is used once. Not built: anything that hands a fix run what it needs.

## Context

The earlier way of working kept an agent open between rounds and fixed things in the same session. That practice was moved away from; what went wrong with it is not recorded beyond the design's statement that long sessions linger between rounds and report on their own work in prose, and that a caller could not tell how a run ended, what it changed, or whether anything it started was still alive.

## Decision

One run starts one executor and ends with it (the tool is started once per call, at most three times in a run: the amendments below say when); nothing stays open between runs. A fix round after a run is a new run, handed what it needs, and no agent is kept open between rounds. A run with a used request id is refused, so a fix run takes a new id.

Built as of `71aa930`:

- A run starts one executor through one command and writes its records (`README.md`), and the boundary stops everything the executor started.
- The run area is removed whole at every ending the command lives to see. A run area left by a Shuttle that was killed hard is removed by a later real run's sweep ([0005](0005-a-run-sweeps-the-areas-of-runs-that-are-gone.md)).
- The Codex driver starts the tool in its exit-when-done `exec` mode with the instruction on standard input. It copies in only what the tool needs; the tool's history, sessions and caches are left behind because they are never named. Nothing in Shuttle resumes a tool's earlier session.
- The run's own session record is kept as evidence only, in the records folder, and nothing hands it to a later run ([0006](0006-a-run-keeps-its-evidence.md)). The caller's own sessions are never copied into a run; so a fix run is still a new run with no earlier session.
- A final message that is a question ends the run as "ended by itself", with the statement "wrong shape" and the question kept as the receipt's `waiting_question`. The input document requires `thread` and `round`, which are copied unchanged into every record's header.

Not built: handing a fix run what it needs. The round and the loop are not Shuttle's; joining a build run to its judge run is out of scope. How a caller knows what a fix run must be handed is not decided.

## Amendment: one run may take two calls

A run is one session that may take two calls (one when the closing call is not made), and no session outlives its run. This amendment is not part of the list built as of `71aa930` above. A kind that takes a closing call, on a driver that declares it can resume, makes the instruction call and then, after the closing freeze, a closing call that resumes the same session; its reply is the statement. Both calls are made inside the one run, before the run area is removed, and the tool's session record is the run's own, kept as evidence ([0006](0006-a-run-keeps-its-evidence.md)). What this does not change: a fix after a run is still a new run with a new request id and no earlier session; nothing resumes a session of an earlier run, the caller's own sessions are never copied in, and nothing is left running after the run's end (each call has its own scope, stopped by name and seen empty).

Why a second call at all. A statement asked for in the same message as the work was written by an agent that was also doing the work, and in the single call the framework's reporting rules travelled with the caller's instruction. Asking at the close keeps the instruction to what the caller wrote, and asks for the statement after Shuttle has frozen the place, so it can be about exactly the state the receipt fingerprints. The second call is made with the place read-only, so it cannot keep working while it is supposed to be answering, and it is told that no more work is wanted.

What was decided, and why:
- The session is resumed by the id the first call's own output gave, and by no other name. With no id the second call is not made; a fresh session would answer about work it never saw, and "the last session" could be another run's.
- The second call is skipped only when the session cannot be asked (the tool never started, the run was stopped or passed a limit, a vendor limit was reached) and, because it makes the statement about a frozen place, when the place was not frozen. An instruction that failed by itself is still followed by it: the statement is most wanted then.
- A closing call that cannot be made or fails leaves the work standing, and the receipt says the statement is absent and why. The ending stays the instruction's: it says how the work ended, the closing part says how the report did. The one exception is a stop from outside, which is `stopped_from_outside` wherever it lands.
- Resuming is a capability a driver declares, and which kinds take the call is data. A driver that cannot resume, and every other kind, keeps the single call, and the receipt says how the statement was asked for.
- The second call has its own time limit, one fixed value, because the first call's limit is the caller's and the second is the framework's. No caller can set it.

Not decided here: what the tokens of each part are (the tool reports a running total, and the receipt's token fields read the instruction call's own stream only), a call before the instruction, and whether a second driver resumes the same way.

## Amendment: a setup call opens the session

A run is one session that may take three calls (one, two or three, by kind and driver), and no session outlives its run. A kind that takes a setup call, on a driver that declares it can resume, opens the session with a setup call, sent before the instruction. The instruction call then resumes that session by the id the setup call's own output gave, and its sent text is the caller's instruction, byte for byte. The closing call is as the first amendment says, resuming the same session. What this does not change: a fix after a run is still a new run with a new request id and no earlier session; nothing resumes a session of an earlier run; the caller's own sessions are never copied in; and nothing is left running after the run's end (each call has its own scope, stopped by name and seen empty).

Why a setup call at all. Before it, the framework's own rules (where the references are, that they win, that the executor cannot commit) travelled with the caller's instruction, so what the agent was sent was not what the caller wrote; and nothing showed, before the work was spent, that the agent could do what the kind needs. The setup call carries the rules, asks the agent to restate them, and asks it to carry out the readiness checks of the kind through its own tools; Shuttle decides each check itself and ends the run before the instruction when one does not hold.

What was decided, and why:
- Which kinds have a setup call, and which checks each has, is data (`shuttle/data/kinds_with_setup_call.txt`); the wording of the setup call and of the closing call is data owned by the driver (`shuttle/data/codex_wording.txt`); resuming remains a capability a driver declares. Reason: the same as for the closing call: a new kind, or a second driver, is a change of data.
- The checks are decided by what Shuttle observed and carried in the run's state, never by what is at a path in the run area and never by the agent's say-so. The run area is writable by the executor, so nothing Shuttle makes there is read back: the command check reads the call's own event stream, the reference check compares the reply with the value Shuttle holds, and the write check looks at one name in the place through a handle on the place's top folder that Shuttle took before the call. The agent's own report of each check is kept beside Shuttle's result and relied on for nothing else. Reason: the statement had been taken from whatever was at a path in the run area, and the executor can write anywhere in it; the rule that followed is that Shuttle relies on a file from the run area only when it made the path fresh while no executor existed, only that call ran while it was written, and it reads it after that call's box is seen empty, and what it judges is its own copy outside the executor's reach. Here no file of the run area is read at all.
- The one removal. The file the write check asks for has to be in the place, because writing in the run area would not show that the agent can write where the work happens. Shuttle removes exactly that one name, in the place's top folder, through the held handle (no path walked again, no link followed at any step), only after the box is seen empty and only if the name is an ordinary file; anything else there is left as it is and the check fails. The place is then compared with its opening fingerprint whenever the call's box was seen empty, so a miss, or anything else the setup call left, ends the run, and a run that ends for another reason still shows what the comparison found. Rejected: writing the file in the run area (no removal, but it proves less); asking the agent to remove its own file (Shuttle then observes nothing first-hand); not removing and accepting a changed place (every run would end). Reason for the care: a step that clears or removes a path an executor controls can follow a link the executor planted, and so delete outside the area; a removal is therefore never made at a path walked again, and there is exactly one.
- A wrong-shaped setup reply is recorded (`setup_part.answer`) and the run goes on; a failed check, a place that differs, no session id from the setup call's own output and the run's limit passing during the call each end the run before the instruction. Reason for the first: a formatting slip is not being unable to do the work, and there are no real setup replies yet to show how often it happens; stopping on it is a small change once the receipts show the rate. The restatement in the reply is kept and never judged.
- The tool's own output-shape enforcement is not used for any call. Reason: enforcement would hide the signal that an agent did not follow the shape it was told.
- The setup and instruction calls fall under the one limit of the run (the instruction call's scope has what the setup call left), and the closing call keeps its own fixed limit.

Choices made in the build that the decision did not settle:
- The setup call and the instruction call of a run of three parts are captured into private folders in the records folder, as the closing call is, so that Shuttle writes nothing in the run area once an executor has run there. The instruction call of such a run is therefore not given a final-message file: its reply is the last agent message of its own event stream.
- The writing check is asked only when the run allows changes to the place (a box with the place read-only could never hold it); a check not asked is not mentioned, looked at or removed, and the receipt says it was not asked and why. Rejected: asking it anyway, which would end every such run.
- A check Shuttle could not look at reads as not held (`cannot tell` on the receipt), and ends the run, since readiness is then not known.
- A reply that is wrong-shaped but gives the reference's value still holds the reading check; only that one field of it is read.
- The reading check's file is made in the run area before any executor exists, not in a new read-only folder bound into the box.
- The reasons added to the fixed lists are one for each check (`readiness_<check>_failed`), `place_changed_by_setup`, `place_not_compared_after_setup`, `no_session_id_from_setup`, `setup_limit_passed` and `setup_call_not_made`; the ending is `could_not_start` with the failed step `setup_call`, except that a box not seen empty is `execution_failed` with `stop_not_confirmed`, as for any call. The record version is 8.

Not decided here: the token figures of each part, the question versions, new fields of the statement, a caller's override of any limit, and the `judge` kind in three parts. No real Codex run has made a setup call: the setup text, the checks and the shape of the reply are shown only against a stand-in tool.

## Alternatives considered

- **Keep the builder open between rounds and fix there.** Not taken; it is the practice being left. Why it was a problem is not recorded beyond the Context. A case for it was made before the decision: continuing the same session is cheap and keeps context, and suits a narrow fix round, while a fresh session suits a case where the earlier attempt's framing was the problem. After the decision, the holder of that view agreed with the decision on cost grounds: with a record to start from, a narrow fix round is a new run handed the gap, and the price is that each run re-reads its input.
- **Resume the tool's own earlier conversation.** From a reading of the Codex CLI source (gathered by helper agents, checked only through the paths they cited, and not run), Codex has a resume command. Whether it was weighed is not recorded. The original decision did not use it; the amendment uses it inside one run only, never across runs.
- **A service that supervises long-lived agents.** Not taken: one command is one run, and nothing stays in the background. Beyond the reasons here, no reason is recorded.

## Consequences

- Each fix run starts without the earlier run's context, and each run re-reads its input. No source says the records Shuttle writes are enough for a caller to hand over what the next run needs, and Shuttle does not do the handing.
- With an empty tool home, Codex rebuilds about 39 MB of caches each run (a figure from the Codex driver prototype). The driver starts with an empty tool home except what it copies in.
- A run cannot ask a human and carry on. In the first version "asked for a human" is not reachable as an ending: a tool that waits ends as "time limit", and a tool that exits with a question as its last message ends "ended by itself". One report of a set of probes (not re-run) found that Codex in non-interactive mode never showed an approval prompt, and that a tool whose endpoint was unreachable did not end by itself in 90 seconds.
- A used request id cannot be reused, so a retry needs a new id.
- It rules out an agent kept alive between requests, and any interactive exchange with one run.
- The word "session" comes from the proposal that led to this decision. It is also a vendor's word for what an agent executor has. Shuttle's `GLOSSARY.md` has no entry for a run or a session, and the code does not use the word for what a run is.
