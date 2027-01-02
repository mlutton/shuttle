"""What every executor driver offers, so the shell and the document check never name one.

A driver is a module (no base class) with these functions and constants; the table in
`shuttle.core.drivers.table` maps a driver's name to its module, and that table is the only place
that names one. Every function is pure. A driver never names an ending: it says what it saw, and
the decisions read that.
"""

from collections.abc import Iterable, Mapping
from typing import Protocol

from shuttle.core.shapes import (
    DriverFacts,
    LaunchContext,
    LaunchSpec,
    Line,
    Observed,
    OutputFiles,
    SavedOutput,
    Settings,
    SetupRequest,
    StatementArrival,
)

# The pools a run can belong to, by the kind of its executor (shuttle.core.pools). The limits file
# names exactly these, whether or not a driver of each exists.
POOLS = ("codex", "claude", "local")

# The folders of coding tools that each receipt says changed or not in the place
# (`shuttle.core.tool_folders`). Here because a tool's name is written only in this folder.
TOOL_FOLDERS = (".agents", ".aws", ".codex")


class Driver(Protocol):
    NAME: str
    # The pool the driver's runs count against, one of POOLS; None for a driver that is never
    # limited.
    POOL: str | None
    # None when the driver has no window to pace: its pools are never paced.
    QUOTA_WINDOW_MINUTES: int | None
    VERSION: str
    # The settings the driver takes, each with its type (as `fixed.REQUEST_FIELDS` says types) and
    # whether the document must give it; the contract's request shape is generated from this.
    SETTINGS: dict[str, tuple[str, bool]]
    # The caller's variables the driver looks at (its tool's home, say); the shell reads exactly
    # these and hands them to `login_path` and `setup_requests`.
    READS: tuple[str, ...]
    # The notice tells the tool which; only a "reply" tool's final message is taken as the statement.
    STATEMENT: StatementArrival
    # Whether the tool can be asked again in the session it started, by the id its own first
    # call's output gave. A driver that says so offers `resume_launch` and `closing_output_files`;
    # one that does not never has them called.
    RESUMES: bool
    # Whether a strict box may be asked of this driver; one that does not take it is refused
    # `box: "strict"` before its `check` is asked.
    TAKES_STRICT_BOX: bool
    REPLY_IN_OUTPUT: bool
    # The name of the driver's own wording file under `shuttle/data/` (the setup text and the
    # closing text, `shuttle.core.setup.parse_wording`); empty for a driver that cannot resume.
    WORDING: str

    def endpoint(self, settings: Settings) -> tuple[str, int] | None:
        """The one host and port the box may reach when the settings name it; None for a driver
        that takes no such setting, or for settings that name none."""
        ...

    def settings_refusal(self, settings: Settings) -> tuple[str, str] | None:
        """(reason code, one line) when the settings are not this driver's, else None."""
        ...

    def program(self, settings: Settings) -> str:
        """The program the shell looks for, to fill `DriverFacts.tool_found`. The box must show the
        file it is found at and the file that path leads to (the check refuses it otherwise, for every
        driver)."""
        ...

    def login_path(self, environment: Mapping[str, str]) -> str | None:
        """The name of the login file, or None when the tool has none or it cannot be placed.
        The shell asks only whether it is there."""
        ...

    def check(self, settings: Settings, facts: DriverFacts) -> tuple[str, str] | None:
        """(reason code, one line) when the run is refused, else None. It never opens a login.
        `facts` holds what was seen of the tool and what the document asks for, its
        kind and its memory limit among them (`DriverFacts`)."""
        ...

    def setup_requests(
        self, settings: Settings, environment: Mapping[str, str]
    ) -> list[SetupRequest]:
        """What the tool asks of the run area (shuttle.core.run_area)."""
        ...

    def launch(self, settings: Settings, context: LaunchContext) -> LaunchSpec:
        """The one command to start. It exits when done; the instruction reaches it on standard
        input, never on the command line."""
        ...

    def is_session_id(self, text: str) -> bool:
        """Whether `text` has the shape of this tool's session ids. Only such an id is ever put on
        a command line to resume a session, so a value that would be read as an option, or as
        anything else, is never given to the tool."""
        ...

    def resume_launch(
        self, settings: Settings, context: LaunchContext, session_id: str
    ) -> LaunchSpec:
        """The command that asks the session again, for a driver that resumes. Every option comes
        before the resume word and the id, and the prompt is read from standard input. Whether the
        place may be changed is `context["changes_allowed"]`, as for `launch`; its output goes
        where `closing_output_files` says. A driver that cannot resume raises RuntimeError."""
        ...

    def closing_output_files(self, folder: str) -> OutputFiles:
        """Where the resumed call's standard output and standard error go: names in `folder`,
        which is Shuttle's own and never in any box. A driver that cannot resume raises
        RuntimeError."""
        ...

    def closing_reply(self, lines: Iterable[Line] | None) -> tuple[str, str | None]:
        """(what was found, the reply) in the resumed call's own event stream, as a pure function
        of its lines: "replied" with the reply's text, "none", or "unreadable" (a line cut for its
        length or not whole where the reply would be: nothing is guessed). A driver that cannot
        resume raises RuntimeError."""
        ...

    def call_reply(self, lines: Iterable[Line] | None) -> tuple[str, str | None]:
        """What `closing_reply` says, for the reply of a call other than the closing one. Drivers
        that resume or declare REPLY_IN_OUTPUT offer this reader; other drivers raise
        RuntimeError."""
        ...

    def setup_launch(self, settings: Settings, context: LaunchContext) -> LaunchSpec:
        """The command that starts the session with the setup call: the first call of a run of
        three calls. The prompt is read from standard input and no file is named for the tool to
        leave its reply in: the reply is read from the call's own event stream (`call_reply`). The
        later calls resume this session by the id its output gave. A driver that cannot resume
        raises RuntimeError."""
        ...

    def ran_command(self, lines: Iterable[Line] | None, command: str) -> tuple[str, str | None]:
        """(what was found, the command's output) in a call's own event stream, read a line at a
        time: "ran" with the output of a completed command item whose command holds `command` and
        that ended well, "failed" when such a command ended with a failure, "not_seen" when the
        stream holds none, "unreadable" when a line was cut for its length or was not a JSON
        object (nothing is guessed). A driver that cannot resume raises RuntimeError."""
        ...

    def output_files(self, run_area: str) -> OutputFiles:
        """Where the tool leaves what `observe` reads and what the run keeps, inside the run area:
        its standard output and standard error (the run makes these files, so the tool is started
        with them), and its final message when it has one (the tool is told this name)."""
        ...

    def session_record_path(self) -> tuple[str, ...] | None:
        """Where the tool writes its session record, below the run area: a regular-expression
        pattern for each name on the way, the last for the record's own name; None when the tool
        has none. A pattern matches a whole name."""
        ...

    def observe(self, settings: Settings, saved: SavedOutput) -> Observed:
        """The driver group of the receipt, and whether the tool gave a final message, from what it left."""
        ...

    def declare(self) -> dict[str, list[str]]:
        """What the tool loads by itself, what it runs by itself, and what it needs set up."""
        ...
