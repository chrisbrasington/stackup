"""
Today's registry results, saved to disk so repeat runs don't hit the registries.

Only the registry side is saved ("tag X currently has digest Y"). Comparing
that to what's running is done fresh every time, because it's local and free;
a stack you just updated drops off the list straight away.

Failed lookups aren't saved, so they're retried on the next run. The whole
cache is ignored once the date changes, or with --fresh.
"""

import json
import threading
from datetime import datetime

from .config import CACHE_FILE
from .images import RemoteImage


class RegistryCache:

    def __init__(self, path=CACHE_FILE, fresh=False):
        self._path = path
        self._images = {}
        self._lock = threading.Lock()   # the checker writes from several threads
        self.checked_at = datetime.now()
        self.from_earlier_run = False
        if not fresh:
            self._load_if_from_today()

    def get(self, image):
        with self._lock:
            entry = self._images.get(image)
        return RemoteImage.from_dict(entry) if entry else None

    def put(self, image, remote):
        with self._lock:
            self._images[image] = remote.to_dict()

    def save(self):
        self._path.parent.mkdir(exist_ok=True)
        contents = {
            "checked_at": self.checked_at.isoformat(timespec="seconds"),
            "images": self._images,
        }
        temp = self._path.with_suffix(".tmp")
        temp.write_text(json.dumps(contents, indent=2, sort_keys=True))
        temp.replace(self._path)   # atomic, so a crash never leaves half a file

    def _load_if_from_today(self):
        try:
            saved = json.loads(self._path.read_text())
            saved_at = datetime.fromisoformat(saved["checked_at"])
        except (OSError, ValueError, KeyError):
            return   # missing or unreadable: start fresh
        if saved_at.date() == datetime.now().date():
            self._images = saved.get("images", {})
            self.checked_at = saved_at
            self.from_earlier_run = True
