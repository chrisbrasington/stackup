"""Thin wrappers around the podman/docker CLI. Everything that shells out lives here."""

import functools
import json
import shutil
import subprocess

from .config import APP_FOLDER
from .images import LocalImage, version_from_labels
from .terminal import bold

# Which engine to use when both are installed. Gitignored: per-machine, like .env.
ENGINE_PREFERENCE_FILE = APP_FOLDER / ".engine"


class NoContainerEngine(Exception):
    """Neither podman nor docker is on PATH."""


@functools.lru_cache(maxsize=1)
def engine():
    """Which CLI to use.

    If only one of podman/docker is installed, that's it. If both are, ask
    once which to use and remember the answer in ENGINE_PREFERENCE_FILE so
    later runs don't ask again.
    """
    available = [name for name in ("podman", "docker") if shutil.which(name)]
    if not available:
        raise NoContainerEngine("no container engine found on PATH (looked for podman, then docker)")
    if len(available) == 1:
        return available[0]

    saved = _read_preference()
    return saved if saved in available else _ask_preference(available)


def _read_preference():
    try:
        return ENGINE_PREFERENCE_FILE.read_text().strip()
    except OSError:
        return None


def _ask_preference(available):
    print(bold("Both podman and docker are installed."))
    while True:
        choice = input(f"Which should stackup use? [{'/'.join(available)}] ").strip().lower()
        choice = choice or available[0]
        if choice in available:
            ENGINE_PREFERENCE_FILE.write_text(choice + "\n")
            return choice
        print(f"Please type one of: {', '.join(available)}")


def compose_cmd():
    """The engine's compose command, as a list to extend with subcommand and args."""
    cmd = [engine(), "compose"]
    if engine() == "docker":
        cmd += ["--progress", "plain"]   # podman-compose has no --progress flag
    return cmd


def run_quietly(cmd, cwd=None, timeout=20):
    """Run a command and return its output, or None if it failed."""
    result = _run(cmd, cwd, timeout)
    return result.stdout if result and result.returncode == 0 else None


def _run(cmd, cwd=None, timeout=20):
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return None


def parse_json_list(text):
    """docker/podman print either a JSON array or one JSON object per line."""
    text = (text or "").strip()
    if not text:
        return []
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def compose_containers(folder, services=(), include_stopped=False):
    """Containers in a compose stack, as dicts from `<engine> compose ps`.

    Returns (containers, error): error is None on success, otherwise the
    reason the engine couldn't answer — so callers can tell "no containers"
    apart from "couldn't ask" instead of treating both the same.
    """
    cmd = compose_cmd() + ["ps", "--format", "json"]
    if include_stopped and engine() == "docker":
        cmd.append("--all")   # podman-compose has no --all; it always includes stopped containers
    result = _run([*cmd, *services], cwd=folder)
    if result is None:
        return [], f"couldn't run {engine()}"
    if result.returncode != 0:
        return [], (result.stderr or result.stdout).strip() or f"`{' '.join(cmd)}` failed"
    containers = parse_json_list(result.stdout)
    if engine() == "podman":
        containers = [_from_podman_ps(c) for c in containers]
    return containers, None


def _from_podman_ps(container):
    """`podman compose ps` prints raw `podman ps` output, not docker compose's shape."""
    labels = container.get("Labels") or {}
    return {
        "ID": container.get("Id", ""),
        "Service": labels.get("com.docker.compose.service", ""),
        "Image": container.get("Image", ""),
        "State": container.get("State", ""),
    }


def configured_image(container_id):
    """The image name a container was created from, e.g. "postgres:17".

    `compose ps` shows a bare image ID instead when a newer image has
    already been pulled under the same tag, so ask the container itself.
    """
    output = run_quietly([engine(), "inspect", "--format", "{{.Config.Image}}",
                          container_id])
    return output.strip() if output else None


def image_id(reference):
    """The local image ID a tag points to now, or None if there's no such image."""
    output = run_quietly([engine(), "image", "inspect", "--format", "{{.Id}}", reference])
    return output.strip() if output else None


def inspect_running_image(container_id):
    """The image a container is actually running, or None if the engine can't say."""
    image_id = run_quietly([engine(), "inspect", "--format", "{{.Image}}", container_id])
    if not image_id:
        return None
    output = run_quietly([engine(), "image", "inspect", "--format", "{{json .}}",
                          image_id.strip()])
    if not output:
        return None

    image = json.loads(output)
    return LocalImage(
        id=image.get("Id", image_id.strip()),
        digests=frozenset(d.split("@", 1)[1] for d in image.get("RepoDigests") or []),
        version=version_from_labels((image.get("Config") or {}).get("Labels")),
        created=image.get("Created", ""),
        platform=f"{image.get('Os', 'linux')}/{image.get('Architecture', 'amd64')}",
    )
