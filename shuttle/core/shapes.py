"""The shapes of the plain data that passes between the core and the shell, and of the operations.

Types only; nothing here runs. Every shape the code knows is a typed record, so a missing or
misnamed field fails the strict type check. Two shapes stay loosely typed because they arrive from
outside and are checked by value: `Document` (the input document as read from JSON, shape unknown
until the validation code has looked at it) and what `records.read_record` reads back from disk.
"""

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple, NotRequired, Protocol, TextIO, TypedDict

type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]

# Arrives from outside: checked by value (decisions.validate_document), never trusted by type.
Document = dict[str, Any]


class Decision(TypedDict):
    ending: str
    reason: str
    failed_step: str


class Refusal(TypedDict):
    reason: str
    step: str


class HeaderSource(TypedDict):
    """What a header is formed from: the document's identifying parts."""

    request_id: str
    records_location: str
    thread: str
    round: int
    kind: str
    parent_session: str
    asked_by: str
    ticket: str
    executor_name: str


class DocumentCheck(TypedDict):
    header_source: HeaderSource | None
    refusal: Refusal | None
    problem: str | None


class RecordHeader(TypedDict):
    record_id: str
    record_type: str
    time: str
    request_id: str
    thread: str
    round: int
    parent_session: str
    asked_by: str
    ticket: str
    kind: str
    executor_name: str
    record_version: int


# Functional form: the key is called "input", a name the core may not mention in code.
# The input is the exact text the caller gave, so its hash can be checked from the record alone.
RequestRecord = TypedDict(  # noqa: UP013 (the class form would name a field `input`)
    "RequestRecord", {"header": RecordHeader, "input": str}
)


class Conclusion(TypedDict):
    stdout: list[str]
    stderr: list[str]
    exit: int


class Outcome(TypedDict, total=False):
    """How the last step went, as `decisions.conclude` reads it."""

    kind: str
    decision: Decision
    path: str
    receipt: "Receipt"
    receipt_text: str
    problem: str | None


# An executor driver's own settings, as the document gave them; each driver's check says what
# it holds (the table of drivers is shuttle.core.drivers.table).
Settings = dict[str, Any]


class LaunchSpec(TypedDict):
    argv: list[str]


class DriverFacts(TypedDict):
    """What a driver's check reads with the settings: what the shell found out, and what the
    document asks for. The check also runs on a document an input check has refused, so `kind` may
    be one Shuttle does not know."""

    tool_found: bool
    login_found: bool  # whether the name `login_path` gave is there; the login is never opened
    network: bool | None  # the document's standard settings; None when it gave none
    changes_allowed: bool | None
    names_environment: NotRequired[bool]
    names_references: NotRequired[bool]
    kind: str  # as the document gives it
    memory_limit_bytes: int | None  # None when the document names no cap
    strict_box: NotRequired[bool]


class LaunchContext(TypedDict):
    """What a driver's launch command is built from besides its settings."""

    program: str  # the path the one look found the program at: what every call starts
    place: str
    run_area: str
    network: bool
    changes_allowed: bool
    strict_box: bool  # what the box is built from, so a driver's flags and the box cannot disagree


class OutputFiles(TypedDict, total=False):
    """Where a driver's tool leaves what the run uses, whole paths: `events` and `last_message` are
    what the shell hands back to `observe`; every key is what the run keeps (the final message
    under `last_message`)."""

    events: str
    last_message: str
    # Where the tool's standard output and standard error are written. A tool whose standard output
    # is the event stream gives the same name under `events` and `standard_output`.
    standard_output: str
    standard_error: str


# One line of a saved file, as `FileOperations.read_lines` gives it: the bytes, and whether the
# line was longer than the limit and so cut.
Line = tuple[bytes, bool]


class SavedOutput(TypedDict):
    """What the tool left, each a single pass over its lines, or None when it is not available."""

    events: Iterable[Line] | None
    last_message: Iterable[Line] | None
    session_record: Iterable[Line] | None


class SessionIdFacts(TypedDict):
    """What an event stream said about its session id, for the receipt's anomalies list: how many
    `thread.started` lines named one, whether two of them named different ids, and whether any
    named something that is not shaped like the tool's ids (or named none)."""

    named: int
    differ: bool
    unshaped: bool


class Observed(TypedDict):
    group: "ExecutorDriverGroup"
    # The tool left a final message file with at least one line, blank ones included.
    reply_given: bool
    session_ids: SessionIdFacts
    # How many assistant replies in the event stream stopped at the output cap; 0 for a driver
    # whose tool reports no stop reason.
    length_stops: int


# How a driver's tool hands over its statement: it writes a file at the statement path in the run area, or its
# final message is the statement.
StatementArrival = Literal["file", "reply"]
SetupAction = Literal["copy", "leave_out", "write", "writable", "variable"]
SetupStepKind = Literal["folder", "copy", "write", "writable", "read_variable"]


class SetupRequest(TypedDict, total=False):
    """One thing a driver asks of the run area (shuttle.core.run_area). `action` says which; the
    other fields are those that action reads: `name` (the path made, or acted on, inside the
    area), `source` (the absolute path a copy comes from), `text` (a written file's),
    and for a variable, `variable` with `value`, `in_run_area` (the name whose path is
    the value), or `from_file` (the path of the file holding the value). A copy may be `optional`."""

    action: SetupAction
    name: str
    source: str
    text: str
    variable: str
    value: str
    in_run_area: str
    from_file: str
    check_after_run: bool
    optional: bool  # a copy only: left out, not an error, when its source is not there
    follow: bool  # a copy only: the source may be a link, and the file it leads to is copied


class SetupStep(TypedDict, total=False):
    """What the shell does for one request, with every path whole."""

    do: SetupStepKind
    variable: str
    check_after_run: bool
    source: str
    target: str
    leave_out: list[str]  # for a copy: names relative to the source
    follow: bool  # for a copy: present (true) only when the request said so
    optional: bool  # for a copy: present (true) only when the request said so
    text: str


class SetupPlan(TypedDict):
    steps: list[SetupStep]
    variables: dict[str, str]  # passed to the executor, by name
    problem: str | None  # why the requests were refused, or None


