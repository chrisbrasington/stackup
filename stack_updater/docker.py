"""Thin wrappers around the docker CLI. Everything that shells out lives here."""

import json
import subprocess

from .images import LocalImage, version_from_labels


def run_quietly(cmd, cwd=None, timeout=20):
    """Run a command and return its output, or None if it failed."""
    try:
        result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                                timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return None
    return result.stdout if result.returncode == 0 else None


def parse_json_list(text):
    """docker prints either a JSON array or one JSON object per line."""
    text = (text or "").strip()
    if not text:
        return []
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def compose_containers(folder, services=(), include_stopped=False):
    """Containers in a compose stack, as dicts from `docker compose ps`."""
    cmd = ["docker", "compose", "ps", "--format", "json"]
    if include_stopped:
        cmd.append("--all")
    output = run_quietly([*cmd, *services], cwd=folder)
    return parse_json_list(output)


def configured_image(container_id):
    """The image name a container was created from, e.g. "postgres:17".

    `docker compose ps` shows a bare image ID instead when a newer image has
    already been pulled under the same tag, so ask the container itself.
    """
    output = run_quietly(["docker", "inspect", "--format", "{{.Config.Image}}",
                          container_id])
    return output.strip() if output else None


def inspect_running_image(container_id):
    """The image a container is actually running, or None if docker can't say."""
    image_id = run_quietly(["docker", "inspect", "--format", "{{.Image}}", container_id])
    if not image_id:
        return None
    output = run_quietly(["docker", "image", "inspect", "--format", "{{json .}}",
                          image_id.strip()])
    if not output:
        return None

    image = json.loads(output)
    return LocalImage(
        digests=frozenset(d.split("@", 1)[1] for d in image.get("RepoDigests") or []),
        version=version_from_labels((image.get("Config") or {}).get("Labels")),
        created=image.get("Created", ""),
        platform=f"{image.get('Os', 'linux')}/{image.get('Architecture', 'amd64')}",
    )
