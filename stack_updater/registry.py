"""
Talks to image registries directly over their HTTP API (no docker needed).

Two questions get asked:

  digest()   "What digest does this tag point to right now?"
             One HEAD request. Docker Hub doesn't count these against its
             rate limit, so this is used for every image.

  details()  "What version and build date is that?"
             A few GET requests (manifest, then the image config). Docker Hub
             does count the manifest request, so this is only used when the
             digest shows the image actually changed.

Registries on this machine (valhalla:5000, localhost:5000) may be plain HTTP.
For those, HTTPS is tried first and HTTP second. Everywhere else is HTTPS only.
"""

import hashlib
import json
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .config import DOCKER_CONFIG_FILE, REGISTRY_TIMEOUT
from .images import LookupProblem, RemoteImage, version_from_labels

# Ask for any manifest type, so multi-arch images return their index digest
# (the same digest docker records when it pulls).
MANIFEST_TYPES = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
])

DOCKER_HUB = "registry-1.docker.io"


def _this_machines_names():
    names = {"localhost", "127.0.0.1", socket.gethostname(), socket.getfqdn()}
    return {name.lower() for name in names}


THIS_MACHINE = _this_machines_names()


# ------------------------------------------------------------ image names --

@dataclass(frozen=True)
class ImageReference:
    """An image name split into the parts a registry API needs."""
    registry: str     # host[:port]
    repository: str
    tag: str

    @classmethod
    def parse(cls, image):
        """'postgres:17' -> registry-1.docker.io, library/postgres, 17.

        Returns None for images pinned to a digest (nothing to look up).
        """
        if "@" in image:
            return None

        first, _, rest = image.partition("/")
        looks_like_host = "." in first or ":" in first or first == "localhost"
        registry, path = (first, rest) if rest and looks_like_host else ("docker.io", image)

        repository, tag = path, "latest"
        if ":" in path.rsplit("/", 1)[-1]:
            repository, tag = path.rsplit(":", 1)

        if registry == "docker.io":
            registry = DOCKER_HUB
            if "/" not in repository:
                repository = f"library/{repository}"   # official images
        return cls(registry, repository, tag)

    @property
    def is_on_this_machine(self):
        host = self.registry.rsplit(":", 1)[0].lower()
        return host in THIS_MACHINE


# ------------------------------------------------------------ credentials --

class DockerLogins:
    """Credentials saved by `docker login`, read once from ~/.docker/config.json."""

    def __init__(self, config_file=DOCKER_CONFIG_FILE):
        try:
            self._saved = json.loads(config_file.read_text()).get("auths", {})
        except (OSError, ValueError):
            self._saved = {}

    def for_registry(self, registry):
        """The base64 'user:password' for a registry, or None if not logged in.

        Logins held by a credential helper aren't visible here; those
        registries are tried anonymously.
        """
        names = [registry, f"https://{registry}", f"http://{registry}"]
        if registry == DOCKER_HUB:
            names.insert(0, "https://index.docker.io/v1/")
        for name in names:
            login = (self._saved.get(name) or {}).get("auth")
            if login:
                return login
        return None


# ----------------------------------------------------------------- client --

