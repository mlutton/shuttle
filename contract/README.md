# The contract with a caller

This folder is what a caller can rely on when it runs Shuttle: the shape of the request it gives,
the shape of the records Shuttle writes, the exit codes of the run form, samples of each, and the
rule for when any of them changes. A caller needs only this folder to check a request document
against the published shape; it does not import Shuttle's code.

| File | What it is |
|---|---|
| `request.schema.json` | The input document a caller gives `python3 -m shuttle run` or `check`. Its version is the current `format_version`. |
| `request-record.schema.json` | `<request id>.request.json`: the header, and the input document as the caller gave it, kept as text. |
| `outcome.schema.json` | `<request id>.outcome.json`: the header and the receipt. |
| `exit-codes.json` | The exit codes of the run form. |
| `samples/` | A request of each kind (`requests/`), the request record of each (`request-records/`), an outcome record for each ending Shuttle writes, two refusals among them (`outcomes/`), and statement shapes with their hash (`shapes/`). |
| `lock.json` | The hash of each shape at each version it has had. |
| `CHANGELOG.md` | What each version changed. |
| `generate.py` | Writes every file above except this one, the changelog and the lock. |

The shapes are JSON Schema, draft 2020-12.

## Checking a request

Any validator for draft 2020-12 will do. With Python and the `jsonschema` package:

    python3 -c "import json,sys,jsonschema; jsonschema.Draft202012Validator(json.load(open('contract/request.schema.json'))).validate(json.load(open(sys.argv[1])))" request.json

A schema says what a document must look like, not what is true of the world. It cannot say that
`instruction_hash` is the hash of `instruction`, that `place` is a clean git working copy, that a
reference file has its hash, or that `statement_location` is free. Shuttle checks those when it
runs, and `python3 -m shuttle check <document>` runs every check a run would make without
starting the executor. A document that passes the schema can still be refused.

Input version 6 adds the `claude` executor, version 7 the `endpoint` setting of the command and pi
drivers, and version 8 the `box` field. The published request schema is the current version's. A document of an older version fails it on
`format_version`, although Shuttle accepts an older version as "Versions" says.

A caller can also test against the samples: `samples/requests/` holds a document of each kind, and
`samples/outcomes/` the records those runs, the refusal of an unknown field and the refusal of a reused request id leave. They are the
records of runs of Shuttle's own test stand-in on a simulated world, so their paths, host name and
ids are made up and the same every time.

## Reading a record

Every receipt field is a pair of a state and a value. The state `value` holds the value; `none`
(looked, found nothing), `cannot tell` (could not look) and `not built` (the step behind the field
is not built yet) hold null. `outcome.schema.json` gives each field the states it can be in and
the type of its value. The ending is one of the endings listed there, with the reasons each may
name under `x-reasons-by-ending` (which the validator does not enforce).

Some fields have no value type yet: `observed_runtime`, `peak_memory_bytes`,
`processor_time_seconds`, `files_list_kept_file`, `load_lists_kept_file` and `refused_actions`. Nothing gives them a value today, and a caller must
not rely on one. What they can hold is their states, which `outcome.schema.json` lists for each:
`none`, `cannot tell` or `not built`, depending on the field.

The ending `asked_for_a_human` is listed, and has no sample: Shuttle does not write it yet.

Shuttle reads no field of a statement: the receipt holds the statement's state, hash and location,
and the statement itself is the kept file.

A number written `1.0` is an integer to a JSON Schema validator and not to Shuttle, which refuses
it where the shape asks for a whole number.

### The statement shape's hash

A request for a kind that expects a statement carries `statement_shape`, and the receipt's
`executor.statement_shape_hash` is the hash of it, so that a caller can tell whether two runs were
asked for the same statement. The hash is the SHA-256, in lower-case hexadecimal, of the shape's
canonical form encoded as UTF-8. The canonical form is the shape written as RFC 8785 (JCS) says.

