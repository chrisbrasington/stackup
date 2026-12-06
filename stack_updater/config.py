"""
Settings. The fixed ones are below; the per-machine ones come from the .env
file next to updater.py (see .env.example).
"""

from pathlib import Path

APP_FOLDER = Path(__file__).resolve().parent.parent

# Stacks that appear in the menu but start unticked. Use this for apps whose
# updates sometimes need manual steps (database migrations, breaking changes).
UNTICKED_BY_DEFAULT = {"immich", "wow"}

# A folder counts as a stack if it has one of these.
COMPOSE_FILE_NAMES = (
    "compose.yaml",
    "compose.yml",
    "docker-compose.yaml",
    "docker-compose.yml",
)

# Today's registry results are saved here (see cache.py).
CACHE_FILE = APP_FOLDER / ".cache" / "registry.json"

# Where `docker login` keeps saved credentials.
DOCKER_CONFIG_FILE = Path.home() / ".docker" / "config.json"

CHECK_WORKERS = 8      # how many lookups run at once
REGISTRY_TIMEOUT = 30  # seconds to wait for one registry lookup


# --------------------------------------------------------------- from .env --

def read_env_file(path):
    """KEY=value lines into a dict. Blank lines and # comments are ignored."""
    values = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def parse_extra_stack_dirs(value):
    """'~/site/a /srv/b' -> [Path, Path]. Space-separated folder paths."""
    return [Path(part).expanduser() for part in value.split()]


def parse_only_services(value):
    """'site:cloudflared other:a,b' -> {"site": {"cloudflared"}, "other": {"a", "b"}}."""
    only = {}
    for entry in value.split():
        stack, _, services = entry.partition(":")
        only[stack] = {s for s in services.split(",") if s}
    return only


_env = read_env_file(APP_FOLDER / ".env")

# Folder that holds one sub-folder per compose stack.
STACKS_ROOT = Path(_env.get("STACKS_ROOT", "~/containers")).expanduser()

# Stack folders outside STACKS_ROOT to check as well.
EXTRA_STACK_DIRS = parse_extra_stack_dirs(_env.get("EXTRA_STACK_DIRS", ""))

# For these stacks (by folder name), check only the listed services.
# The rest are left alone and listed as skipped.
ONLY_SERVICES = parse_only_services(_env.get("ONLY_SERVICES", ""))