class StepResult(TypedDict, total=False):
    """What a step returns. A stand-in is marked with `stand_in`; a real step reports `ok`."""

    stand_in: str
    process: Any  # the handle the process operations made; nothing else looks inside
    ok: bool
    fingerprint: str  # a freeze: the commit that stands for the place's files
    git_shaped_folders: list[str]  # a freeze whose commit holds folders shaped like a git folder
    files_added: int
    files_changed: int
    files_deleted: int
    problem: str  # a real step that failed says what was not done and why
    everything_stopped: bool
    stop_reason: str
    stop_asker: str
    duration_seconds: float  # a real step that took time says how much
    # the delivery step: the commit written to a branch, the branch and why it is that one; ""
    # for each when nothing was delivered (a key left out reads "cannot tell")
    delivered: str
    branch: str
    branch_reason: str
    # what the step that moves kept files found; a key left out reads "cannot tell", "" reads "none"
    statement_state: str
    statement_hash: str
    statement_location: str
    statement_shape_hash: str
    session_file: dict[str, str] | str  # as the kept files below
    # each kept file of the executor's output (shuttle.core.evidence): {"kept_at", "hash"}, "" for
    # none; a key left out reads "cannot tell"
    standard_output_kept: dict[str, str] | str
    standard_error_kept: dict[str, str] | str
    final_message_kept: dict[str, str] | str
    # the closing call's step: how the statement was asked for ("" for none), and each part's
    # record (shuttle.core.parts.part_record)
    asked_by: str
    setup_part: dict[str, object]
    # set on the result of the comparison after the setup call, which stands in the closing
    # freeze's place fields of a run that ended before the instruction: it has no duration
    after_setup: bool
    instruction_part: dict[str, object]
    closing_part: dict[str, object]
    # a call's questions: the version of the words it was sent, set when the call was made; and
    # the total of each count (shuttle.core.tokens.COUNTS) its call's event stream ended on
    setup_questions_version: str
    closing_questions_version: str
    setup_total: dict[str, "Pair"]
    closing_total: dict[str, "Pair"]
    # the anomalies step's result: the entries (shuttle.core.anomalies); a key left out is "cannot tell"
    anomalies: list[dict[str, object]]
    instruction_sent_kept: dict[str, str] | str
    instruction_statement_file_kept: dict[str, str] | str
    closing_sent_kept: dict[str, str] | str
    closing_standard_output_kept: dict[str, str] | str
    closing_standard_error_kept: dict[str, str] | str
    closing_final_message_kept: dict[str, str] | str
    failure: str  # a tear-down that failed says how; "" reads "none"


class Facts(TypedDict, total=False):
    """What the steps of a run left for the decisions. A step that did not run has no fact."""

    unreadable: bool
    header_source: HeaderSource | None
    id_claim: str
    input_check: str
    executor_driver_check: str
    pool: str  # the reason code the step that takes a pool slot refused with
    gates: str
    setup: str
    opening_freeze: str
    # The setup call of a run of three calls: "ok" (no step was owed or the readiness checks
    # held), "stop_not_confirmed", or the reason code it ended the run before the instruction
    # with (`fixed.SETUP_ENDINGS`); and whether the call was made (its files are then kept).
    setup_call: str
    setup_call_made: bool
    tool_folders_looked: bool  # the first look at the coding tools' folders was tried
    launch: str
    relay_box_failed: bool
    wait: str
    stop: str
    closing_freeze: str
    delivery: str
    exit_code: int | None
    child_signal: str | None
    # In a run that asks by closing call: a stop from outside ("stop_record" or "signal") that
    # kept the call from being made (whatever the instruction's wait) or that stopped the call.
    # It is the ending only when the wait was "exited".
    closing_wait: str


# ------------------------------------------------------------------ the receipt


class Pair(TypedDict):
    """One receipt field: how the value is known (a state in `fixed.STATES`), and the value."""

    state: str
    value: JsonValue  # None unless the state is "value"


class EndingGroup(TypedDict):
    ending: Pair
    reason: Pair
    failed_step: Pair
    reason_text: Pair
    receipt_id: Pair
    everything_stopped: Pair
    retry_after_seconds: Pair


class ProgramLook(TypedDict):
    """The one look for the program, once the step that makes it was reached. `returned` is False
    when the step raised before the look gave an answer; both paths are None when nothing was
    found."""

    returned: bool
    found_at: str | None
    resolves_to: str | None
    identity: str | None  # None when the file there could not be looked at, or nothing was found


class ExecutionGroup(TypedDict):
    execution_version: Pair
    execution_commit: Pair
    program_found_at: Pair
    program_resolves_to: Pair
    program_identity: Pair
    host: Pair
    box: Pair
    started_at: Pair
    ended_at: Pair
    observed_runtime: Pair
    duration_gates_seconds: Pair
    duration_opening_freeze_seconds: Pair
    duration_executor_seconds: Pair
    duration_closing_freeze_seconds: Pair
    duration_delivery_seconds: Pair
    input_hash: Pair
    reference_hashes: Pair
    fingerprint_before: Pair
    fingerprint_after: Pair
    closing_reference: Pair
    changed_nothing: Pair
    tool_folders_changed: Pair
    files_added: Pair
    files_changed: Pair
    files_deleted: Pair
    files_list_kept_file: Pair
    delivered: Pair
    delivery_branch: Pair
    delivery_branch_reason: Pair
    exit_code: Pair
    signal: Pair
    peak_memory_bytes: Pair
    processor_time_seconds: Pair
    session_file_kept_at: Pair
    standard_output_kept: Pair
    standard_error_kept: Pair
    final_message_kept: Pair
    instruction_sent_kept: Pair
    instruction_statement_file_kept: Pair
    setup_sent_kept: Pair
    setup_standard_output_kept: Pair
    setup_standard_error_kept: Pair
    setup_final_message_kept: Pair
    closing_sent_kept: Pair
    closing_standard_output_kept: Pair
    closing_standard_error_kept: Pair
    closing_final_message_kept: Pair
    statement_asked_by: Pair
    setup_part: Pair
    instruction_part: Pair
    closing_part: Pair
    anomalies: Pair
    teardown_failure: Pair
    stop_reason: Pair
    stop_asker: Pair
    setup_questions_version: Pair
    closing_questions_version: Pair
    setup_tokens_in: Pair
    setup_tokens_out: Pair
    setup_tokens_cached: Pair
    instruction_tokens_in: Pair
    instruction_tokens_out: Pair
    instruction_tokens_cached: Pair
    closing_tokens_in: Pair
    closing_tokens_out: Pair
    closing_tokens_cached: Pair
    framework_tokens_in: Pair
    framework_tokens_out: Pair
    framework_tokens_cached: Pair


