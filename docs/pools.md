# Pool limits and quota pacing

[Back to Shuttle](../README.md)

[Pools: a limit on runs at once](#pools-a-limit-on-runs-at-once)

## Pools: a limit on runs at once

A host can limit how many runs of one kind of executor go at once. Each driver declares its pool: the Codex driver's runs are in pool `codex`; the Claude driver's runs are in pool `claude`; the pi driver's runs are in pool `local`; the command driver is in none and is never limited. A run holds one slot of its pool, its calls included, for as long as Shuttle's process lives. Shuttle keeps no queue and never waits for a slot: a run over the limit is refused, before anything starts, with the seconds to wait.

**The two paths are fixed.** No request, argument or environment variable names another.

- `/etc/shuttle/limits.json`, the limits file, owned by root. With nothing there, there is no limit.
- `/var/lib/shuttle/slots`, the slot folder, owned by the user who runs Shuttle. Shuttle never makes it.

The limits file names all three pools, each with the three keys below (and, optionally, the one named after them), in whole numbers: `runs_at_once` from 0 to 64, `typical_run_seconds` from 1 to 86400 and `retry_spread_seconds` from 0 to 3600. A pool may also carry `pace_margin_percent`, a whole number from 0 to 100, which turns on the pace gate below; without it the pool is not paced. The file is at most 65536 bytes.

```json
{"format_version": 1,
 "pools": {"codex":  {"runs_at_once": 3, "typical_run_seconds": 1200, "retry_spread_seconds": 300, "pace_margin_percent": 10},
           "claude": {"runs_at_once": 6, "typical_run_seconds": 1200, "retry_spread_seconds": 300},
           "local":  {"runs_at_once": 1, "typical_run_seconds": 1200, "retry_spread_seconds": 300}}}
```

The host's owner sets it up once:

```sh
sudo install -d -m 0755 /etc/shuttle /var/lib/shuttle
sudo install -d -m 0700 -o "$USER" /var/lib/shuttle/slots
sudo install -m 0644 -o root -g root limits.json /etc/shuttle/limits.json
```

**The slots.** A slot is a file named `<pool>-<N>`, N from 1 to 64 with no leading zero, and each pool has a lock file `<pool>.mutex`; every other name in the folder is ignored. Shuttle makes these files readable and writable by their owner only and never removes one. A slot is held while a process holds its lock, and by nothing else; the kernel gives the lock back when the process ends, a hard kill included. Under the pool's mutex Shuttle counts the locked slots of the pool, the ones numbered above the limit too, and when there is room takes the lowest number not locked and writes into it the time it started, in whole seconds since the Unix epoch.

**What is passed and what is refused.** The rows are the whole of it (`shuttle/core/pools.py` decides, `tests/by_value/test_pools.py` holds them).

| Row | Input | Answer |
|---|---|---|
| L1 | Driver with no pool | pass; neither path is looked at |
| L2 | Nothing at the limits path (the folder `/etc/shuttle` absent too) | pass, no limits; no slot folder needed |
| L3 | The path cannot be looked at, or the file is there and cannot be opened or read | `limits_not_usable` |
| L4 | A link, folder, pipe or anything not a regular file | `limits_not_usable` |
| L5 | Owner is not uid 0 | `limits_not_usable` |
| L6 | Group or others may write it | `limits_not_usable` |
| L7 | Over 65536 bytes; not UTF-8; anything the JSON reader raises on; a key given twice; not an object | `limits_not_usable` |
| L8 | `format_version` not 1; a missing key, or an unknown key other than the optional `pace_margin_percent`; a missing or unknown pool; a value of the wrong type or out of range (a margin that is not a whole number from 0 to 100 included) | `limits_not_usable` |
| S1 | Slot folder missing, a link, not a folder or not to be listed (limit 1 or more, as for S2 to S4) | `slots_not_usable` |
| S2 | A slot or mutex name of the pool that is a link or not a regular file, or cannot be opened or made | `slots_not_usable` |
| S3 | Mutex not had within 5 seconds | `slots_not_usable` |
| S4 | The chosen slot cannot be locked or written | `slots_not_usable`; the lock is let go |
| S5 | A name that is not a slot or mutex name of the pool | ignored |
| S6 | A slot whose lock is free, whatever it holds | free |
| S7 | A slot whose lock is taken | held |
| S8 | A held slot whose content is not a start, cannot be read, or is later than now | held; its start counts as now |
| S9 | Locked fewer than `runs_at_once` | pass, one slot taken |
| S10 | Locked `runs_at_once` or more, limit 1 or more | `pool_full` with the wait |
| S11 | `runs_at_once` 0 | `pool_full`, no wait; decided from the limits file alone, the slot folder is not looked at |
| S12 | A signal during the step | as any signal before the launch |
| S13 | Any other error in the step of a run | `could_not_start`, `execution_error`, failed step `pool` |
| S14 | Any other error from the pool look in the check form | exit 1, one line: the check could not be completed |

A refused run ends `could_not_start` at the failed step `pool`, exit 2, and its reason text is one line saying what was not done, why, and what would fix it. The ending's `retry_after_seconds` has a value only for `pool_full` with a limit above 0 and for the pace refusals `quota_ahead_of_pace` and `quota_limit_reached` (below): for `pool_full` the time until enough of the runs going have lasted `typical_run_seconds` for one more to fit, at least 30 seconds, plus up to `retry_spread_seconds` so that callers refused together do not all return together. The request id of a refused run is used, so a retry is a new request with a new id. The check form reports the same refusals, after the driver's check and before the gates; it may make the pool's mutex file, makes no slot file and keeps no slot.

**The boundary.** The executor can read the limits file (`/etc` is read-only in its box) and can write neither fixed path (`/var` is not in the box), unless a request names the slot folder as below.

**What the limit does not do.** It stops accidents, not intent. Each of these goes round it or upsets the count:

- a start of the vendor's program without Shuttle;
- a `command` request that lists a vendor login folder in `reach.visible`;
- a user who deletes or replaces a slot file;
- a request that lists the slot folder in `reach.visible`, whose executor can lock a file there while it lives;
- a request whose `statement_location` is a new name in the slot folder;
- a request whose `place` is the slot folder (made a git checkout), which binds it writable;
- a run ending `stop_not_confirmed`, whose slot frees when Shuttle exits while something it started may still run;
- the folders above the limits file are not checked.

The count is for one host and one user (the slot folder's owner).

### Pace: a margin on the weekly quota

A pool with a `pace_margin_percent` is paced: before a run of the pool starts, Shuttle compares the percentage of the vendor's weekly quota in each saved reading with the share of that reading's week already gone, and refuses the run when the quota is being used faster than an even burn by more than the margin. The driver says which window is paced: the Codex driver's is 10080 minutes, and a driver with no such window (the command, pi and Claude drivers) is never paced. The check reads the figure the vendor's tool reported in its own session record and Shuttle kept in the receipt (`executor_driver.quota_level`, `vendor_limit_reset`, and `quota_window_minutes`, the length of the window those two describe); the figure is the tool's own account.

**The saved readings.** One file per pool, `<pool>.quota`, in the slot folder: one line of JSON, `{"readings":[…]}`, with at least one reading, each with exactly `resets_at` (whole seconds since the Unix epoch), `used_percent` (a number from 0 to 100) and `limit_reached` (a boolean), written in ascending order of `resets_at`, at most 16384 bytes. A line holding one reading by itself, at most 256 bytes, is read as one reading. A Shuttle older than this refuses the new line as not usable at its gate until the owner removes the file, or until a run of it already past its gate writes its own reading over the file. The file is read and written under the pool's mutex with the operations the slots use, so nothing new is made. Shuttle writes it after the executor's output is read, only when the pool has a margin, the stop is confirmed, `quota_window_minutes` is the driver's window, `quota_level` and `vendor_limit_reset` are values, and the reset is after now and at most the window plus 3600 seconds ahead. A level above 100 is saved as 100 and a fractional reset is cut to whole seconds. The new reading is merged with the saved ones. The rows are steps taken in order, not a first match:

| Row | Case | Result |
|---|---|---|
| M1 | no saved file, or it is empty or not usable, or any saved reading's reset is more than the window plus 3600 seconds ahead | the new reading alone |
| M2 | otherwise | saved readings whose reset is now or past are dropped; the new one is added |
| M3 | in order of reset, a reading whose reset is within 3600 seconds of the one before it (the same window) | the two are joined: the higher `used_percent`, `limit_reached` if either, the later reset |
| M4 | a reading that another covers: that one's reset, `used_percent` and `limit_reached` are all at least as high | the covered one is dropped |

A save that cannot be made, and a run of a paced pool that reached the driver's output but gives nothing to save, write one line on standard error and change neither the ending, the receipt nor the exit code.

**The gate.** It is part of the pool step, under the same mutex, before the slots are counted, so it comes before the gates and a refusal takes no slot. `runs_at_once` 0 still refuses `pool_full` from the limits file alone. W is the window in seconds, `elapsed` is `max(0, now - (resets_at - W)) / W * 100` for a reading and M is the margin. Rows Q1 to Q3 are about the pool and its file, and the first that matches wins. Rows Q4 to Q6 then judge each saved reading, and for a reading the first of them that matches holds:

| Row | Input | Answer |
|---|---|---|
| Q1 | No margin for the pool, or the driver declares no window | pass; the quota file is not looked at or written |
| Q2 | No `<pool>.quota`, or an empty one | pass |
| Q3 | The name is not a regular file, cannot be read, is over 16384 bytes (over 256 for a line holding one reading by itself), is not one of the two formats, or holds any reading whose reset is more than W + 3600 seconds ahead | `quota_not_usable` |
| Q4 | A reading whose `resets_at` is now or past | it says nothing (a new window, nothing known of it) |
| Q5 | A reading with `limit_reached`, or `used_percent` 100 | refuses: `quota_limit_reached`, wait to its reset |
| Q6 | A reading with `used_percent - elapsed > M` | refuses: `quota_ahead_of_pace`, wait until `elapsed + M` reaches `used_percent`, or to its reset if sooner |
| Q7 | No reading refuses (a difference equal to M included) | pass, on to the slot count |

Any reading that refuses refuses the run. Where more than one does, the reason, figures and wait are those of the one with the longest time to wait, compared before the 30-second floor and the spread; on an exact tie, one with the limit reached. A refusal ends `could_not_start` at the failed step `pool`, exit 2, like the rows above. `retry_after_seconds` has a value for `quota_ahead_of_pace` and `quota_limit_reached`: whole seconds rounded up, at least 30, plus a spread from 0 to `retry_spread_seconds` taken from a fresh id, as for `pool_full`. For `quota_not_usable` the owner removes the named file. The check form gives the same refusals and writes no quota file.

**What the pace gate does not do.**

- Use of the vendor outside Shuttle is seen only when a later Shuttle run ends.
- Runs started before the first one of a window ends are not paced.
- A run that ends at its setup call saves nothing, and what a closing call uses is not saved.
- A record with a reached limit and no window figures saves nothing; the vendor's own refusal is what stops then.
- A tool that stops reporting a window of this length is not paced; the standard-error line says so.
- A run killed while it writes the reading can leave the file empty (nothing known, so the gate passes) or cut short (refused `quota_not_usable` until the owner removes it).
- The figure is the tool's own account.
- A reading in a usable file counts until its own reset: no later report lowers it, and it is dropped only where another is at least as strict.
- A vendor that lifts a limit early leaves the saved reading in place until its reset time or until the owner removes the file.
- Where a second window is reported and it is that one that is reached, the pool still waits for the paced window's reset.
- The limits on the slot folder above cover the quota file too.
