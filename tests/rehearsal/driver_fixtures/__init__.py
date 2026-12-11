"""What a test needs to run on each executor driver: one module per driver, named for it.

A driver's module holds `SETTINGS`, a valid value for every key of the driver's own `SETTINGS`,
and `DOCUMENT`, the further request fields its check needs. A test that needs these for each driver
in the table asks here, so a driver added without such a module fails by name rather than going
untested.
"""

import copy
import importlib

# The driver module comes in under another name: importing a submodule of this package that has
# the same name binds that name here.
from shuttle.core.drivers import codex as _tool_driver_module
from shuttle.core.drivers import interface, table

# The driver the harness's tests of a tool run on, named here so that a further driver in the
# table never changes which one they get.
TOOL_DRIVER = _tool_driver_module.NAME


def of(name):
    """The fixture module of the driver `name`; the test fails, naming the file, without one."""
    module = f"{__name__}.{name}"
    try:
        return importlib.import_module(module)
    except ModuleNotFoundError as error:
        if error.name != module:
            raise
        raise AssertionError(
            f"the driver {name!r} has no test fixture: write tests/rehearsal/driver_fixtures/{name}.py"
        ) from error


def fields(name):
    """The request fields that name the driver, with the settings it requires and no other, and
    the further fields its check needs."""
    fixture = of(name)
    required = {
        setting: fixture.SETTINGS[setting]
        for setting, (_, needed) in table.DRIVERS[name].SETTINGS.items()
        if needed
    }
    executor = {"name": name, "settings": required}
    return copy.deepcopy({"executor": executor, **fixture.DOCUMENT})


def pool_limits(runs_at_once):
    """What a limits file holds, with the same figures for every pool: it names exactly the
    pools, whatever drivers there are."""
    figures = {
        "runs_at_once": runs_at_once,
        "typical_run_seconds": 1200,
        "retry_spread_seconds": 0,
    }
    return {"format_version": 1, "pools": {pool: dict(figures) for pool in interface.POOLS}}