class ExecutorDriverGroup(TypedDict):
    executor_driver_name: Pair
    executor_driver_version: Pair
    tool_version: Pair
    model: Pair
    effort: Pair
    tokens_in: Pair
    tokens_out: Pair
    tokens_cached: Pair
    activity: Pair
    session_id: Pair
    refused_actions: Pair
    quota_level: Pair
    quota_window_minutes: Pair
    vendor_limit_reached: Pair
    vendor_limit_reset: Pair
    tool_made_own_commits: Pair
    load_lists_differ: Pair
    load_lists_kept_file: Pair
    changed_self_loaded_file: Pair
    waiting_question: Pair


class ExecutorGroup(TypedDict):
    statement_state: Pair
    statement_hash: Pair
    statement_location: Pair
    statement_shape_hash: Pair


class Receipt(TypedDict):
    ending: EndingGroup
    execution: ExecutionGroup
    executor_driver: ExecutorDriverGroup
    executor: ExecutorGroup


class ReceiptFacts(TypedDict):
    """What `decisions.build_receipt` is handed besides the decision."""

    receipt_id: str
    request_id: str
    execution_version: str
    execution_commit: str | None  # None when Shuttle's own commit cannot be told
    program_look: ProgramLook | None  # None when the step that looks was never reached
    host: str
    input_hash: str | None
    launched: bool
    started_at: str | None
    ended_at: str | None
    executor_duration: float | None
    exit_code: int | None
    signal: str | None
    # whether the instruction call's start returned, and whether how it ended was read; left out
    # by a form that launches nothing
    start_returned: NotRequired[bool]
    end_read: NotRequired[bool]
    # for `execution.box`. `child_reported` is whether bubblewrap's report, once read, said the box
    # was forked; None when the report was not read
    launch: NotRequired[object]
    child_reported: NotRequired[bool | None]
    strict_box: NotRequired[bool]
    # left out by a form that looks at no folder
    tool_folders_changed: NotRequired[Pair]
    # None when observing failed or never happened
    executor_driver_observations: ExecutorDriverGroup | None
    stand_ins: dict[str, StepResult]  # step name to result; a step not reached is absent
    reason_text: str | None
    # name to hash of each reference execution checked before the start; empty when it did not
    reference_hashes: NotRequired[dict[str, str]]
    # the wait a full pool gave; left out or None for every other run
    retry_after_seconds: NotRequired[int | None]
    # the boxes not seen empty, and which of them are listed although they were seen empty
    boxes_not_empty: NotRequired[Sequence[str]]
    listed_seen_empty: NotRequired[Sequence[str]]
    # whether the closing call's start was asked for, whatever its step recorded
    closing_start_asked: NotRequired[bool]


class OutcomeRecord(TypedDict):
    header: RecordHeader
    receipt: Receipt


class StopRecord(TypedDict):
    header: RecordHeader
    reason: str


class Repository(TypedDict):
    """The repository of a run's place, as git named it before any executor."""

    git_dir: str
    common_dir: str
    work_tree: str


class RecordedReach(TypedDict):
    """A run's reach as recorded before any executor: `shuttle.core.boundary.Reach` without what
    each box says for itself, whether the place is writable."""

    place: str
    references: Sequence[str]
    visible: Sequence[str]
    git_folders: Sequence[str]
    resolver: str | None
    area: str
    home: str
    tmp: str
    records: str
    strict_box: bool


