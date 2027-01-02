# Changelog

Each entry names the versions it publishes: the input document's (`format_version`), the records'
(`record_version` in the header of the request record and of the outcome record) and the exit
codes' (`x-contract-version` in `exit-codes.json`). The rule for when a version rises is in `README.md`.

## input 8, record 24, exit codes 1

One field is new, `execution.tool_folders_changed` (`docs/records.md`): the names among `.agents`,
`.aws` and `.codex` under which something in the place changed during the run. The codex driver now
takes a strict box (`box: "strict"`), and in one it turns the tool's own sandbox off and refuses
`network: off`. What a caller must do:

- **Accept record version 24.** A reader that does not know the version skips the record.
- **Read `tool_folders_changed`** as a list of names, `none` or `cannot tell`.
- **Send `network: "on"` with a strict codex run.**

## input 8, record 23, exit codes 1

A request may ask for a strict box with `box: "strict"`: no further user namespace can be made in
it. Only the command driver takes one. What a caller must do:

- **Accept record version 23.** One field is new, `execution.box` (`docs/records.md`), and a
  reader that does not know the version skips the record.
- **Treat `strict_box_unavailable` as a refusal to start** (`could_not_start`, failed step
  `input_check`).
- **Send input version 8 to name `box`.** Existing documents without it may keep their version.

## input 7, record 22, exit codes 1

To use a private network with the command or pi driver, send the current
`format_version` and put `endpoint: "host:port"` in the driver's settings.
Point the tool at the same port on `127.0.0.1`. Keep `network: "on"` for pi.
Existing documents without an endpoint may keep their input version.

## input 6, record 22, exit codes 1

Input version 6 adds the `claude` executor with required `model` and `token_file` settings.

## input 5, record 22, exit codes 1

A place that tracks a `.gitattributes` git can read no object for is not run on, and Shuttle's git
work fetches nothing. A place is also not run on when git writes anything to
standard error while it lists the index, a warning about a repository setting included. What a
caller must do:

- **Accept record version 22.** The request document is unchanged.
- **Treat `place_attributes_not_readable` as a refusal to start** (`could_not_start`, failed step
  `input_check`). `reason_text` names the file.

## input 5, record 21, exit codes 1: no copy of the statement after a failed wait

No shape changed and no version rose. A run in which waiting for the executor failed no longer
copies the statement to the document's `statement_location`, even where the box was then seen empty.
What a caller must do:

- **Read a kept statement from the records.** The receipt's `statement_location` names the copy
  beside them, and `statement_hash` is its hash.

## input 5, record 21, exit codes 1

A part's `ended` gains the value `cannot tell`, and a setup call gains new readings of its checks
and of the run's reason. What a caller must do:

- **Accept record version 21.** The request document is unchanged.
- **Accept `cannot tell` as a part's `ended`.** `docs/runs.md`, "A run in three parts", says when
  a part reads it.
- **Read `setup_part.checks` as `cannot tell`** for a setup call, its box seen empty, that was not
  started, not watched, stopped from outside,
  or for which why its scope ended could not be told.
- **Expect `execution_error`** for a setup call, its box seen empty, that was not started or not
  watched, or for which why its scope ended could not be told.

## input 5, record 20, exit codes 1

A new kind of entry in the receipt's `anomalies` list: `reply_stopped_at_length`, with the fact
`count`, how many assistant replies in the instruction call's event stream stopped at the output
cap. Only the pi driver makes it. It records and does not judge: no ending, reason, statement, exit
code or other field changes because of it. What a caller must do:

- **Accept record version 20.** The request document is unchanged.
- **Accept the new kind** in `anomalies` (the schema lists it); a reader that took the list for the
  seven earlier kinds must not reject an eighth.

## input 5, record 19, exit codes 1: a reused request id is refused

No shape changed and no version rose. A request whose id already has its closing reference,
`refs/shuttle/freeze/<request id>`, in the place's repository is refused before anything starts, in
the run and the check form, with the reason `request_id_branch_exists` (already in the list of
reasons, with the failed step `input_check`; delivery uses the same reason for the branch
`shuttle/<request id>`). The closing freeze creates its reference only when none is there, so an
earlier run's reference is never moved. A caller that sent two requests with one id and two records
locations now gets the refusal for the second. A new sample, `samples/outcomes/refused-request-id-reused.json`,
shows it.

## input 5, record 19, exit codes 1

A run's changes are delivered to a branch of the repository now, as the destination the request
named says. The request document is unchanged. What a caller must do:

