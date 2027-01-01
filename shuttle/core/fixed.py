"""The fixed values: the one list the writer and any checker both read.

Adding a value here changes the record version, and for a value the input document may name, the input version.
"""

from typing import Final

# Two version numbers, each checked on its own. The input document carries one (its key is
# `format_version`); the records carry the other (the header's `record_version`).
INPUT_VERSION = 8
# The oldest input version a document may name. A document of a version from this one to
# INPUT_VERSION is judged by the current checks and refused if it uses something added after the
# version it names. A change that is not an addition raises this number.
OLDEST_INPUT_VERSION = 2
# What was added after the oldest version, each name with the input version that added it: a field
# at the top of the request, an executor driver, and a setting added to a driver. A field or driver
# with no row is as old as the oldest. A change that adds any of the three writes its row here as
# part of its contract change.
FIELD_ADDED_IN: dict[str, int] = {"ticket": 3, "destination": 5, "box": 8}
EXECUTOR_ADDED_IN: dict[str, int] = {"pi": 4, "claude": 6}
SETTING_ADDED_IN: dict[str, int] = {"endpoint": 7}
RECORD_VERSION = 24
# The version of the notice execution adds to the instruction of a kind that expects a statement
# (shuttle.core.notice). It changes whenever the notice's fixed words do, and never for a shape.
NOTICE_VERSION = 3

# How long the closing call may run: its own limit, one fixed value for every run. The call is
# asked to answer from memory, so the figure is generous; the closing duration on each receipt is
# what a later change refines it from.
CLOSING_LIMIT_SECONDS = 60.0

# How long Shuttle gives itself to look at what the executor left, to move the kept files and to
# tear the run area down. A hang in one of these (a read that never returns) would otherwise stop
# the run before its outcome record is written, so each is bounded; the figures are a guess
# generous enough that a slow disk does not trip them and short enough that a hang is not waited
# on for long. One value each for every run: a caller cannot set them.
OBSERVE_LIMIT_SECONDS = 30.0
KEPT_FILES_LIMIT_SECONDS = 120.0
TEAR_DOWN_LIMIT_SECONDS = 60.0

# The bounds of one look at the coding tools' folders in the place (`shuttle.core.tool_folders`):
# its time, the entries at and below them, and the bytes of file content it reads. Past any, the
# receipt's `tool_folders_changed` reads "cannot tell".
TOOL_FOLDERS_LIMIT_SECONDS = 30.0
TOOL_FOLDERS_MOST_ENTRIES = 10000
TOOL_FOLDERS_MOST_BYTES = 64 * 1024 * 1024

# How long the delivery step may take in all. A repository that stops answering (a mount that
# hangs) would otherwise stop the run before its outcome record is written.
DELIVERY_LIMIT_SECONDS = 30.0

# Bounds on one call of the sweep over records, so a folder of many dead runs cannot hold a run's
# start; the clock is checked between requests, never inside one.
SWEEP_MOST_REQUESTS = 25
SWEEP_SECONDS = 2.0

# The version of the setup text a run of three calls opens with (`shuttle.core.setup`, and the
# driver's wording file). It changes whenever the words or the checks change.
SETUP_VERSION = 1
# The readiness checks the setup call may carry, each decided by Shuttle from what it observed
# (`shuttle.core.setup`); which of them a kind has is data (`shuttle/data/kinds_with_setup_call.txt`).
READINESS_CHECKS = ("run_command", "read_reference", "write_file")
# Why the setup call is not made, from the first reason that applies (`parts.setup_decision`).
# Why a check of the kind is not asked in a run (`shuttle.core.setup.asked_checks`).
CHECK_NOT_ASKED = ("changes_to_place_not_allowed",)
SETUP_NOT_ASKED = (
    "kind_without_setup_call",
    "driver_cannot_resume",
    "setup_call_not_made",
    "program_not_confirmed",
)

