"""Finds compose stacks and their containers, and marks which ones to skip."""

import sys
from concurrent.futures import ThreadPoolExecutor

from . import docker
from .config import (CHECK_WORKERS, COMPOSE_FILE_NAMES, EXTRA_STACK_DIRS,
                     ONLY_SERVICES, STACKS_ROOT, UNTICKED_BY_DEFAULT)
from .models import Service, Stack, Status


def find_stacks(root=STACKS_ROOT, extra_dirs=EXTRA_STACK_DIRS):
    """Every stack folder with at least one container (running or not).

    Stopped containers and services left out by ONLY_SERVICES come back
    already marked, so the checker skips them and nothing pulls or starts them.
    """
    folders = [f for f in sorted(root.iterdir()) if has_compose_file(f)]
    for folder in extra_dirs:
        if has_compose_file(folder):
            folders.append(folder)
        else:
            print(f"  warning: no compose file in {folder} (from .env)", file=sys.stderr)

    with ThreadPoolExecutor(CHECK_WORKERS) as pool:
        stacks = pool.map(_load_stack, folders)
    return [stack for stack in stacks if stack.services]


def has_compose_file(folder):
    return folder.is_dir() and any((folder / name).exists() for name in COMPOSE_FILE_NAMES)


def _load_stack(folder):
    stack = Stack(
        name=folder.name,
        folder=folder,
        selected=folder.name not in UNTICKED_BY_DEFAULT,
    )
    only = ONLY_SERVICES.get(stack.name)   # None means "all services"
    seen = set()

    containers, error = docker.compose_containers(folder, include_stopped=True)
    if error:
        stack.services.append(Service(name="*", image="", container_id="", status=Status.ERROR,
                                      note=error))
        return stack

    for container in containers:
        if container["Service"] in seen:   # extra replicas of the same service
            continue
        seen.add(container["Service"])

        service = Service(
            name=container["Service"],
            image=docker.configured_image(container["ID"]) or container["Image"],
            container_id=container["ID"],
        )
        if only is not None and service.name not in only:
            service.mark(Status.EXCLUDED)
        elif container.get("State") != "running":
            service.mark(Status.STOPPED)
        stack.services.append(service)

    return stack
