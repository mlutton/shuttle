"""Starts the command with the limit on runs at once looked for in a test's own folders.

    python3 pool_launcher.py <limits file> <slot folder> <form> <input document>

The shipped command has no option that moves either path; only this launcher hands it a world
that does, so no test reads the machine's own limits file or slot folder. It is also the one place
a user number of 0 is made up: a test cannot make a file that root owns.
"""

import dataclasses
import os
import sys

# in place of this folder, whose modules must not shadow any the command imports
sys.path[0] = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from shuttle.shell import cli  # noqa: E402
from shuttle.world import real  # noqa: E402


def main() -> None:
    limits, slots = sys.argv[1:3]
    del sys.argv[1:3]
    pools = real.OPERATIONS.pools

    def read_limits(path, most):
        facts = pools.read_limits(path, most)
        if facts["kind"] == "file" and facts["owner"] == os.getuid():
            facts = {**facts, "owner": 0}
        return facts

    world = dataclasses.replace(
        real.OPERATIONS,
        pools=dataclasses.replace(
            pools,
            limits_path=lambda: limits,
            slots_folder=lambda: slots,
            read_limits=read_limits,
        ),
    )
    real.start(lambda argv, out, err, _, means: cli.main(argv, out, err, world, means))


if __name__ == "__main__":
    main()
