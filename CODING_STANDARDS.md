# Coding standards

Read `CODING_STANDARDS_SHARED.md` first: where the two files disagree, the shared file wins. This file holds Shuttle's own rules; it may add a rule or make one stricter, never loosen or contradict one there.

A builder reads the Design sections of both files and the rules its definition names; the rest is read at review. A machine enforces lint, format, types, nesting depth, the import rules between the package's folders, ignore comments for the import ban and the by-value tests' time budget; those are not repeated here. The rules below are judgement: the reviewer answers once each rule in both files, follows as well the rules about the review itself (under the heading "The review" here, "Review" in the shared file), and cites a rule by its bold name.

## Design
- **Humble object in `checks/`.** Adds to the shared **Humble object**: a decision found in a script under `checks/` moves to a tested function.
- **Fail closed.** Stricter than the shared rule on open input: a guard here that cannot read its input refuses; it does not let it through. A guard that cannot establish the fact it guards on refuses, in one line that names what was not done, what could not be established, and what would fix it. A helper ends with its documented last line on every path, its own crash included.
- **One meaning per exit code.** Listed in the script's header.
- **Names are data.** A file name is never split, quoted by a tool, or pasted raw into rendered text; the names table in `tests/hostile/` holds the awkward names.

## Tests
- **Behaviour only.** The core is tested by value; the shell through the real command, failure paths included. A test asserts what a caller can see.
- **Waits are isolated.** Test everything that needs no wait fully and by value; one test covers the full flow. No test keeps time.
- **Tests bound their own resources.** A test that hands the command an input without an end (a device, a pipe, a file of any size) runs under the harness's file-size and address-space limits (`tests/rehearsal/real_run.py`), so a regression is a failed assertion in seconds, never a machine out of memory or disk; a time limit is not a resource limit. A reviewer checks that such a test starts the command through the harness, and that any limit it raises says why.
- **Red first.** Each new test of changed behaviour fails on the base commit; the builder says how that was shown. A test that pins unchanged behaviour says so in its name.

## Words
- **Docs with the change.** The README, a script's header and these documents change in the same commit as the behaviour they describe.
- **Comments give reasons.** A comment or docstring gives a reason, or a promise a caller relies on, that the code cannot show, and holds nothing that changes with the code, such as a count or a state; what the code does and what it calls are read from the code.
- **Printed numbers.** Every number in a pull request was printed by a command, and the text says which and where it ran.

## The review
- **Hunt the wrong answer.** The reviewer names the inputs and states tried, including those that held.
- **Findings are typed.** Each finding is a defect (a concrete input or state and the wrong result), a new use case, or a note. For each, the reviewer says whether a machine could have caught it, whether its result is on the always-critical list under **Rounds**, and whether an agent could reach it by accident with the repository as it stands.
- **Rounds.** Round one: any defect holds the merge. From round two: only a critical defect holds. The same class of defect twice in one change sends that part back to design, starting from a table of the cases. A finding is critical when either of these is true:
  - **Always critical, however unlikely it is to be reached.** Its result is one of: a credential or secret that can be reached; a way round a guard or the boundary, including a guard that passes what it must refuse (for the boundary around the executor, **Boundary gaps** decides which gaps this covers: one already there, or one the change would open); the owner's authority forged; private text reaching a public place; a loss or corruption of a record, a kept file, a receipt or other evidence a run keeps; a risk of excessive cost or quota use; anything that cannot be undone. A finding with such a result is a defect, not a note. The reviewer does not weigh how likely it is, and a set-up that is odd or deliberate does not make it a note.
  - **Critical when an agent could reach it by accident.** An agent could reach it by accident with the repository as it stands, and its result is one of: a wrong verdict, a lost run, data written where it must not be, a false statement in a report, a false statement in a document an agent reads, or an instruction that, followed literally, produces a wrong action. For this bullet only, a route that needs a deliberate odd set-up or a configuration change is a note.

  From round two, a finding that is neither is a note. In every round, a note is fixed in that round only when it is the point of the change or the next change depends on it; otherwise it is recorded for later and the change moves on.
- **Boundary gaps.** What happens to a gap in the boundary around the executor (`GLOSSARY.md`). A gap meets a test when, by the route it opens: (a) a receipt or other record of the run would be false; (b) an effect can reach something later pushed or published; or (c) the boxed program can read a credential, meaning a token or login file other than the one login a driver copies into the run area by design. Each gap gets one outcome: that of the first of these rows that matches, unless the owner rules "accepted with an audit".
  1. It meets none of the three tests: no ticket.
  2. It meets test a: fix now, wherever Shuttle runs.
  3. It meets test b or c on a machine that holds none of the owner's data or logins, a route through that machine included: fix now.
  4. Only a program that means to get out would take the route, and the owner's access rules outside Shuttle already deny what it would reach: covered by outside protections.
  5. The rest, which meet test b or c only on a machine that holds the owner's data or logins: covered by a separate machine.
  - Any gap the owner rules so: accepted with an audit. An audit here means that the gap stays open, with a way to check what it lets through until it is closed; it is not the Audit step or the Auditor of `docs/process.md`.
  - "Covered by a separate machine" holds only while real runs go to a machine that holds none of the owner's data or logins. Until they do, a real run on a machine that holds them waits for the fix of every such gap that it could reach. If the separate machine ever holds them, every gap given this outcome is open again.
  - Whoever finds a gap names the tests it meets. The planner (`docs/process.md`) proposes the outcome. The owner rules on "accepted with an audit" and on any gap whose outcome is unclear.
  - A gap the change itself would open or widen is sorted by the same tests. If it meets any of them on a machine where runs happen, it is a finding of the review, a defect and critical under **Rounds**, and is fixed in the same change. If it meets none, it is not a way round the boundary under **Rounds** and, as a gap, does not hold the merge; the review names it and the tests it does not meet. The other results on the "Always critical" list under **Rounds** still count as written.
  - While a gap already on `main` is open, nothing is added to this repository about it that the repository does not already say: not in a review comment, a pull request, a commit message or a file. Whoever finds it gives it to the owner in the hand-back, with the tests it meets.
  - **Hunt the wrong answer** and **Findings are typed** are about the change. A probe that finds only a gap already on `main` is not a case or a finding of that review, and does not hold the merge.
  - A change meant to close a gap that leaves it open is "not ready"; the comment says which criterion is unmet and nothing about the route.
- **One verdict.** "ready to merge" or "not ready: <reason>", for the exact commit read. The reviewer does not leave the call to the reader.