class RunState(TypedDict, total=False):
    """The shell's state of one run, built up step by step."""

    document_path: str
    out: TextIO
    err: TextIO
    world: "Operations"
    facts: Facts
    stand_ins: dict[str, StepResult]
    problems: dict[str, str]
    problem: str
    signal: str | None
    stop_cause: str  # why the run is to stop, once known: `signal` or `stop_record`
    liveness_made: bool  # this run made and holds its liveness file
    outcome_written: bool  # the conclusion wrote the outcome record
    retry_after_seconds: int
    pool_pace: tuple[str, int, int]  # pool, margin in percentage points, window in minutes
    raw: Document
    input_text: str
    input_hash: str
    started_at: str
    ended_at: str
    clock_start: float
    run_part: str
    execution_commit: str | None
    program_look: ProgramLook
    relay_programs: Mapping[str, str]  # the relay's host programs, as the check found them
    program: str  # the program the executor was asked to run, as the launch names it
    scopes_for: Callable[
        [str, str], Any
    ]  # makes the run's `scopes` (`shuttle.shell.scoped_run.scopes_for`)
    scopes: Any  # the run's `shuttle.shell.scoped_run.Scopes`: made with the run's identity
    boundary_scope: Any  # the instruction call's identifier in `scopes`, kept once it has started
    boundary_process: Any
    memory_limit_bytes: int | None  # the cap the scope was started with, None when it has none
    run_area: str  # the run's own folder, once made
    tool_folders_before: "ToolFolderLook"
    tool_folders_after: "ToolFolderLook"
    statement_parent: str  # what the statement location's parent folder resolved to at the start
    setup_variables: dict[str, str]  # what the driver's setup passes to the executor
    checked_file: tuple[str, bytes]
    reply_work: str
    stdout_reply: str
    output_reply_to_keep: str
    executor_duration: float
    # what the instruction call left, kept before the closing call starts (a run of two calls)
    instruction_call_kept: StepResult
    # the file the closing call's reply was written to, in `closing_work`, set only when the call
    # was made, ended by itself with exit 0 inside its limit and its box was seen empty and its own
    # event stream held a reply: the one thing a statement is read from
    closing_reply: str
    # the private folder the closing call's files are in, in the records folder; removed at the
    # tear-down
    closing_work: str
    # the kept records of the text each call was sent, made from the run's own bytes before the
    # call starts (the call holds its text open as its standard input and could rewrite it)
    closing_sent_kept: dict[str, dict[str, str] | str]
    instruction_sent_kept: dict[str, dict[str, str] | str]
    # what the observing step found in the first call's event stream about its session id, the
    # calls after which the box was not seen empty, in the order they were made
    session_ids: SessionIdFacts
    length_stops: int
    boxes_not_empty: list[str]
    listed_seen_empty: list[str]  # listed in `boxes_not_empty` although seen empty
    # the setup and closing calls whose scope start Shuttle asked for
    starts_asked: list[str]
    # how the setup call ended and what ended its wait, set once the call returned: a failed
    # step's part reads "cannot tell" for a call it has no record of, so neither is read from there
    setup_call_end: tuple[str, str]
    setup_answer_judged: bool  # the setup call's reply was judged into its part
    # how the closing call ended and what ended its wait, set once the call returned, and what the
    # driver found in its event stream, set once the stream was read
    closing_call_end: tuple[str, str]
    closing_reply_found: str
    # the results of the files the step that moves the kept files has kept so far, noted as each
    # is done, for a step that does not finish
    kept_notes: dict[str, Any]
    # the final message's file, where it is the statement, and whether the step that notes it
    # finished
    statement_source: str
    observe_finished: bool
    statement_flow: str  # how the statement is asked for (shuttle.core.parts), once decided
    # the private folders in the records folder that hold the files of a call Shuttle itself
    # captures (the setup call's, the instruction call's of a run of three calls, the closing
    # call's); each removed at the tear-down
    setup_work: str
    instruction_work: str
    # where the instruction call's files are, and whether they are in the run area
    instruction_files: OutputFiles
    instruction_files_in_area: bool
    # what the driver said of the instruction call's whole event stream ("replied", "none" or "unreadable"),
    # set only once the stream was read and, for a reply, the reply file was written whole
    instruction_reply_found: str
    # the folder Shuttle took a handle on before the setup call (the place's top folder), released
    # at the tear-down
    held_place: str
    # the session id the setup call's own event stream gave: the one every later call resumes
    setup_session_id: str
    setup_sent_kept: dict[str, dict[str, str] | str]
    # what the setup call's own stream and the closing call's ended on, the version of the
    # words each was sent, set when the call was made (shuttle.core.tokens)
    setup_total: dict[str, Pair]
    closing_total: dict[str, Pair]
    setup_questions_version: str
    closing_questions_version: str
    # Set only when Shuttle started the instruction call, once the start returned: the one value
    # every reader uses to say the instruction was sent (nothing infers it from launch facts or
    # from a path)
    instruction_sent: bool
    # whether the instruction call's report said the box was forked, set once the report was read
    child_reported: bool
    # what the freeze after the setup call found (`shuttle.core.place.closing_result`, without its
    # duration); `{"ok": False}` when it could not be made or the box was not seen empty
    setup_comparison: StepResult
    setup_seconds: float  # how long the setup call took: the instruction call has what is left
    setup_session_ids: SessionIdFacts  # what the setup call's own stream said about its id
    setup_reply: str  # the file the setup call's reply was written to, in `setup_work`
    # set by the opening fingerprint; every later git call and box takes the repository from here
    repository: Repository
    opening_file_record: bytes
    # set with it: the paths a box is built from, resolved before any executor, so that what an
    # executor does to the names that led to them moves no later box
    reach: "RecordedReach"
    # the caller's own PATH, kept before Shuttle narrowed the one it starts programs with
    caller_path: str | None
    # where the place's references led before the executor started; None when git could not say
    tips_before: list[str] | None
    executor_driver_observations: ExecutorDriverGroup
    # what to do for the tool's session record and where it is (shuttle.shell.session_record)
    session_record: tuple[Literal["copy", "none", "cannot_tell"], str]
    conclusion: Conclusion


# ------------------------------------------------------------------ the operations
#
# Everything Shuttle does to the world goes through these. The shell is handed one
# `Operations` and calls its fields; the real set lives in shuttle/world/, and a test passes
# a stand-in. Each group is an immutable record (a named tuple: it is imported on every start of
# the command, and a dataclass costs about 9 ms of that) whose fields are plain functions,
# grouped by what they touch. A field that can fail raises what the real call raises (the notes
# say which).

Process = Any  # a handle the process operations made and understand; nothing else looks inside


class NotARegularFile(OSError):
    """The name holds a link, a named pipe, a device, a socket or anything else that is not a
    regular file (a folder raises IsADirectoryError instead). Both worlds raise it, by this
    class, so the shell can tell "not a file" from a look that failed."""


class ReadLines(Protocol):
    def __call__(self, path: str, limit: int, follow: bool = True, /) -> Iterator[Line]: ...