# How the statement was asked for (`shuttle.core.parts`). A kind that expects none has no entry.
STATEMENT_ASKED_BY = ("closing_call", "single_call")
# Why the branch the changes went to is the one it is (`shuttle.core.delivery`).
DELIVERY_BRANCH_REASONS = (
    "asked_branch",
    "repository_destination",
    "ending_not_ended_by_itself",
    "asked_branch_write_failed",
)
# Why the closing call was not made, from the first reason that applies (`parts.closing_decision`).
CLOSING_NOT_ASKED = (
    "kind_without_closing_call",
    "driver_cannot_resume",
    "stopped",
    "limit_passed",
    "place_not_frozen",
    "vendor_limit_reached",
    "no_session_id",
    "program_not_confirmed",
    "closing_folder_not_made",  # set by the step: the folder for the call's files could not be made
)
# How a call ended, as the part's record says it (`parts.how_a_call_ended`).
CALL_ENDINGS = ("by_itself", "failed", "limit_passed", "stopped", "cannot tell")

# What the receipt's `anomalies` list may hold (`shuttle.core.anomalies`): each kind, in the order
# entries are listed, with the fact an entry of that kind carries, which is also its key (an
# `entries_left_out` entry carries a second, `of`). A fact is never file contents.
ANOMALY_KINDS = {
    "link_on_a_read_path": "path",  # a path in the run area, relative to it
    "path_could_not_be_looked_at": "path",  # a path Shuttle reads whose look could not be made
    "statement_file_left_by_first_call": "path",  # likewise
    "two_session_ids": "count",  # how many `thread.started` lines the stream holds
    "session_id_not_shaped_like_one": "count",  # likewise
    "reply_stopped_at_length": "count",  # assistant replies of the instruction call that hit the cap
    "box_not_seen_empty": "call",  # one of ANOMALY_CALLS
    "child_not_started_by_the_scope_module": "command",  # its command line, cut at a fixed length
    # Said once for a kind that has more entries than ANOMALY_LIMIT: `count` is how many of that
    # kind were seen and `of` names the kind.
    "entries_left_out": "count",
}
# The most entries of one kind the list holds, so the list has a fixed upper size.
ANOMALY_LIMIT = 8
# The sites that run a scope and so can leave a box not seen empty, in the order a run makes them:
# a gate, the setup call, the freeze after it, the instruction call, the closing freeze and the
# closing call. They are the scope kinds (`shuttle.core.scope_names`), with the instruction
# call's scope (kind `executor`) named for the call.
ANOMALY_CALLS = ("gate", "setup", "setup_freeze", "instruction", "freeze", "closing")

# What the setup call can end a run before the instruction with: the reasons above that belong to
# it, "stop_not_confirmed" (the call's box was not seen empty), which is the ending of that
# name, and "execution_error" (how the call ended was not read). The first row of `shuttle.core.setup.verdict` that applies names one.
SETUP_ENDINGS = (
    "readiness_run_command_failed",
    "readiness_read_reference_failed",
    "readiness_write_file_failed",
    "place_changed_by_setup",
    "place_not_compared_after_setup",
    "no_session_id_from_setup",
    "setup_limit_passed",
    "setup_call_not_made",
    "program_not_confirmed",
    "stop_not_confirmed",
    "execution_error",
)

# The four states of a receipt field, in the one list. A field is a pair of a state and a value.
VALUE = "value"  # looked, and found this
NONE = "none"  # looked, and there is nothing
CANNOT_TELL = "cannot tell"  # could not look
NOT_BUILT = "not built"  # the step behind this field is still a stand-in
# While stand-ins exist NOT_BUILT is a state; when the last one is replaced, remove it from here.
STATES = (VALUE, NONE, CANNOT_TELL, NOT_BUILT)

# The characters a request id (and an environment variable's name) may hold. A dot is not one of
# them, so a record's name, `<id>.<kind>.json`, reads back to its id and kind unambiguously.
ID_CHARACTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"

TICKET_CHARACTERS = ID_CHARACTERS + "./#:"
TICKET_LENGTH = 128