class RegistryClient:
    """Asks registries about image tags. Safe to share between threads."""

    def __init__(self, logins):
        self._logins = logins
        self._lock = threading.Lock()
        self._schemes = {}          # registry -> "https" or "http", once known
        self._authorizations = {}   # (registry, repository) -> header value

    def digest(self, image):
        """The tag's current digest, or None if the registry won't say via HEAD."""
        reference = ImageReference.parse(image)
        if reference is None:
            return None
        reply = self._request(reference, f"manifests/{reference.tag}",
                              MANIFEST_TYPES, method="HEAD")
        if reply.status != 200:
            return None   # some registries don't support HEAD; details() will do
        return reply.headers.get("Docker-Content-Digest")

    def details(self, image, platform):
        """Digest, version label and build date of a tag, for our platform."""
        reference = ImageReference.parse(image)
        if reference is None:
            raise LookupProblem("pinned to a digest")

        reply = self._get(reference, f"manifests/{reference.tag}", MANIFEST_TYPES)
        digest = reply.headers.get("Docker-Content-Digest") or _sha256(reply.body)
        manifest = json.loads(reply.body)

        if "manifests" in manifest:   # multi-arch index: follow it to our platform
            entry = _entry_for_platform(manifest["manifests"], platform)
            if entry is None:
                raise LookupProblem(f"no {platform} image in registry")
            manifest = json.loads(
                self._get(reference, f"manifests/{entry['digest']}", MANIFEST_TYPES).body)

        config = {}
        config_digest = (manifest.get("config") or {}).get("digest")
        if config_digest:
            config = json.loads(self._get(reference, f"blobs/{config_digest}", "*/*").body)

        return RemoteImage(
            digest=digest,
            version=version_from_labels((config.get("config") or {}).get("Labels")),
            created=config.get("created", ""),
            detailed=True,
        )

    # -- requests ------------------------------------------------------------

    def _get(self, reference, path, accept):
        reply = self._request(reference, path, accept)
        if reply.status != 200:
            raise LookupProblem(f"registry answered HTTP {reply.status}")
        return reply

    def _request(self, reference, path, accept, method="GET"):
        """One API request, logging in first if the registry asks us to.

        Raises LookupProblem for answers that mean "stop trying" (login
        refused, tag missing, rate limited, unreachable).
        """
        key = (reference.registry, reference.repository)
        headers = {"Accept": accept}
        if key in self._authorizations:
            headers["Authorization"] = self._authorizations[key]

        reply = self._send(reference, path, headers, method)
        if reply.status == 401:
            authorization = self._authorization(
                reply.headers.get("WWW-Authenticate", ""), reference)
            if authorization:
                with self._lock:
                    self._authorizations[key] = authorization
                headers["Authorization"] = authorization
                reply = self._send(reference, path, headers, method)

        if reply.status in (401, 403):
            raise LookupProblem(f"registry login needed (docker login {reference.registry})")
        if reply.status == 404:
            raise LookupProblem("tag not found in registry")
        if reply.status == 429:
            raise LookupProblem("rate limited by registry, try again later")
        return reply

    def _send(self, reference, path, headers, method):
        """Send to the registry over whichever scheme works for it."""
        url_path = f"/v2/{reference.repository}/{path}"
        for scheme in self._schemes_to_try(reference):
            reply = _http(f"{scheme}://{reference.registry}{url_path}", headers, method)
            if reply.status is not None:
                with self._lock:
                    self._schemes[reference.registry] = scheme
                return reply
        raise LookupProblem("couldn't reach registry")

    def _schemes_to_try(self, reference):
        known = self._schemes.get(reference.registry)
        if known:
            return [known]
        return ["https", "http"] if reference.is_on_this_machine else ["https"]

    # -- logging in ----------------------------------------------------------

    def _authorization(self, challenge, reference):
        """Answer a registry's 401 challenge with an Authorization header value."""
        login = self._logins.for_registry(reference.registry)
        scheme = challenge.split(" ", 1)[0].lower()
        if scheme == "basic":
            return f"Basic {login}" if login else None
        if scheme == "bearer":
            token = _bearer_token(challenge, reference, login)
            return f"Bearer {token}" if token else None
        return None


# ---------------------------------------------------------------- helpers --

@dataclass
class _Reply:
    status: int = None    # None means the registry couldn't be reached
    headers: dict = field(default_factory=dict)
    body: bytes = b""


class _DropLoginOnRedirect(urllib.request.HTTPRedirectHandler):
    """Registries often redirect blob downloads to a storage service, which
    rejects requests that still carry the registry's login. Drop it when a
    redirect leaves the original host."""

    def redirect_request(self, request, fp, code, msg, headers, new_url):
        new_request = super().redirect_request(request, fp, code, msg, headers, new_url)
        same_host = (urllib.parse.urlsplit(new_url).netloc
                     == urllib.parse.urlsplit(request.full_url).netloc)
        if new_request is not None and not same_host:
            new_request.remove_header("Authorization")
        return new_request


_opener = urllib.request.build_opener(_DropLoginOnRedirect)


def _http(url, headers, method="GET"):
    request = urllib.request.Request(url, headers=headers, method=method)
    try:
        with _opener.open(request, timeout=REGISTRY_TIMEOUT) as response:
            body = response.read() if method != "HEAD" else b""
            return _Reply(response.status, response.headers, body)
    except urllib.error.HTTPError as error:
        return _Reply(error.code, error.headers)
    except (urllib.error.URLError, OSError):
        return _Reply()


def _bearer_token(challenge, reference, login):
    """Swap a saved login (or nothing, for public images) for a pull token.

    The challenge looks like:
        Bearer realm="https://auth.docker.io/token",service="registry.docker.io"
    """
    params = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
    realm = params.pop("realm", None)
    if not realm:
        return None
    params.setdefault("scope", f"repository:{reference.repository}:pull")
    token_url = f"{realm}?{urllib.parse.urlencode(params)}"

    # Try the saved login first; if there isn't one, or it's rejected, go anonymous.
    token = _fetch_token(token_url, login) if login else None
    return token or _fetch_token(token_url, None)


def _fetch_token(token_url, credentials):
    headers = {"Authorization": f"Basic {credentials}"} if credentials else {}
    reply = _http(token_url, headers)
    if reply.status != 200:
        return None
    try:
        answer = json.loads(reply.body)
    except ValueError:
        return None
    return answer.get("token") or answer.get("access_token")


def _entry_for_platform(entries, platform):
    """Pick our platform (e.g. "linux/amd64") from a multi-arch index."""
    wanted_os, _, wanted_arch = platform.partition("/")
    for entry in entries:
        p = entry.get("platform") or {}
        if p.get("os") == wanted_os and p.get("architecture") == wanted_arch:
            return entry
    return None


def _sha256(body):
    return "sha256:" + hashlib.sha256(body).hexdigest()