@dataclass(frozen=True, slots=True)
class FileOperations:
    """Files, by name. Text is UTF-8."""

    # a path that is not absolute is taken from the working folder; a name that is not there is
    # gone through as written; never raises
    follow: Callable[[str], "Followed"]
    # (place, folder names, most entries, most bytes, judge): every entry named as one of the names
    # at any depth of the resolved place, everything below it, and what the links there lead to;
    # the place's top `.git` is not entered. No link is followed to open anything and nothing but a
    # regular file is read. `judge` is asked of each link under a name, with (place, where it
    # leads, whether that was followed whole, whether anything is there), and answers as
    # `shuttle.core.tool_folders.link_target`. A look that passes a bound, meets a folder or file it
    # cannot read, or is told to be unknown is not whole and holds nothing
    look_tool_folders: Callable[
        [str, Sequence[str], int, int, Callable[[str, str, bool, bool], tuple[str, str]]],
        "ToolFolderLook",
    ]
    read: Callable[[str], bytes]  # a regular file, or a link to one; raises OSError
    # (FileNotFoundError, IsADirectoryError, NotARegularFile for a pipe, a device, a socket, a
    # link to one of those), and never waits on what is there
    # read_lines: (name, limit): the same file as `read`, handed back a line at a time so what is
    # held never grows with the file. Each line is its bytes without the line's end, at most
    # `limit` of them, and whether it was cut: a longer line gives its first `limit` bytes and
    # True, and the rest of it is skipped, never held. A file that ends without a line end gives
    # its last line as it is; an empty file gives none. Raises, when called, as `read` does
    read_lines: ReadLines
    # read_bounded: (name, maximum bytes to return, follow the final name)
    read_bounded: Callable[[str, int, bool], bytes]
    exists: Callable[[str], bool]  # a name is there, even if it leads nowhere
    # The name is a folder, or a link that leads to one; looks, never opens or lists. False for
    # a name that is not there, for a file and for a link that leads nowhere
    is_folder: Callable[[str], bool]
    write_new: Callable[[str, str], None]  # create, write, flush to disk; FileExistsError if there
    link: Callable[[str, str], None]  # (existing name, new name); FileExistsError if new is there
    copy: Callable[
        [str, str], None
    ]  # (existing name, new name): the same bytes, flushed; FileExistsError if new is there,
    # FileNotFoundError if existing is not, IsADirectoryError if existing is a folder,
    # NotARegularFile if existing is a link (to anything, a missing name too), a pipe, a device
    # or a socket: a link is never followed and nothing waits on what is there. At most the
    # size seen when it opened is copied. Nothing is left under the new name when it raises

    # `copy_private`, (existing name, new name): `copy` in every way, the new file made no wider
    # than readable and writable by its owner only (the process's umask can narrow that).
    copy_private: Callable[[str, str], None]
    hash: Callable[
        [str], str
    ]  # the sha256 of the file's bytes, as 64 lower-case hex digits; raises as read
    remove: Callable[[str], None]  # FileNotFoundError when there is no such name
    usable_folder: Callable[
        [str], bool
    ]  # a folder a new name can be made in; looks, writes nothing
    # The run area (shuttle.core.run_area). None of these reads a file's content except
    # `copy_path`, which copies the bytes without looking at them, and none follows a link.
    # The temporary folder run areas are made in: `TMPDIR` when it is set, else the system's;
    # absolute, links resolved. Whether the folder exists or can be used is not checked
    temporary_folder: Callable[[], str]
    make_private_folder: Callable[
        [str], None
    ]  # a new, empty folder only its owner can enter; FileExistsError if the name is taken,
    # FileNotFoundError if the folder above is not there; OSError
    make_folders: Callable[
        [str], None
    ]  # the folder and any missing folder above it; nothing if it is there; OSError (FileExistsError if the name is a file)
    copy_path: Callable[
        [str, str, Sequence[str]], None
    ]  # (existing, new, left out): a regular file as `copy` does, or a folder with everything below
    # it that is a regular file or a folder (a link, a pipe, a device or a socket below is skipped,
    # never followed or opened) except the names left out, which are relative to `existing`
    # ("a/b" leaves out that file or folder). FileExistsError if new is there, FileNotFoundError if
    # existing is not or the folder above new is not, NotARegularFile if existing itself is a link,
    # a pipe, a device or a socket. Nothing is left under the new name when it raises
    make_writable: Callable[
        [str], None
    ]  # the owner may write a regular file, and a folder with everything below it; a link is
    # never followed: NotARegularFile for one at the name itself, a link below is left as it is;
    # FileNotFoundError when nothing is there
    remove_tree: Callable[
        [str], None
    ]  # a folder and everything in it, read-only parts too; a link inside is removed, never
    # followed; FileNotFoundError when nothing is there, NotADirectoryError for a name that is not a folder
    # The lock that says a run's Shuttle is alive (shuttle.core.run_area.lock_path). A lock is
    # held by this process, on the file's own open description, until it is released or the
    # process ends however it ends; the kernel gives it back with no help from the process.
    # A held lock is not shared with a child that is started.
    create_lock: Callable[
        [str], None
    ]  # a new regular file, owner-only, made and locked; FileExistsError if the name is taken (a
    # link too), FileNotFoundError if the folder above is not there. In the moment between the
    # file being made and locked another may lock it (and remove it, as a sweep does a lock file with no area beside it): the
    # call then waits for that and makes the file again, so it returns holding the lock on the
    # file that is at the name
    try_lock: Callable[
        [str], bool
    ]  # take the lock on an existing file without waiting: True and now held, False when
    # another holds it (this process's own hold included). FileNotFoundError when nothing is
    # there or the name no longer leads to the file opened, NotARegularFile for a link, a pipe,
    # a device or a socket, IsADirectoryError for a folder: such a name is never opened for locking
    # and nothing is changed
    release_lock: Callable[
        [str, bool], None
    ]  # (name, remove): let go of a lock held by this process (no error if none is held), and
    # with `remove` first remove the file, still holding it so no other can take it between;
    # FileNotFoundError when `remove` and nothing is there
    # Looking at a folder's contents and at one name; neither opens a file or follows a link.
    list_names: Callable[
        [str, str], list[str]
    ]  # (folder, prefix): the names directly in the folder that start with the prefix, of any
    # kind, sorted; FileNotFoundError if the folder is not there, NotADirectoryError if it is not
    # a folder
    look_at: Callable[
        [str], tuple[str, bool]
    ]  # (kind, owned): kind is "missing", "file", "folder", "link" (to anything, a link that
    # leads nowhere too) or "other" (a pipe, a device, a socket); owned is whether the user the
    # command runs as owns the name itself, never what a link leads to; False for "missing"
    identity: Callable[
        [str], str | None
    ]  # the file the name leads to, links followed, as one text: its device, inode, mode, size and
    # the times of its last change to its bytes and to its status, in nanoseconds. None for a
    # name that is gone, leads nowhere, is not a regular file or cannot be looked at; never raises
    # for any of those. Two looks at one unchanged file give the same text
    # A folder held by a handle taken once, so what is looked at and removed in it is by name in
    # that very folder: no path is walked again and no link is followed at any step.
    hold_folder: Callable[
        [str], None
    ]  # take the handle; the name is looked at, never followed: FileNotFoundError when nothing
    # is there, NotADirectoryError for a link or anything that is not a folder, FileExistsError
    # when it is held already
    look_in_held: Callable[
        [str, str], tuple[str, bytes | None]
    ]  # (held folder, one name in it): the name as `look_at` says ("missing", "file", "folder",
    # "link", "other") and, for a regular file, the first 64 KiB of its bytes (None otherwise).
    # Nothing waits on a pipe. ValueError for a name that is not one name (empty, `.`, `..`, a
    # slash or a null); OSError when the folder is not held
    remove_in_held: Callable[
        [str, str], bool
    ]  # (held folder, one name in it): remove it if it is a regular file there (a link is
    # never followed and is not removed) and say True; anything else, or nothing there, removes
    # nothing and says False. The same errors as `look_in_held`
    release_held: Callable[[str], None]  # let go of the handle; no error when none is held
    # The reader of the usage command (shuttle.core.usage). The same held-folder table; a folder
    # is held by one of the two operations that take it, and let go by `release_held`.
    hold_walked_folder: Callable[
        [str], None
    ]  # take the handle of the folder at an absolute path, walked one name at a time from the
    # root with a link refused at every name, not only the last: NotADirectoryError for a link or
    # anything that is not a folder at any name, FileNotFoundError when a name is not there,
    # FileExistsError when it is held already, ValueError for a path that is not absolute or has
    # a `.` or `..` in it
    names_in_held: Callable[
        [str], list[str]
    ]  # every name directly in the held folder, of any kind, sorted; opens nothing; OSError when
    # the folder is not held
    read_in_held: Callable[
        [str, str, int], tuple[str, bytes | None]
    ]  # (held folder, one name in it, limit): ("file", all its bytes) for a regular file of at
    # most `limit` bytes; ("too_big", None) for one of more; ("missing", None) when nothing is
    # there; ("other", None) for a folder, a link (never followed), a pipe, a device or a socket.
    # Nothing waits on a pipe. ValueError for a name that is not one name; OSError when the folder
    # is not held or the file cannot be opened or read


