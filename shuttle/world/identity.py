"""Who and what: the real set."""

import os
import pwd
import socket
import sys
import uuid

from shuttle.core.shapes import IdentityOperations


def host_name() -> str:
    return socket.gethostname()


def new_id() -> str:
    return uuid.uuid4().hex


def random_part() -> str:
    return uuid.uuid4().hex[:7]


def home_folder() -> str | None:
    """The home folder in the account records, not the one the caller's `HOME` names."""
    try:
        home = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return None
    return home if home.startswith("/") else None


def runtime_folder() -> str:
    """Where systemd makes the user's runtime folder, whatever `XDG_RUNTIME_DIR` says."""
    return f"/run/user/{os.getuid()}"


def package_folder() -> str:
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def interpreter() -> str:
    return sys.executable


IDENTITY = IdentityOperations(
    host_name=host_name,
    new_id=new_id,
    random_part=random_part,
    home_folder=home_folder,
    runtime_folder=runtime_folder,
    package_folder=package_folder,
    interpreter=interpreter,
)