- **Accept record version 19.** Four receipt fields hold a value that was `not built` before:
  - `delivered`: the commit written to a branch (the run's closing commit, which is
    `fingerprint_after`), or `none` when nothing was delivered. A run delivers nothing when its
    destination is `none`, when it changed nothing, and when it did not reach delivery
    (`could_not_start`, and `execution_failed` from an unconfirmed stop or a failed closing
    freeze). A run whose delivery failed (`delivery_failed`) reads `cannot tell`.
  - `delivery_branch`: the branch the commit was written to, without `refs/heads/`, or `none`.
  - `delivery_branch_reason`: why that branch, one of:
    - `asked_branch`: the named branch.
    - `repository_destination`: the destination was the repository alone, so the branch of the
      request id.
    - `ending_not_ended_by_itself`: a named branch takes only the changes of a run that ended by
      itself, so a run that hit a time limit or a memory limit, or was stopped from outside while
      the tool ran, goes to the branch of the request id. In a run whose statement is asked for by
      a closing call, a stop seen before delivery goes to the branch of the request id too. A stop
      that arrives while delivery's git calls run, or during the closing call, is not known when
      the branch is chosen: the named branch may already hold the commit of a run whose ending is
      `stopped_from_outside`.
    - `asked_branch_write_failed`: the write to the named branch failed, for instance because the
      branch moved after the run began, so the changes went to the branch of the request id.
    It is `none` when nothing was delivered.
  - `duration_delivery_seconds`: the seconds the step took.
  Each is `value`, `none` or `cannot tell`; none of them is `not built` any more.
- **Read `shuttle/<request id>`** for the changes of a run whose receipt says so. Nothing is ever
  pushed to a remote; the branch is in the repository the place belongs to.
- **Expect `delivery_failed` to be written.** The ending `execution_failed` with the reason
  `delivery_failed` and the failed step `delivery` was already on the published list; now a run
  writes it when its changes could not be written to the branch it named or to
  `shuttle/<request id>`. `fingerprint_after` is recorded and the reference
  `refs/shuttle/freeze/<request id>` still leads to the commit.
- **Commit ids a run makes change.** The closing commit's message now names the request id, the
  thread and the round, each written as JSON text on a line of its own, so a commit made by this
  version differs from the one an earlier version made for the same files.

## input 5, record 18, exit codes 1

A request can name a destination for the changeset: a branch, the repository alone, or none. This
version only reads and checks it; nothing is delivered yet. The records' shape is unchanged except
for one new reason. What a caller must do:

- **Nothing, to keep sending version 2, 3 or 4.** A document of a version before 5 that carries
  `destination` is refused `unknown_field`, and the problem line names version 5.
- **Send input version 5 to name a destination.** `destination` is optional; left out, it means
  `{"kind": "none"}`. The forms are `{"kind": "none"}`, `{"kind": "repository"}` and
  `{"kind": "branch", "branch": "<name>"}`. Another `kind` is `unknown_setting`, a `branch` form
  without `branch` (or with one that is not text) is `missing_setting`, and a key not listed is
  `unknown_field`.
- **Accept record version 18.** One reason is new: `could_not_start` with `destination_not_valid`,
  for a branch name that git refuses or that Shuttle will not write (more than 200 bytes, a branch that is a link to another, or
  beginning `refs/`). The failed step is `input_check`.
- **Treat three reasons that were in the list and never produced as refusals to start now:**
  `destination_branch_checked_out` (the named branch is checked out in a working copy of the
  repository), `destination_branch_not_at_opening_commit` (it exists and leads somewhere else than
  the commit the run opens on) and `request_id_branch_exists` (`shuttle/<request id>`, or a branch
  that stops git making it, exists). The failed step is `input_check`; nothing was started.

## input 4, record 17, exit codes 1

A pool can be paced against the vendor's weekly quota. The pacing is set on the host, by an optional
`pace_margin_percent` for the pool in the limits file ([pool limits](../docs/pools.md)); without it nothing is paced. The input and the exit codes are unchanged. What a caller
must do:

- **Accept record version 17.** One field is new, in the receipt's `executor_driver` group:
  `quota_window_minutes`, a whole number, with the states `value`, `none` and `cannot tell`. It is
  the length in minutes of the window that `quota_level` and `vendor_limit_reset` describe: `none`
  for the `command` driver, `cannot tell` for the `pi` driver and for a `codex` record that gives no
  window length. Read `quota_level` and `vendor_limit_reset` as the 7-day window's when the tool
  reports one (10080 minutes); before this version they were the first window's, whatever its length.
- **Treat `could_not_start` with the reason `quota_ahead_of_pace`, `quota_limit_reached` or
  `quota_not_usable` as a refusal to start.** The failed step is `pool`, and nothing was started.
  The first two come with `retry_after_seconds`, the seconds to wait; send the request again with a
  new request id, as for `pool_full`. For `quota_not_usable` the reason text names a file on the
  host that its owner must remove; sending the request again does not help until then.
- **A Shuttle from before this version refuses a limits file that has the new key,** as
  `limits_not_usable`; the key goes in only after Shuttle is upgraded.

## input 4, record 16, exit codes 1

The record says what Shuttle read of the program file when it checked, and a call is not started
when the file at the program's path is no longer that one. The input and the exit codes are
unchanged. What a caller must do:

- **Accept record version 16.** One field is new, in the receipt's `execution` group:
  `program_identity`, text, with the states `value`, `none` and `cannot tell`. Compare two for
  equality and read nothing else from it: the device number in it may differ after a reboot or a
  remount, with the file unchanged.
- **Treat `could_not_start` with the reason `program_not_confirmed` as a refusal to start.** The
  failed step is `setup_call` (the setup call) or `launch` (the instruction call); the program's
  file was replaced, changed, gone or could not be looked at, and nothing of the call was made.
  Send the request again with a new request id.
