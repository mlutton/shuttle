"""A box call as a site hands it to the scope module, for the tests that start a scope on the
simulated world: the tool is bubblewrap's child, the report is opened as a site opens it, and each
file is left out unless a test names it."""

import dataclasses

from shuttle.core import boundary
from shuttle.core.scope_runs import BoxCall

REACH: boundary.Reach = {
    "place": "/place",
    "area": "/area",
    "home": "/area/home",
    "tmp": "/area/tmp",
    "references": [],
    "visible": [],
    "git_folders": [],
    "place_writable": True,
    "resolver": None,
    "records": "/rec",
    "strict_box": False,
}
CAP = 64 * 1024 * 1024


def a_box_call(report: int, command: str = "tool", capped: bool = False, **changes) -> BoxCall:
    """A call of `command` with the limit of five seconds, over `report` (a descriptor the test
    opened, as the site does before it hands the call over). `capped` gives it a memory cap."""
    call = BoxCall(
        5,
        (command,),
        (),
        REACH,
        CAP if capped else None,
        {},
        report,
        None,
        None,
        None,
    )
    return dataclasses.replace(call, **changes)


def opened(operations, command: str = "tool", capped: bool = False, **changes) -> BoxCall:
    """`a_box_call` with its report opened in `operations`' world."""
    return a_box_call(operations.processes.open_report(), command, capped, **changes)