# The kinds of record that live beside each other under one request id. A run writes the request
# and outcome records, the stop form writes the stop record, and a run holds the liveness file.
RECORD_KINDS = ("request", "outcome", "stop", "liveness")

ENDINGS = (
    "ended_by_itself",
    "time_limit",
    "memory_limit",
    "stopped_from_outside",
    "asked_for_a_human",
    "could_not_start",
    "execution_failed",
)

REASONS_BY_ENDING = {
    "ended_by_itself": (),
    "time_limit": ("time_limit",),
    "memory_limit": ("memory_limit",),
    "stopped_from_outside": ("stop_record", "signal"),
    "asked_for_a_human": (),
    "could_not_start": (
        "unknown_format_version",
        "unknown_field",
        "unknown_kind",
        "instruction_hash_mismatch",
        "reference_missing",
        "reference_hash_mismatch",
        "place_missing",
        "place_not_a_git_checkout",
        "place_has_filter_attribute",
        "place_attributes_not_readable",
        "place_has_uncommitted_changes",
        "place_has_nested_repository",
        "statement_location_occupied",
        "statement_location_in_records",
        "statement_shape_not_valid",
        "statement_shape_not_text",
        "statement_shape_control_character",
        "statement_shape_unknown_field_kind",
        "statement_shape_repeated_name",
        "statement_shape_empty_words",
        "statement_shape_too_deep",
        "statement_shape_too_large",
        "no_time_limit",
        "memory_cap_unavailable",
        "strict_box_unavailable",
        "records_location_mismatch",
        "destination_branch_not_at_opening_commit",
        "destination_branch_checked_out",
        "request_id_branch_exists",
        "destination_not_valid",
        "reach_not_valid",
        "visible_not_absolute",
        "visible_missing",
        "visible_not_a_folder",
        "visible_overlaps_the_records",
        "visible_overlaps_the_box",
        "visible_overlaps_the_runtime_folder",
        "visible_overlaps_the_home_folder",
        "unknown_executor",
        "unknown_setting",
        "missing_setting",
        "tool_not_installed",
        "program_not_visible",
        "no_login",
        "pool_full",
        "quota_not_usable",
        "quota_ahead_of_pace",
        "quota_limit_reached",
        "limits_not_usable",
        "slots_not_usable",
        "request_id_used",
        "credential_like_value",
        "gate_said_no",
        "gate_failed",
        "setup_failed",
        "readiness_run_command_failed",
        "readiness_read_reference_failed",
        "readiness_write_file_failed",
        "place_changed_by_setup",
        "place_not_compared_after_setup",
        "no_session_id_from_setup",
        "setup_limit_passed",
        "setup_call_not_made",
        "freeze_failed",
        "launch_failed",
        "program_not_started",
        "program_not_confirmed",
        "stopped",
        "records_location_unusable",
        "execution_error",
    ),
    "execution_failed": (
        "stop_not_confirmed",
        "closing_freeze_failed",
        "destination_changed",
        "delivery_failed",
        "lost",
        "execution_error",
    ),
}

REASONS = tuple(dict.fromkeys(r for ending in ENDINGS for r in REASONS_BY_ENDING[ending]))

# Failed steps, by the ending that may name them. "gates" is a step for
# "could not start"; "record" is not a step.
STEPS_BY_ENDING = {
    "could_not_start": (
        "gates",
        "input_check",
        "executor_driver_check",
        "pool",
        "id_claim",
        "setup",
        "opening_freeze",
        "setup_call",
        "launch",
    ),
    "execution_failed": ("stop_not_confirmed", "closing_freeze", "delivery"),
}

STEPS = tuple(s for steps in STEPS_BY_ENDING.values() for s in steps)

