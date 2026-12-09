"""What we know about an image: the copy we're running, and the registry's."""

from dataclasses import asdict, dataclass

# Version labels that don't say anything useful.
MEANINGLESS_VERSIONS = {"latest", "main", "master"}


class LookupProblem(Exception):
    """A registry lookup failed. The message is short enough for the menu."""


def version_from_labels(labels):
    """The image's version label, or "" if it doesn't have a useful one."""
    labels = labels or {}
    for key in ("org.opencontainers.image.version", "version"):
        value = labels.get(key, "").strip()
        if value and value not in MEANINGLESS_VERSIONS:
            return value
    return ""


@dataclass(frozen=True)
class LocalImage:
    """The image a running container was started from."""
    id: str
    digests: frozenset   # registry digests it was pulled as (empty if built here)
    version: str
    created: str         # ISO timestamp
    platform: str        # e.g. "linux/amd64"

    @property
    def built_locally(self):
        return not self.digests

    def matches(self, remote):
        return remote.digest in self.digests


@dataclass
class RemoteImage:
    """What a registry has under a tag right now."""
    digest: str
    version: str = ""
    created: str = ""
    detailed: bool = False   # False when we only asked for the digest

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(
            digest=data["digest"],
            version=data.get("version", ""),
            created=data.get("created", ""),
            detailed=data.get("detailed", "version" in data),
        )


def describe_change(local, remote):
    """A readable (old, new) pair for the menu, e.g. ("v3.31.0", "v3.32.0")."""
    if local.version and remote.version and local.version != remote.version:
        return local.version, remote.version

    # No version labels, or the same version rebuilt: compare build dates.
    old_date, new_date = local.created[:10], remote.created[:10]
    if old_date and new_date and old_date != new_date:
        if local.version and local.version == remote.version:
            return f"{local.version} built {old_date}", f"built {new_date}"
        return f"built {old_date}", f"built {new_date}"

    return "older build", "newer build"