- **Read a closing part that is not asked for `program_not_confirmed`.** The closing call was
  refused the same way; the run keeps the instruction call's ending.

## input 4, record 15, exit codes 1

A request can name the `pi` executor driver, which no real pi has yet been run with ([executor drivers](../docs/runs.md#executor-drivers)). The request shape's description is reworded; no field changed. The records and the exit
codes are unchanged. What a caller must do:

- **Nothing, to keep sending version 2 or 3.**
- **Send input version 4 to name `pi`.** A document of version 2 or 3 that names it is refused
  `unknown_executor`.

## input 3, record 15, exit codes 1: version 2 is accepted again

No shape changed and no version rose. Shuttle accepts a document whose `format_version` is from the
oldest accepted version, 2, to 3 (`README.md`, "Versions"). What a caller must do:

- **Nothing, to keep sending version 3.**
- **A caller still sending version 2 may.** Its records are version 15, which it has to accept, and a
  document of version 2 that carries `ticket` is refused `unknown_field`.

## input 3, record 15, exit codes 1

Runs can be limited in number, and a request can carry a ticket label. The limit is set on the host
([pool limits](../docs/pools.md)); without a limits file nothing is limited. What
a caller must do:

- **Send input version 3.** `format_version` is 3; a document with 2 is refused.
- **Accept record version 15.** The exit codes are unchanged.
- **Wait and try again when a run ends `could_not_start`, reason `pool_full`.** The ending's
  `retry_after_seconds` says how long to wait; it is `none` for a pool that allows no run. The
  request id is used, so the retry is a new request with a new id.
- **Treat `limits_not_usable` and `slots_not_usable` as a fault on the host.** The reason text says
  what to correct there; sending the request again does not help until it is corrected.
- **Send `ticket` if a record should carry the work it was for.** It is optional: 1 to 128 ASCII
  letters, digits or `_ - . / # :`. Both records' headers hold it, `none` when not sent.

## input 2, record 14, exit codes 1

A record says which Shuttle and which program ran. What a caller must do:

- **Accept record version 14.** The input version and the exit codes are unchanged.
- **Read the four new fields of the receipt's `execution` group** as the [record guide](../docs/records.md#what-a-record-says-ran) describes:
  `execution_commit`, `program_found_at`, `program_resolves_to` and `closing_reference`.
- **Expect the found path to be what starts.** Every executor call is handed the path the check
  found, not the name, so the box does not look the name up again.
- **Check a command written as a path.** A relative command with a slash is the file found from the
  folder Shuttle was started in, not a file inside the place. A `..` after a link is removed as
  text: the file started is the one at the written-out path, and where there is none the run ends
  `could_not_start`, reason `program_not_started`, or `program_not_visible` where the box does not
  show that path.

## input 2, record 13, exit codes 1

The caller supplies the shape of the statement, and the kinds are named for what Shuttle does.
What a caller must do:

- **Send input version 2.** `format_version` is 2; a document with 1 is refused.
- **Name a kind that exists now.** `build` is `statement_in_closing_call` and `judge` is
  `statement_in_notice`. `plain` is unchanged. The old names are refused as unknown kinds.
- **Carry `statement_shape` in a request for a kind that expects a statement.** A request for one
  without it is refused (`missing_setting`), and a request for `plain` that carries one is refused
  (`unknown_field`). The shape is the fields the statement must hold, each with a kind
  (`word`, `text`, `list` or `object`) and a description shown to the executor. A shape Shuttle
  cannot judge an answer against is refused before anything starts, with one of the reasons
  `statement_shape_not_valid`, `statement_shape_not_text`, `statement_shape_control_character`,
  `statement_shape_unknown_field_kind`, `statement_shape_repeated_name`, `statement_shape_empty_words`, `statement_shape_too_deep` and
  `statement_shape_too_large`. `shuttle/data/statement_schema.json` is an example shape to copy.
- **Put a rule about evidence in your own field's description.** The sentence that every evidence
  command must be one the executor ran and saw succeed is no longer part of Shuttle's wording.
- **Read the statement from the kept file.** The outcome record's receipt has no `claim` any more:
  Shuttle reads no field of a statement. `executor.statement_shape_hash` is new: the SHA-256 of the
  shape's canonical form, by the rule in `README.md` (section "The statement shape's hash"), with
  samples in `samples/shapes/`.
- **Expect `closing_questions_version` to cover Shuttle's wording only.** The notice's version
  moved to 3 because its evidence sentence left; neither moves for a shape. The shape's hash is
  the receipt's other half of what the executor was asked.

## input 1, record 12, exit codes 1

First publication of the contract as files, with no change in behaviour. It describes what
Shuttle does at these versions:

- the input document (`request.schema.json`) and the request record
  (`request-record.schema.json`);
- the outcome record (`outcome.schema.json`): the header, and the receipt's four groups, each
  field with the states it can hold and the type of its value;
- the run form's exit codes (`exit-codes.json`);
- samples made by Shuttle's own test stand-in on a simulated world.