# Which failed step each reason may sit beside. "none" for a reason that names no step.
_INPUT = ("input_check",)
_INPUT_OR_DRIVER = ("input_check", "executor_driver_check")
STEPS_FOR_REASON = {
    "time_limit": (NONE,),
    "memory_limit": (NONE,),
    "stop_record": (NONE,),
    "signal": (NONE,),
    "stopped": (NONE,),
    "request_id_used": ("id_claim",),
    "records_location_unusable": ("id_claim",),
    "unknown_executor": _INPUT_OR_DRIVER,
    "unknown_setting": _INPUT_OR_DRIVER,
    "missing_setting": _INPUT_OR_DRIVER,
    "tool_not_installed": ("executor_driver_check",),
    "program_not_visible": ("executor_driver_check",),
    "no_login": ("executor_driver_check",),
    "pool_full": ("pool",),
    "quota_not_usable": ("pool",),
    "quota_ahead_of_pace": ("pool",),
    "quota_limit_reached": ("pool",),
    "limits_not_usable": ("pool",),
    "slots_not_usable": ("pool",),
    "gate_said_no": ("gates",),
    "gate_failed": ("gates",),
    "setup_failed": ("setup",),
    "readiness_run_command_failed": ("setup_call",),
    "readiness_read_reference_failed": ("setup_call",),
    "readiness_write_file_failed": ("setup_call",),
    "place_changed_by_setup": ("setup_call",),
    "place_not_compared_after_setup": ("setup_call",),
    "no_session_id_from_setup": ("setup_call",),
    "setup_limit_passed": ("setup_call",),
    "setup_call_not_made": ("setup_call",),
    "freeze_failed": ("opening_freeze",),
    "launch_failed": ("launch",),
    "program_not_started": ("launch",),
    "program_not_confirmed": ("setup_call", "launch"),
    "stop_not_confirmed": ("stop_not_confirmed",),
    "closing_freeze_failed": ("closing_freeze",),
    "destination_changed": ("delivery",),
    "delivery_failed": ("delivery",),
    "lost": (CANNOT_TELL,),
    # Execution itself broke: the step that was running, or cannot tell when that is not known.
    "execution_error": STEPS + (CANNOT_TELL,),
}
for _reason in REASONS:
    STEPS_FOR_REASON.setdefault(_reason, _INPUT)
del _reason