class Starter(Protocol):
    def __call__(
        self,
        argv: Sequence[str],
        environment: Mapping[str, str],
        report: int | None = None,
        input_from: str | None = None,
        output_to: str | None = None,
        error_to: str | None = None,
    ) -> Process: ...


@dataclass(frozen=True, slots=True)
class ScopeMeans:
    """The two operations that start a scoped process or freeze a folder, held apart from the
    world's other operations so that only the scope module, which is handed them once where the
    world is built, can use them. `Operations` has no field for either."""

    # start_process: argv, environment, the number `open_report` gave or None, and the name of a
    # file the child reads as its standard input (None: nothing to read, the null device). The file
    # is opened before anything starts: FileNotFoundError and nothing started when it is not there.
    # `output_to` is a name made new for the child's standard output (None: the null device):
    # FileExistsError, or FileNotFoundError when the folder above it is not there, and nothing
    # started. `error_to` is the same for its standard error (None: the null device); the two
    # names may not be one. OSError, ValueError
    start_process: Starter
    freeze_folder: Callable[
        [Sequence[str], Mapping[str, str], bytes], "FreezeAnswer"
    ]  # (command, environment, standard input): run to its end; OSError when it cannot be started


@dataclass(frozen=True, slots=True)
class ProcessOperations:
    """Child processes. The handle is whatever `ScopeMeans.start_process` returns."""

    # (command, the PATH to look in; the process's own when left out or None): where a command is
    # found and can be run, its absolute path as found (a link is not followed), or None
    find_program: Callable[..., str | None]
    poll: Callable[[Process], int | None]  # None while running; negative: ended by that signal
    wait: Callable[
        [Process, float], int | None
    ]  # blocks up to that many seconds for the exit; the status, or None if still running
    open_report: Callable[
        [], int
    ]  # a report channel for one start: the number the child sees its write end as; OSError
    read_report: Callable[
        [Process], str
    ]  # what the child wrote to its report so far (nothing if it had none); never waits
    unscoped_children: Callable[
        [], Sequence[str]
    ]  # the command line of each running child of this process that `ScopeMeans.start_process` did not start, as one text of bounded length; OSError when the children cannot be listed
    # a report, the write end of the relay's mark pipe and this process's id
    open_relay_report: Callable[[], tuple[int, int, int]]
    read_relay_mark: Callable[[Process], str]


@dataclass(frozen=True, slots=True)
class BoundaryOperations:
    """The boundary's scope, by its unit name (shuttle.core.boundary.unit_of)."""

    show: Callable[
        [str, Sequence[str]], Mapping[str, str]
    ]  # the named properties of the unit; OSError when they cannot be read
    stop: Callable[
        [str], None
    ]  # stop the unit and everything in it; OSError when it cannot be asked
    forget: Callable[[str], None]  # clear a failed unit's record; OSError when it cannot be asked
    list_units: Callable[
        [str], Mapping[str, str]
    ]  # (pattern, with * for any text): each loaded unit, failed and inactive ones too, whose name
    # fits, to its active state; none when nothing fits; OSError when the manager cannot be asked
    resolve: Callable[[str], str]  # a path made absolute with links resolved, as the box binds it
    try_strict_box: Callable[
        [Sequence[str]], int
    ]  # run bubblewrap with these arguments, bounded in time, and give its exit status; OSError
    # when it could not be run or did not answer. Nothing of it is left running afterwards.
    try_memory_cap: Callable[
        [int, int], tuple[str, str]
    ]  # start a short scope of its own with MemoryMax and MemorySwapMax set to these numbers of
    # bytes and read back what the scope's cgroup holds as memory.max and memory.swap.max (the
    # numbers as text, or "max" where nothing caps); OSError when the scope could not be made or
    # its files not read. The scope is gone afterwards, a failed one forgotten.


@dataclass(frozen=True, slots=True)
class ClockOperations:
    """Time: a steady count of seconds for durations, and a stamp for records."""

    now: Callable[[], float]  # seconds on a clock that only goes forward
    timestamp: Callable[[], str]  # UTC, ISO 8601, milliseconds, for records
    epoch_seconds: Callable[[], int]  # whole seconds since the Unix epoch
    sleep: Callable[[float], None]  # wait that many seconds; the time a wait takes is the clock's


