"""The executor drivers, by the name a document gives. The one place that names them."""

from shuttle.core.drivers import claude, codex, command, pi
from shuttle.core.drivers.interface import Driver

DRIVERS: dict[str, Driver] = {
    command.NAME: command,
    codex.NAME: codex,
    pi.NAME: pi,
    claude.NAME: claude,
}