# The receipt: four groups, by who knows the fact. Each field has its value's type, and the states
# it can hold (the contract's outcome shape is generated from this table, so a field is added here
# and nowhere else). A type is one of RECEIPT_VALUE_TYPES. A field a step of the run fills may be
# any state, because a step still a stand-in gives "not built"; one execution reads itself, or a
# driver fills, is never "not built".
RECEIPT_VALUE_TYPES = (
    "text",
    "integer",
    "number",
    "boolean",
    "hash",  # a SHA-256 in lower-case hexadecimal
    "hashes",  # an object from a name to a hash
    "kept",  # an object {kept_at, hash}: where Shuttle kept a file, and the file's hash
    "part",  # one call's record (`shuttle.core.parts.part_record`)
    "anomalies",  # a list of entries (`ANOMALY_KINDS`)
    "tool_folders",  # a list of names among `interface.TOOL_FOLDERS`, at least one
    "unspecified",  # a field no step gives a value yet; what a caller may rely on is its states
)
_SEEN = (VALUE, NONE, CANNOT_TELL)
RECEIPT_FIELDS: dict[str, dict[str, tuple[str, tuple[str, ...]]]] = {
    "ending": {
        "ending": ("text", _SEEN),
        "reason": ("text", _SEEN),
        "failed_step": ("text", _SEEN),
        "reason_text": ("text", _SEEN),
        "receipt_id": ("text", _SEEN),
        "everything_stopped": ("boolean", STATES),
        # how long a caller refused for a full pool should wait; a value only for that refusal
        # of a pool whose limit is above 0
        "retry_after_seconds": ("integer", _SEEN),
    },
    "execution": {
        "execution_version": ("text", _SEEN),
        "execution_commit": ("text", _SEEN),
        "program_found_at": ("text", _SEEN),
        "program_resolves_to": ("text", _SEEN),
        "program_identity": ("text", _SEEN),
        "host": ("text", _SEEN),
        # which box the instruction call was given
        "box": ("text", _SEEN),
        "started_at": ("text", _SEEN),
        "ended_at": ("text", _SEEN),
        "observed_runtime": ("unspecified", STATES),
        "duration_gates_seconds": ("number", STATES),
        "duration_opening_freeze_seconds": ("number", STATES),
        "duration_executor_seconds": ("number", _SEEN),
        "duration_closing_freeze_seconds": ("number", STATES),
        "duration_delivery_seconds": ("number", _SEEN),
        "input_hash": ("hash", _SEEN),
        "reference_hashes": ("hashes", _SEEN),
        "fingerprint_before": ("text", STATES),
        "fingerprint_after": ("text", STATES),
        "closing_reference": ("text", STATES),
        "changed_nothing": ("boolean", STATES),
        "tool_folders_changed": ("tool_folders", _SEEN),
        "files_added": ("integer", STATES),
        "files_changed": ("integer", STATES),
        "files_deleted": ("integer", STATES),
        "files_list_kept_file": ("unspecified", STATES),
        "delivered": ("text", _SEEN),
        "delivery_branch": ("text", _SEEN),
        "delivery_branch_reason": ("text", _SEEN),
        "exit_code": ("integer", _SEEN),
        "signal": ("text", _SEEN),
        "peak_memory_bytes": ("unspecified", STATES),
        "processor_time_seconds": ("unspecified", STATES),
        "session_file_kept_at": ("kept", STATES),
        "standard_output_kept": ("kept", STATES),
        "standard_error_kept": ("kept", STATES),
        "final_message_kept": ("kept", STATES),
        "instruction_sent_kept": ("kept", STATES),
        "instruction_statement_file_kept": ("kept", STATES),
        "setup_sent_kept": ("kept", STATES),
        "setup_standard_output_kept": ("kept", STATES),
        "setup_standard_error_kept": ("kept", STATES),
        "setup_final_message_kept": ("kept", STATES),
        "closing_sent_kept": ("kept", STATES),
        "closing_standard_output_kept": ("kept", STATES),
        "closing_standard_error_kept": ("kept", STATES),
        "closing_final_message_kept": ("kept", STATES),
        "statement_asked_by": ("text", STATES),
        "setup_part": ("part", STATES),
        "instruction_part": ("part", STATES),
        "closing_part": ("part", STATES),
        "anomalies": ("anomalies", STATES),
        "teardown_failure": ("text", STATES),
        "stop_reason": ("text", STATES),
        "stop_asker": ("text", STATES),
        "setup_questions_version": ("text", STATES),
        "closing_questions_version": ("text", STATES),
        "setup_tokens_in": ("number", STATES),
        "setup_tokens_out": ("number", STATES),
        "setup_tokens_cached": ("number", STATES),
        "instruction_tokens_in": ("number", STATES),
        "instruction_tokens_out": ("number", STATES),
        "instruction_tokens_cached": ("number", STATES),
        "closing_tokens_in": ("number", STATES),
        "closing_tokens_out": ("number", STATES),
        "closing_tokens_cached": ("number", STATES),
        "framework_tokens_in": ("number", STATES),
        "framework_tokens_out": ("number", STATES),
        "framework_tokens_cached": ("number", STATES),
    },
    "executor_driver": {
        "executor_driver_name": ("text", _SEEN),
        "executor_driver_version": ("text", _SEEN),
        "tool_version": ("text", _SEEN),
        "model": ("text", _SEEN),
        "effort": ("text", _SEEN),
        "tokens_in": ("number", _SEEN),
        "tokens_out": ("number", _SEEN),
        "tokens_cached": ("number", _SEEN),
        "activity": ("integer", _SEEN),
        "session_id": ("text", _SEEN),
        "refused_actions": ("unspecified", _SEEN),
        "quota_level": ("number", _SEEN),
        "quota_window_minutes": ("integer", _SEEN),
        "vendor_limit_reached": ("boolean", _SEEN),
        "vendor_limit_reset": ("number", _SEEN),
        "tool_made_own_commits": ("boolean", _SEEN),
        "load_lists_differ": ("boolean", _SEEN),
        "load_lists_kept_file": ("unspecified", _SEEN),
        "changed_self_loaded_file": ("boolean", _SEEN),
        "waiting_question": ("text", _SEEN),
    },
    "executor": {
        "statement_state": ("text", STATES),
        "statement_hash": ("text", STATES),
        "statement_location": ("text", STATES),
        "statement_shape_hash": ("hash", STATES),
    },
}
RECEIPT_GROUPS = {group: tuple(fields) for group, fields in RECEIPT_FIELDS.items()}

