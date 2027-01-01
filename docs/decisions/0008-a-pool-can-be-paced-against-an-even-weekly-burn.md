# A pool can be paced against an even burn of the weekly quota

Status: accepted, 2026-12-12; amended, 2027-01-01 ("Amendment: every report counts until its own reset"). Built with the change that adds this record; the [pool guide](../pools.md) says how it behaves.

## Context

A limit on runs at once does not limit how fast the vendor's weekly quota is used: a few long runs one after another can use the week's share in a day. The vendor's tool reports, in its own session record, the percentage of the window used and when the window resets, and Shuttle already puts both in the receipt. Shuttle has no process that stays between runs, and starting the vendor's program only to read the figure would itself be a run.

## Decision

1. **The refusal is a margin over an even burn.** With a margin set for a pool, a run is refused when the percentage used is ahead of the share of the window already gone by more than the margin. The vendor's own "limit reached" is the hard stop behind it, and the refusal says how long to wait.
2. **The figure is the last one a run reported.** After a run ends with its stop confirmed, Shuttle saves the reading from the receipt's driver group in one file per pool in the slot folder. Nothing asks the vendor before a run, so use outside Shuttle shows only when a later Shuttle run ends, and a reading with no age limit is a floor within its window.
3. **The driver says which window is paced**, so the gate names no vendor: a driver declares its window in minutes or none. The window is chosen by its length, not its position, and the receipt names it.
4. **The gate is part of the pool step**, under the pool's mutex, before the slots are counted, with the operations the slots already use. A refusal takes no slot and starts nothing.
5. **The margin is an optional key of a pool in the limits file**, a whole number of percentage points. Without it nothing changes for that pool.
6. **A saved figure that cannot be read refuses; a missing one passes.** A file that is there and cannot be trusted is a fault for its owner to correct, as for the limits file; no file means no run has given a figure yet.

## Alternatives considered

- **A ceiling on the whole week.** Not taken: it lets the week's quota go early and then refuses everything until the reset; an even burn keeps a sustainable pace.
- **Asking the vendor for the figure before a run.** Not taken: it would start the vendor's program.
- **Reading the caller's own Codex sessions.** Not taken: it would use files Shuttle did not make, and the figure of a Shuttle run is already in its receipt.
- **A queue.** Not taken, as for the limit on runs at once: waiting inside Shuttle would hold a process open for work that has not started.
- **Keeping the figure in the slot file.** Not taken: a slot's content only says when its holder started, and the lock alone says it is held.

## Consequences

- The gate is only as current as the last Shuttle run's report: runs started before the first one of a window ends are not paced.
- The figure is the tool's own account, as the receipt's quota fields already are.
- The record version rises, and a caller must accept the new field and the three new reasons.
- A host's owner turns pacing on by adding the margin to the limits file; nothing is paced until then.

## Amendment: every report counts until its own reset

Point 2 said the figure is the last one a run reported. Instead, every report counts until its own reset. The pool's file holds a list of readings: a report is added to it, readings of the same window are joined, and a reading that another is at least as strict as is dropped. A run is refused if any reading would refuse it. The [pool guide](../pools.md) says how.

What it costs: after a vendor resets early, the old reading stays in place until its reset time or until the owner removes the file. A Shuttle older than this refuses the new file at its gate until the owner removes it, or until a run of it already past its gate writes its own reading over it.
