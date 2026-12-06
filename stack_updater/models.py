"""Stack and Service: the things the menu shows and the runner updates."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class Status(str, Enum):
    """Where a service stands. Only UNKNOWN services get checked."""
    UNKNOWN = "unknown"   # not checked yet
    UPDATE = "update"     # the registry has a newer image
    CURRENT = "current"   # already running the newest image
    LOCAL = "local"       # built on this machine; you manage it
    STOPPED = "stopped"   # container isn't running; never pulled or started
    EXCLUDED = "excluded" # left out by ONLY_SERVICES in .env
    ERROR = "error"       # the check failed (the note says why)


@dataclass
class Service:
    """One container in a stack."""
    name: str
    image: str            # as written in the compose file, e.g. "postgres:17"
    container_id: str
    status: Status = Status.UNKNOWN
    current: str = ""     # what's running, e.g. "v3.31.0"
    latest: str = ""      # what the registry has, e.g. "v3.32.0"
    note: str = ""        # why, when the check failed

    def mark(self, status, note=""):
        self.status, self.note = status, note

    def mark_update(self, current, latest):
        self.status, self.current, self.latest = Status.UPDATE, current, latest


@dataclass
class Stack:
    """One folder with a compose file and at least one container."""
    name: str
    folder: Path
    services: list = field(default_factory=list)
    selected: bool = False

    def with_status(self, status):
        return [s for s in self.services if s.status == status]

    @property
    def outdated(self):
        return self.with_status(Status.UPDATE)

    @property
    def is_up_to_date(self):
        """Everything we checked is current (and we checked something)."""
        checked = [s for s in self.services
                   if s.status in (Status.CURRENT, Status.UPDATE, Status.ERROR)]
        return bool(checked) and all(s.status == Status.CURRENT for s in checked)

    @property
    def is_stopped(self):
        return all(s.status == Status.STOPPED for s in self.services)