@dataclass(frozen=True, slots=True)
class SignalOperations:
    """The signals that ask the run itself to stop."""

    install: Callable[
        [Callable[[str], None]], Callable[[], None]
    ]  # handler gets the signal's name; returns the undo
    name_of: Callable[[int], str | None]  # a signal number's name, None if there is no such signal


@dataclass(frozen=True, slots=True)
class EnvironmentOperations:
    read_variable: Callable[[str], str | None]  # None when the variable is not set
    use_path: Callable[
        [str], None
    ]  # make this the PATH of this process: what every program it starts afterwards is found with


class LimitPassed(Exception):
    """What an operation of a world raises once its limit has passed: an operation of a world made
    for a bounded phase, and a git operation given seconds that ran out (it has tried to stop git's
    process group by then)."""


@dataclass(frozen=True, slots=True)
class LimitsOperations:
    gated: Callable[
        ["Operations", Callable[[], bool]], "Operations"
    ]  # the same operations, each of which raises LimitPassed instead of acting once the second argument says the limit has passed
    within: Callable[
        [float, Callable[[], Any]], tuple[bool, Any]
    ]  # run the function and wait at most this many seconds: (True, its value), or (False, None) when the limit passed first, the function left to end by itself; an error it raises, an interrupt or an exit included, comes out here as that error


@dataclass(frozen=True, slots=True)
class IdentityOperations:
    host_name: Callable[[], str]
    new_id: Callable[[], str]  # a fresh id: 32 lower-case hex digits, never the same twice
    random_part: Callable[
        [], str
    ]  # a fresh part of a name: 7 lower-case hex digits, seldom the same twice
    home_folder: Callable[
        [], str | None
    ]  # the home folder the system's account records give this process's user, whatever the environment says; None when the account has none
    runtime_folder: Callable[
        [], str
    ]  # the folder the system keeps this user's runtime files in (their systemd and D-Bus sockets), whatever the environment says
    package_folder: Callable[
        [], str
    ]  # the folder of the Shuttle package that is running, links resolved
    interpreter: Callable[[], str]  # the path of the Python that is running Shuttle


class PackageFacts(TypedDict):
    """What looking at the checkout around Shuttle's package found. When the folder above the
    package is not the top of a checkout, nothing else is looked at; when a path is marked,
    there is a submodule, a path has a filter attribute, git can read no object for an attribute
    file or there is no commit, git is not asked what changed."""

    top_is_parent: bool
    tracked: bool  # the package's `__init__.py` is tracked
    head: str | None  # the commit the checkout is at
    marked: bool  # a path git was told to assume unchanged or to skip
    submodules: bool
    filtered: bool  # a tracked path has a `filter` attribute
    attributes_missing: bool  # git can read no object for a tracked `.gitattributes`
    changed: bool | None  # a changed, staged, deleted or new unignored file; None: not asked


class ToolFolderLook(TypedDict):
    """One look at the coding tools' folders in the place (`shuttle.core.tool_folders`)."""

    whole: bool  # False: a bound was passed, or something could not be looked at
    # each entry at or below a folder name, or reached by a link from one: its path below the
    # place, to its type and a digest (a file's hash and whether it may be run, a link's target)
    entries: Mapping[str, tuple[str, str]]
    # the entries reached through a link, and the folder names that have such a link
    linked: Mapping[str, Sequence[str]]


class PlaceFacts(TypedDict):
    """What looking at a place found. A place that is not there, or not a git checkout, has no
    commit, nothing unclean and nothing nested."""

    exists: bool  # a folder is there
    is_checkout: bool  # the folder is the top of a git working copy
    head: str | None  # the commit the checkout is at; None when it has none
    unclean: list[str]  # names git reports as changed, or new and not ignored
    nested: list[str]  # folders, below the top, that hold a git repository of their own
    filtered: list[str]  # tracked paths with a `filter` attribute; when any, git looked no further
    attributes_missing: list[
        str
    ]  # tracked `.gitattributes` files git can read no object for; when any, git looked no further
    tracked_paths: list[str]  # every index path, once; empty when git looked no further
    submodule_entries: list[
        str
    ]  # paths of index entries of a mode outside those the look was given; when any, git looked no further


class LookedPlace(PlaceFacts):
    """The shell's whole look at a place: the world's facts and where its repository is. When the
    repository could be moved from inside the place (`shuttle.core.place.movable_repository`) the
    world's look is not made, and its facts say only that a checkout is there."""

    at: str  # the place, resolved
    git_link: bool  # the place's `.git` is a link
    git_folders: list[str]  # as `GitOperations.git_folders`; none for a `.git` link


class Followed(TypedDict):
    """A path followed one name at a time, as the kernel follows it."""

    links: list[str]  # where each link met is, with the links above it already followed
    up_from: list[str]  # each folder a ".." was taken from
    end: str  # where the path leads
    complete: bool  # False when it could not all be followed (a loop, a name not to be read)


class VisibleLook(TypedDict):
    """What looking at one folder the document lists as visible found."""

    exists: bool  # a name is there
    folder: bool  # it is a folder, or a link to one
    resolved: str  # its path with links and `..` resolved, as the box would bind it
    followed: Followed


class FreezeAnswer(NamedTuple):
    """How the freeze's command ended: its exit status (negative: ended by that signal) and what
    it wrote to standard output."""

    status: int
    output: bytes


# path (the name's own bytes), tag, mode, index id, raw id
OpeningFileId = tuple[bytes, str, str, str, str | None]


class OpeningRead(NamedTuple):
    """What the place's index lists, the files asked to be hashed, and the ids git answered."""

    entries: list[tuple[str, str, str, bytes]]  # tag, mode, index id, path
    paths: list[bytes]
    ids: list[str]