A shape holds only text, lists and objects (no number, `true`, `false` or `null`; Shuttle refuses
one that does), and every key in it is one of Shuttle's own ASCII words (`fields`, `name`, `kind`,
`words`, `items`, `about`). So the numbers JCS writes by its own rules never come up, and sorting the
keys by code point, as JCS does by UTF-16 unit, gives one order. With no number in it, the same
bytes are also what Python's `json.dumps(shape, sort_keys=True, separators=(",", ":"),
ensure_ascii=False).encode("utf-8")` gives, which is how Shuttle writes it. A text that cannot be
written as UTF-8 (a lone surrogate) is refused. So is an object in the shape that writes a key twice
(`statement_shape_not_valid`), so the hash is never of a document that two readers read differently.

`samples/shapes/` holds three shapes with their canonical form and hash, one with text outside
ASCII, and a caller in any language can check how it writes the form against them. Shuttle's tests
hold the same files to the hash its code gives and to an independent writer of the rule.

The shape's own form is in `request.schema.json` (`$defs`); `shuttle/data/statement_schema.json` is
an example to copy. What the schema cannot say is checked when Shuttle runs: no two fields of one
object share a name, a description or a word holds no control character (Unicode category Cc, so no
tab or line break), no line or paragraph separator (Zl, Zp) and no bidirectional embedding, override
or isolate control (U+202A to U+202E, U+2066 to U+2069), a shape is at most 6 levels deep, holds at
most 64 fields and items, and is at most 32768 bytes written out. Depth counts a top-level field as
level 1; the `items` of a list and the `fields` of an object are each one level deeper than the
field that holds them. Each failure has its own refusal reason, which `check` reports.

### The next place

A caller makes the next place from the closing commit's id in the record: the field
`execution.fingerprint_after`. `execution.closing_reference` names the reference that holds it,
`refs/shuttle/freeze/<request id>`. A caller that uses the reference checks that it still leads to
that commit before it uses it. A run that changed nothing writes no reference: its closing commit is
the opening commit, and `closing_reference` is `none`. It is `none` too when no freeze was taken,
and `cannot tell` when the freeze failed.

A request whose id already has its closing reference in the place's repository is refused before
anything starts, in the run and the check form alike: the ending is `could_not_start`, the reason
`request_id_branch_exists` and the failed step `input_check`. The reason has a second meaning, the
delivery branch `shuttle/<request id>`; the problem text says which one was found. The closing
freeze never moves a reference that is there: it creates one or fails, so a reference a caller
uses as the next place stays what it was. Send the request again with a new request id.

### What ran

Four more fields of `execution` say what produced a record:

- `execution_commit`: the commit of the Shuttle that wrote the record, beside `execution_version`.
  `cannot tell` unless Shuttle runs from a clean git checkout of its own.
- `program_found_at`: the path the executor program was found at. Every call of the executor starts
  that path.
- `program_resolves_to`: the file that path led to, once links were followed, when Shuttle checked.
- `program_identity`: what Shuttle read of that file when it checked, as one text. Compare two for
  equality and read nothing else from it: the device number in it may differ after a reboot or a
  remount, with the file unchanged, so two records of one file need not match.

The three program fields are `none` when the program was not found or the run was refused before
Shuttle looked for it, and `cannot tell` when the check failed before its look returned;
`program_identity` is also `cannot tell` when the program was found and its file could not be
looked at. At the start of each call Shuttle looks at the path again, and starts the call only when
it leads to the same file with the same identity; otherwise the run ends `could_not_start` with the
reason `program_not_confirmed` (a closing call is not asked instead, and the run keeps the
instruction's ending). The fields do not name an interpreter the file asks for, or what a wrapper
goes on to start, and a file can change after the look at a call's start and before it is executed.

## Exit codes

`exit-codes.json` lists the exit codes of the run form (`codes`) and of the check form
(`check_form`), and what each means. The check form writes no record, so its codes say whether the
check could be made.

## Versions

There are three version numbers, each its own: the input document's (`format_version`), the
records' (`record_version` in the header of both records) and the exit codes'. Each shape file
and `exit-codes.json` states its own version in `x-contract-version`.

- Any change to a shape raises the version of the document or record it is in, an added optional
  field or value included.
- A change that removes a field, changes what a field means, or changes what a request must carry
  breaks a caller; the changelog entry says what the caller must do.
- A caller refuses a version it does not know in what it reads: the records and the exit codes.

Shuttle reads input documents of more than one version. The oldest accepted `format_version` is 2.
A document that names an integer from it to the current version is judged by the current checks,
and is refused if it uses something added after the version it names: a later field is
`unknown_field`, a later driver `unknown_executor`, and a later driver setting `unknown_setting`. The problem line names the addition and the version
that added it. Any other `format_version` is refused `unknown_format_version`.

- A change that adds a field at the top of the request, or a driver, records it with the input
  version that adds it in `FIELD_ADDED_IN` or `EXECUTOR_ADDED_IN` (`shuttle/core/fixed.py`).
  A new optional driver setting is dated in `SETTING_ADDED_IN`.
- A change that is not an addition raises the oldest accepted version, drops the rows at or below
  it, and its changelog entry says what the caller must do.
- These tables date nothing else. A change that adds another kind of thing (a kind or a value) extends this rule, or raises the oldest accepted version.

Shuttle's tests lock this. `lock.json` holds a hash of each shape beside the version it was
published at, and a test fails when a shape changes and its version does not. Each version also
needs an entry in `CHANGELOG.md`. A test also rebuilds the request shape of each older accepted
version from the current one and the version tables, and holds it to that version's row in `lock.json`.
A reworded description of the request shape is inside its hash, so the rebuilding function dates it
(`older_description` in `tests/by_value/test_contract_lock.py`).

The hash is Shuttle's own, for its own lock: it is the SHA-256 of the shape without its
`x-contract-version` member, as `json.dumps(shape, sort_keys=True, separators=(",", ":"),
ensure_ascii=False)` writes it in Python, encoded as UTF-8 (`canonical_text` in `generate.py`). A
caller does not need to compute it, and this contract does not yet give callers a rule for hashing
a document in another language, numbers included.

## Changing the files

Run `python3 contract/generate.py` to write the generated files, and `python3 contract/generate.py
--check` to see which differ from what the code gives. A test fails on any difference, so the files
and the code cannot drift apart. The folder is guarded: a change here changes what callers rely on.
