"""
Pulls and restarts the chosen stacks, one at a time, printing each step.

Press q at any time to stop. A pull in progress is cancelled right away
(harmless: nothing is using the new image yet). A restart in progress is
allowed to finish, so no stack is left half-restarted.
"""

import os
import re
import select
import subprocess
import sys
import termios
import threading
import time
import tty
from enum import Enum

from . import docker
from .config import STACKS_ROOT
from .terminal import bold, dim, green, red, yellow


class Result(str, Enum):
    UPDATED = "updated"
    FAILED = "failed"
    STOPPED = "stopped"   # q pressed while this stack was in progress
    SKIPPED = "skipped"   # q pressed before this stack started


RESULT_COLORS = {
    Result.UPDATED: green,
    Result.FAILED: red,
    Result.STOPPED: yellow,
    Result.SKIPPED: dim,
}

# docker compose pull repeats these for every layer; hide them.
NOISY_PULL_LINES = re.compile(
    r"Downloading|Extracting|Waiting|Verifying|Download complete|"
    r"Pull complete|Already exists|Pulling fs layer")


def update_stacks(stacks, dry_run=False):
    """Update every selected stack, then print a summary."""
    chosen = [s for s in stacks if s.selected]
    print(bold(f"\nUpdating {len(chosen)} stacks") + dim("   (press q to stop)\n"))

    results = {}
    with QuitKey() as quit_key:
        steps = StepRunner(quit_key, dry_run)
        updater = StackUpdater(steps, quit_key, dry_run)

        for number, stack in enumerate(chosen, 1):
            if quit_key.pressed:
                results[stack.name] = Result.SKIPPED
                continue
            print(bold(f"[{number}/{len(chosen)}] {stack.name}"))
            results[stack.name] = updater.update(stack)
            print()

        _clean_up_old_images(results, quit_key, steps)

    _print_summary(results, dry_run)


def _clean_up_old_images(results, quit_key, steps):
    """Prune the images the updates replaced, but only after a clean run.

    If a restart failed, the old image is the one that still works. Pruning
    would delete it (nothing uses it any more), so keep it for a rollback.
    """
    if quit_key.pressed or Result.UPDATED not in results.values():
        return
    if Result.FAILED in results.values():
        print(yellow("Skipping cleanup: something failed, so old images are kept "
                     "in case you need to roll back.\n"))
        return
    print(bold("Cleaning up old images"))
    steps.run([docker.engine(), "image", "prune", "-f"], STACKS_ROOT)
    print()


def _print_summary(results, dry_run):
    print(bold("Summary"))
    for name, result in results.items():
        print(f"  {name:<24} {RESULT_COLORS[result](result.value)}")
    if dry_run:
        print(dim("\n(dry run: nothing was changed)"))


class StackUpdater:
    """Pull, restart, and report on one stack."""

    def __init__(self, steps, quit_key, dry_run):
        self._steps = steps
        self._quit_key = quit_key
        self._dry_run = dry_run
        self._compose = docker.compose_cmd()

    def update(self, stack):
        services = [s.name for s in stack.outdated]

        print(f"  -> Pulling new images: {', '.join(services)}")
        pulled = self._steps.run(self._compose + ["pull", *services], stack.folder,
                                 cancellable=True)
        if self._quit_key.pressed:
            print(yellow("  Stopped before restarting. Nothing was restarted."))
            return Result.STOPPED
        if not pulled:
            print(red("  x Pull failed. Leaving this stack as it was."))
            return Result.FAILED

        # --no-deps: restart only these services, never start a stopped dependency.
        # --force-recreate: podman-compose won't recreate a container just
        # because its image changed, so it would keep running the old one.
        up = ["up", "-d", "--no-deps"]
        if docker.engine() == "podman":
            up.append("--force-recreate")
        print("  -> Restarting with the new images")
        if not self._steps.run(self._compose + [*up, *services], stack.folder):
            print(red(f"  x Restart failed. Check it with: {docker.engine()} compose logs"))
            return Result.FAILED

        if not self._dry_run:
            self._show_container_states(stack, services)
        print(green("  ok"))
        return Result.UPDATED

    @staticmethod
    def _show_container_states(stack, services):
        print("  -> Checking containers")
        time.sleep(2)   # give them a moment to start (or crash)
        containers, _ = docker.compose_containers(stack.folder, services, include_stopped=True)
        for container in containers:
            state = container.get("State", "?")
            if container.get("Health"):
                state += f" ({container['Health']})"
            color = green if container.get("State") == "running" else red
            print(f"      {container['Service']:<24} {color(state)}")


class StepRunner:
    """Runs one command at a time, echoing it and its (filtered) output."""

    def __init__(self, quit_key, dry_run=False):
        self._quit_key = quit_key
        self._dry_run = dry_run

    def run(self, cmd, folder, cancellable=False):
        """Run cmd in folder. Returns True if it succeeded.

        cancellable: stop the command immediately if q is pressed.
        """
        print(dim(f"    $ {' '.join(cmd)}"))
        if self._dry_run:
            return True

        process = subprocess.Popen(cmd, cwd=folder, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if cancellable:
            self._cancel_on_quit(process)
        for line in process.stdout:
            line = line.rstrip()
            if line and not NOISY_PULL_LINES.search(line):
                print(f"      {line}")
        return process.wait() == 0

    def _cancel_on_quit(self, process):
        def watch():
            while process.poll() is None:
                if self._quit_key.pressed:
                    process.terminate()
                    return
                time.sleep(0.2)
        threading.Thread(target=watch, daemon=True).start()


class QuitKey:
    """
    Watches the keyboard in the background while updates run.

    Use as a context manager: it switches the terminal to read single keys
    and puts it back afterwards. Check .pressed to see if q was hit.
    """

    def __init__(self):
        self._pressed = threading.Event()
        self._stop = threading.Event()
        self._fd = sys.stdin.fileno() if sys.stdin.isatty() else None
        self._saved_terminal = None

    @property
    def pressed(self):
        return self._pressed.is_set()

    def __enter__(self):
        if self._fd is not None:
            self._saved_terminal = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)   # keys arrive without waiting for Enter
            threading.Thread(target=self._watch, daemon=True).start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        if self._saved_terminal is not None:
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved_terminal)

    def _watch(self):
        while not self._stop.is_set():
            ready, _, _ = select.select([self._fd], [], [], 0.2)
            if ready and os.read(self._fd, 1) in (b"q", b"Q") and not self.pressed:
                print(yellow("\n  q pressed: stopping after the current step...\n"))
                self._pressed.set()
