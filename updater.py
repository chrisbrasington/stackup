#!/usr/bin/env python3
"""
Check compose stacks for newer images, pick which ones to update from a
menu, then pull and restart them one at a time.

    ./updater.py            check, choose, update
    ./updater.py --dry-run  same menu, but only print what it would run
    ./updater.py --fresh    ignore today's saved check and ask the registries again

Only running containers are updated. Stopped ones are listed and left alone.
Registry results are saved in .cache/ and reused for the rest of the day.
Extra stack folders and per-stack service lists go in .env (see .env.example).
Needs only Python 3.10+ and podman or docker (with the compose plugin).
"""

import argparse

from stack_updater import docker
from stack_updater.cache import RegistryCache
from stack_updater.checker import UpdateChecker
from stack_updater.config import EXTRA_STACK_DIRS, STACKS_ROOT
from stack_updater.discovery import find_stacks
from stack_updater.menu import StackMenu
from stack_updater.models import Status
from stack_updater.registry import DockerLogins, RegistryClient
from stack_updater.runner import update_stacks
from stack_updater.terminal import bold, dim, green, red, show_progress


def main():
    args = parse_args()

    try:
        engine = docker.engine()
    except docker.NoContainerEngine as error:
        print(red(f"error: {error}"))
        return

    print(bold("Finding stacks...") + dim(f"  (using {engine})"))
    stacks = find_stacks()
    extra = f" (+{len(EXTRA_STACK_DIRS)} from .env)" if EXTRA_STACK_DIRS else ""
    print(f"  {len(stacks)} stacks in {STACKS_ROOT}{extra}")

    cache = RegistryCache(fresh=args.fresh)
    if cache.from_earlier_run:
        print(f"  using today's check from {cache.checked_at:%H:%M} "
              + dim("(--fresh or delete .cache/ to check again)"))
    checker = UpdateChecker(RegistryClient(DockerLogins()), cache)
    checker.check_all(stacks, on_progress=show_progress)
    cache.save()

    outdated = [stack for stack in stacks if stack.outdated]
    if not outdated:
        print(green("\nEverything is up to date."))
        for line in skipped_notes(stacks):
            print(dim(line))
        return

    footnotes = up_to_date_note(stacks) + skipped_notes(stacks)
    if not StackMenu(outdated, footnotes, cache.checked_at).run():
        print("Quit. Nothing changed.")
        return

    update_stacks(outdated, dry_run=args.dry_run)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Update running compose stacks from a menu.")
    parser.add_argument("--dry-run", action="store_true",
                        help="show the menu, but only print the commands")
    parser.add_argument("--fresh", action="store_true",
                        help="ignore today's saved check and ask the registries again")
    return parser.parse_args()


# -- the dim notes under the menu ----------------------------------------------

def up_to_date_note(stacks):
    names = [stack.name for stack in stacks if stack.is_up_to_date]
    return ["Up to date: " + ", ".join(names)] if names else []


def skipped_notes(stacks):
    """Everything that wasn't checked, grouped by why."""
    return (
        _note("Not running (skipped, won't be started):", _stopped_names(stacks))
        + _note("Built here, so you manage these (never pulled):",
                _service_names(stacks, Status.LOCAL))
        + _note("Left out by ONLY_SERVICES in .env:",
                _service_names(stacks, Status.EXCLUDED))
        + _note("Couldn't check:", [
            f"{stack.name}/{service.name}: {service.note}"
            for stack in stacks for service in stack.with_status(Status.ERROR)])
    )


def _stopped_names(stacks):
    """Whole stacks by name when everything is stopped, otherwise stack/service."""
    names = []
    for stack in stacks:
        if stack.is_stopped:
            names.append(f"{stack.name} (whole stack)")
        else:
            names += [f"{stack.name}/{s.name}" for s in stack.with_status(Status.STOPPED)]
    return names


def _service_names(stacks, status):
    return [f"{stack.name}/{service.name}"
            for stack in stacks for service in stack.with_status(status)]


def _note(title, items):
    return [title, *(f"  {item}" for item in items)] if items else []


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.")
