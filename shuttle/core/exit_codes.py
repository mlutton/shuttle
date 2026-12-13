"""The run form's exit code, decided from the written receipt and nothing else.

A caller that reads only the process's exit code must not take a run that failed for one that
passed, so the number says whether the run succeeded, not only whether a record was written. The
receipt is the one source: the shell hands over the receipt it wrote and returns what this gives.
"""

from shuttle.core.shapes import Pair, Receipt

# The version of `TABLE`, published with the contract (`contract/`). It changes when a number is
# added or removed or one's meaning changes.
EXIT_CODES_VERSION = 1

SUCCEEDED = 0
NO_RECORD = 1
NOT_SUCCEEDED = 2

# The one table of the run form's exit codes. The records guide (docs/records.md) and the module docstring of
# `shuttle.shell.cli` repeat these lines word for word, and a test holds them to it. Exit 1 is
# decided where no record was written (`shuttle.core.decisions.conclude`), not from a receipt.
TABLE = (
    (SUCCEEDED, "a record was written, the ending is ended_by_itself and the executor's exit is 0"),
    (NO_RECORD, "no record was written; one line on standard error says why"),
    (
        NOT_SUCCEEDED,
        "a record was written, but the ending is not ended_by_itself or the executor's exit is not 0",
    ),
)

# The check form's exit codes (python3 -m shuttle check). It writes no record, so they say whether
# the check could be made, not how a run ended. The words are those of the module docstring of
# `shuttle.shell.check_form`, which a test holds them to.
CHECK_TABLE = (
    (0, "the check ran to its end, passing or refusing"),
    (1, "the document could not be read far enough to check"),
)


def _is(pair: Pair, expected: object) -> bool:
    # `False == 0` in Python, so a boolean is not an exit code of 0.
    held = pair["value"]
    return pair["state"] == "value" and held == expected and type(held) is type(expected)


def of_receipt(receipt: Receipt) -> int:
    """0 when the receipt says the run ended by itself and the executor exited 0, else 2."""
    ended_by_itself = _is(receipt["ending"]["ending"], "ended_by_itself")
    if ended_by_itself and _is(receipt["execution"]["exit_code"], 0):
        return SUCCEEDED
    return NOT_SUCCEEDED