# The input document, field by field: the field's type and whether the document must carry it.
# The contract's request shape is generated from this table and `shuttle.core.decisions` reads its
# field names from it, so a field is added here and nowhere else. A type is a word below, or a
# tuple of the words the field may hold:
#   text          a string
#   nonblank      a string that is not empty
#   id            1 to 64 characters of ID_CHARACTERS
#   integer       a whole number (a boolean is not one)
#   nonnegative   a whole number from 0
#   time          a number of seconds in the range `shuttle.core.boundary` allows
#   memory        a whole number of bytes in the range `shuttle.core.boundary` allows
#   hash          a SHA-256 in lower-case hexadecimal
#   ticket        1 to TICKET_LENGTH characters of TICKET_CHARACTERS
#   kind          one of the kinds listed in `shuttle/data/kinds_*.txt`
#   shape         the shape of the statement (`shuttle.core.statement_shape` says what it holds)
#   texts         a list of strings
#   names         a list of environment variable names
#   destination   an object: {"kind": "none"}, {"kind": "repository"} or {"kind": "branch", "branch": a name}
#   executor, references, gates, reach    an object, or a list of objects, described below
# "always" is a field the document must carry; "optional" one it may leave out;
# "with_statement" one a kind that expects a statement must carry (and another may); and
# "only_with_statement" one such a kind must carry and any other kind must not. The instruction and
# its hash are given together or not at all.
REQUEST_FIELDS: dict[str, tuple[str | tuple[str, ...], str]] = {
    "format_version": ("integer", "always"),
    "request_id": ("id", "optional"),  # left out, Shuttle makes one and prints it
    "records_location": ("nonblank", "always"),
    "thread": ("nonblank", "always"),
    "round": ("integer", "always"),
    "kind": ("kind", "always"),
    "parent_session": ("nonblank", "optional"),
    "asked_by": ("nonblank", "optional"),
    "ticket": ("ticket", "optional"),  # kept in both records; Shuttle reads nothing from it
    "time_limit_seconds": ("time", "always"),
    "environment": ("names", "optional"),
    "executor": ("executor", "always"),
    "instruction": ("text", "with_statement"),
    "instruction_hash": ("hash", "with_statement"),
    "references": ("references", "optional"),
    "gates": ("gates", "optional"),
    "statement_location": ("text", "only_with_statement"),
    "statement_shape": ("shape", "only_with_statement"),
    "reach": ("reach", "optional"),
    "place": ("nonblank", "always"),  # the input check refuses a document without one
    "freeze_limit_seconds": ("time", "optional"),
    "memory_limit_bytes": ("memory", "optional"),
    "network": (("on", "off"), "optional"),
    "box": (("ordinary", "strict"), "optional"),  # left out means ordinary
    "changes_to_place": (("allowed", "not"), "optional"),
    "destination": ("destination", "optional"),  # absent means {"kind": "none"}
}
REFERENCE_FIELDS = {
    "name": "nonblank",
    "path": "nonblank",
    "hash": "nonblank",
    "size": "nonnegative",
    "hash_source": "nonblank",
}
GATE_FIELDS = {
    "name": "nonblank",
    "command": "nonblank",
    "arguments": "texts",
    "limit_seconds": "time",
}

# The mark a stand-in step puts on what it returns.
STAND_IN_KEY: Final = "stand_in"
