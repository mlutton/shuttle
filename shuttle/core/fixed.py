"""The fixed values: the one list the writer and any checker both read.

Adding a value here changes the record version, and for a value the input document may name, the input version.
"""

from typing import Final

# Two version numbers, each checked on its own. The input document carries one (its key is
# `format_version`); the records carry the other (the header's `record_version`).
INPUT_VERSION = 1
RECORD_VERSION = 12
# The version of the notice execution adds to the instruction of a kind that expects a statement
# (shuttle.core.notice). It changes whenever the notice's fixed words do.
NOTICE_VERSION = 2

# How long the closing call may run: its own limit, one fixed value for every run. The call is
# asked to answer from memory, so the figure is generous; the closing duration on each receipt is
# what a later change refines it from.
CLOSING_LIMIT_SECONDS = 60.0

# The version of the setup text a run of three calls opens with (`shuttle.core.setup`, and the
# driver's wording file). It changes whenever the words or the checks change.
SETUP_VERSION = 1
# The readiness checks the setup call may carry, each decided by Shuttle from what it observed
# (`shuttle.core.setup`); which of them a kind has is data (`shuttle/data/kinds_with_setup_call.txt`).
READINESS_CHECKS = ("run_command", "read_reference", "write_file")
# Why the setup call is not made, from the first reason that applies (`parts.setup_decision`).
# Why a check of the kind is not asked in a run (`shuttle.core.setup.asked_checks`).
CHECK_NOT_ASKED = ("changes_to_place_not_allowed",)
SETUP_NOT_ASKED = ("kind_without_setup_call", "driver_cannot_resume", "setup_call_not_made")

# How the statement was asked for (`shuttle.core.parts`). A kind that expects none has no entry.
STATEMENT_ASKED_BY = ("closing_call", "single_call")
# Why the closing call was not made, from the first reason that applies (`parts.closing_decision`).
CLOSING_NOT_ASKED = (
    "kind_without_closing_call",
    "driver_cannot_resume",
    "stopped",
    "limit_passed",
    "place_not_frozen",
    "vendor_limit_reached",
    "no_session_id",
    "closing_folder_not_made",  # set by the step: the folder for the call's files could not be made
)
# How a call ended, as the part's record says it (`parts.how_a_call_ended`).
CALL_ENDINGS = ("by_itself", "failed", "limit_passed", "stopped")

# What the receipt's `anomalies` list may hold (`shuttle.core.anomalies`): each kind, in the order
# entries are listed, with the fact an entry of that kind carries, which is also its key (an
# `entries_left_out` entry carries a second, `of`). A fact is never file contents.
ANOMALY_KINDS = {
    "link_on_a_read_path": "path",  # a path in the run area, relative to it
    "path_could_not_be_looked_at": "path",  # a path Shuttle reads whose look could not be made
    "statement_file_left_by_first_call": "path",  # likewise
    "two_session_ids": "count",  # how many `thread.started` lines the stream holds
    "session_id_not_shaped_like_one": "count",  # likewise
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
# it, and "stop_not_confirmed" (the call's box was not seen empty), which is the ending of that
# name. The first row of `shuttle.core.setup.verdict` that applies names one.
SETUP_ENDINGS = (
    "readiness_run_command_failed",
    "readiness_read_reference_failed",
    "readiness_write_file_failed",
    "place_changed_by_setup",
    "place_not_compared_after_setup",
    "no_session_id_from_setup",
    "setup_limit_passed",
    "setup_call_not_made",
    "stop_not_confirmed",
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

# The kinds of record that live beside each other under one request id. Only the request and
# outcome records are written; the stop record and the liveness file have their names reserved
# here and nothing more is defined for them yet.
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
        "place_has_uncommitted_changes",
        "place_has_nested_repository",
        "statement_location_occupied",
        "statement_location_in_records",
        "no_time_limit",
        "memory_cap_unavailable",
        "records_location_mismatch",
        "destination_branch_not_at_opening_commit",
        "destination_branch_checked_out",
        "request_id_branch_exists",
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

# The receipt: four groups, by who knows the fact.
RECEIPT_GROUPS = {
    "ending": (
        "ending",
        "reason",
        "failed_step",
        "reason_text",
        "receipt_id",
        "everything_stopped",
    ),
    "execution": (
        "execution_version",
        "host",
        "started_at",
        "ended_at",
        "observed_runtime",
        "duration_gates_seconds",
        "duration_opening_freeze_seconds",
        "duration_executor_seconds",
        "duration_closing_freeze_seconds",
        "duration_delivery_seconds",
        "input_hash",
        "reference_hashes",
        "fingerprint_before",
        "fingerprint_after",
        "changed_nothing",
        "files_added",
        "files_changed",
        "files_deleted",
        "files_list_kept_file",
        "delivered",
        "delivery_branch",
        "delivery_branch_reason",
        "exit_code",
        "signal",
        "peak_memory_bytes",
        "processor_time_seconds",
        "session_file_kept_at",
        "standard_output_kept",
        "standard_error_kept",
        "final_message_kept",
        "instruction_sent_kept",
        "instruction_statement_file_kept",
        "setup_sent_kept",
        "setup_standard_output_kept",
        "setup_standard_error_kept",
        "setup_final_message_kept",
        "closing_sent_kept",
        "closing_standard_output_kept",
        "closing_standard_error_kept",
        "closing_final_message_kept",
        "statement_asked_by",
        "setup_part",
        "instruction_part",
        "closing_part",
        "anomalies",
        "teardown_failure",
        "stop_reason",
        "stop_asker",
        "setup_questions_version",
        "closing_questions_version",
        "setup_tokens_in",
        "setup_tokens_out",
        "setup_tokens_cached",
        "instruction_tokens_in",
        "instruction_tokens_out",
        "instruction_tokens_cached",
        "closing_tokens_in",
        "closing_tokens_out",
        "closing_tokens_cached",
        "framework_tokens_in",
        "framework_tokens_out",
        "framework_tokens_cached",
    ),
    "executor_driver": (
        "executor_driver_name",
        "executor_driver_version",
        "tool_version",
        "model",
        "effort",
        "tokens_in",
        "tokens_out",
        "tokens_cached",
        "activity",
        "session_id",
        "refused_actions",
        "quota_level",
        "vendor_limit_reached",
        "vendor_limit_reset",
        "tool_made_own_commits",
        "load_lists_differ",
        "load_lists_kept_file",
        "changed_self_loaded_file",
        "waiting_question",
    ),
    "executor": (
        "statement_state",
        "statement_hash",
        "statement_location",
        "claim",
    ),
}

# The mark a stand-in step puts on what it returns.
STAND_IN_KEY: Final = "stand_in"