@dataclass(frozen=True, slots=True)
class GitOperations:
    """The place's repository. Every call is made with exactly the environment it is given (so
    nothing of the caller's git configuration is read) and never
    asks a question."""

    look_at_place: Callable[
        [str, Mapping[str, str], Sequence[str]], PlaceFacts
    ]  # (place, environment, the index modes of a file or a link); looks only, changes nothing there, not even the index; OSError when git cannot answer
    opening_file_ids: Callable[
        [str, Mapping[str, str], Sequence[str]], OpeningRead
    ]  # (place, environment, the index modes of a regular file): the index, the regular files on disk and the id of the bytes of each, no filter applied. Looks only; OSError if the bytes cannot be read
    git_folders: Callable[
        [str, Mapping[str, str]], list[str]
    ]  # (place, environment): the place's own git folder and the one it shares with the checkout it was made from (the same folder for a plain checkout), absolute with links resolved, without duplicates; none when git cannot say. Looks only
    ref_tips: Callable[
        [str, Mapping[str, str]], list[str]
    ]  # (place, environment): the commit each reference of the place leads to (a tag is followed to its commit; one that leads to no commit is left out) and the checked-out one, without duplicates; the references under `refs/shuttle/` are Shuttle's own and are left out. Looks only; OSError when git cannot answer
    commits_beyond: Callable[
        [str, Mapping[str, str], Sequence[str]], int
    ]  # (place, environment, tips): how many commits are reachable from the checked-out commit or any reference of the place (not those under `refs/shuttle/`) and not from `tips`. Looks only; OSError when git cannot answer, as when a tip is no longer in the repository
    commit_paths: Callable[
        [str, Mapping[str, str], str], list[str]
    ]  # (place, environment, commit id): the paths of the commit's tree, links and submodule entries included, each name whole. Looks only; ValueError for what is not a commit id, OSError when git cannot answer
    look_at_package: Callable[
        [str, Mapping[str, str]], PackageFacts
    ]  # (package folder, environment): looks only, changes nothing, runs no filter; OSError when git cannot be run or cannot answer
    freeze_reference_there: Callable[
        [str, Mapping[str, str], str], bool
    ]  # (place, environment, reference under `refs/shuttle/freeze/`): whether the repository holds that exact reference or one below its name. Looks only; OSError when git cannot answer, ValueError for a name not under that prefix
    branch_tips: Callable[
        [str, Mapping[str, str], float | None], dict[str, str]
    ]  # (place, environment, seconds): each branch of the repository (its name without `refs/heads/`) and the commit it leads to. Looks only; OSError when git cannot answer or answers in a shape not asked for. `seconds` bounds the call (None: no bound): git is stopped when it passes and LimitPassed is raised
    configured_hooks: Callable[
        [str, Mapping[str, str], float | None], list[str]
    ]  # (place, environment, seconds): the hook names in configuration visible to git, each name whole. Looks only; OSError when git cannot answer or answers in a shape not asked for. `seconds` bounds the call (None: no bound): git is stopped when it passes and LimitPassed is raised
    symbolic_branches: Callable[
        [str, Mapping[str, str], Sequence[str]], list[str]
    ]  # (place, environment, branch names): which of them are links to another branch (`git symbolic-ref`), a link that leads nowhere included, which a listing leaves out. Looks only; ValueError for a name that is not a branch name to ask about, OSError when git cannot answer
    checked_out_branches: Callable[
        [str, Mapping[str, str]], list[str]
    ]  # (place, environment): the branches checked out in any working copy of the place's repository, the place itself included, without those git marks prunable (a working copy gone from disk). Looks only; OSError when git cannot answer
    update_ref: Callable[
        [str, Mapping[str, str], str, str, str, float | None], None
    ]  # (place, environment, reference, new commit, old value, seconds): the one write of delivery, `git update-ref --no-deref`, which makes the reference lead to the new commit only when it leads to the old value now (the empty value means that it must not exist); a branch that is a link to another is refused, so it is neither written through nor replaced. `seconds` bounds both git calls together (None: no bound): past it git's process group is stopped (the stop signal, a grace, the kill) and LimitPassed is raised, and the branch is then untouched or at the new commit, never half written. ValueError for a reference not under `refs/heads/` or a value that is not a commit id (or empty, for the old value); OSError when git cannot be run or refuses the write


class LimitsFacts(TypedDict):
    """What opening the limits file found. Kind, owner, mode and size are those of the file that
    was opened, never of a second look at its name."""

    kind: Literal["missing", "unreadable", "not_regular", "file"]
    owner: int  # the owner's user number; -1 unless the kind is "file"
    mode: int  # the permission bits; 0 unless the kind is "file"
    data: bytes | None  # the file's bytes; None unless it is a "file" of no more than asked for


@dataclass(frozen=True, slots=True)
class PoolOperations:
    """The limit on runs at once (shuttle.core.pools): the two fixed paths, and the lock files of
    the slot folder. A folder named here was taken with `FileOperations.hold_folder`, and a file
    in it is one name in that very folder: no link is followed and nothing waits on a pipe. A lock
    is held by this process until `let_go` or its end, however it ends, and is not shared with a
    child that is started. ValueError for a name that is not one name; OSError (NotARegularFile for
    a link, a pipe, a device or a socket, IsADirectoryError for a folder) when a file cannot be
    opened, made or locked, and when the folder is not held."""

    limits_path: Callable[[], str]
    slots_folder: Callable[[], str]
    read_limits: Callable[
        [str, int], LimitsFacts
    ]  # (path, most bytes): looks and reads; never raises for what is at the path, never waits
    take_mutex: Callable[
        [str, str, float], bool
    ]  # (held folder, name, seconds): lock the file, made owner-only when absent, waiting at most
    # that long; False when it was not had
    try_slot: Callable[
        [str, str, bool], bool
    ]  # (held folder, name, make): lock the file without waiting: True and now held, False when
    # another holds it (this process's own hold included). With `make` an absent file is made
    # owner-only; without it, FileNotFoundError
    write_slot: Callable[
        [str, str, bytes], None
    ]  # (held folder, name, data): the held file holds exactly these bytes; OSError when it is
    # not held
    let_go: Callable[[str, str], None]  # (held folder, name): no error when none is held


@dataclass(frozen=True, slots=True)
class Operations:
    """The world, as one set of operations."""

    files: FileOperations
    processes: ProcessOperations
    boundary: BoundaryOperations
    clock: ClockOperations
    signals: SignalOperations
    environment: EnvironmentOperations
    identity: IdentityOperations
    limits: LimitsOperations
    git: GitOperations
    pools: PoolOperations
