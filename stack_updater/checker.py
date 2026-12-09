"""Decides, for each running service, whether its registry has a newer image."""

from concurrent.futures import ThreadPoolExecutor

from . import docker
from .config import CHECK_WORKERS
from .images import LookupProblem, RemoteImage, describe_change
from .models import Status


class UpdateChecker:
    """
    Compares each running container's image with its registry.

    The order of lookups keeps registry traffic low:
      1. today's cache, if it already knows the tag
      2. a cheap digest-only request (free on Docker Hub)
      3. full details (version, build date), only if the image actually changed
    """

    def __init__(self, registry, cache):
        self._registry = registry
        self._cache = cache

    def check_all(self, stacks, on_progress=None):
        """Check every service that isn't already marked (stopped, excluded).

        Runs in parallel. on_progress(done, total) is optional.
        """
        services = [service for stack in stacks for service in stack.services
                    if service.status == Status.UNKNOWN]
        with ThreadPoolExecutor(CHECK_WORKERS) as pool:
            for done, _ in enumerate(pool.map(self.check, services), 1):
                if on_progress:
                    on_progress(done, len(services))

    def check(self, service):
        """Set service.status (and versions or a note) from the comparison."""
        local = docker.inspect_running_image(service.container_id)
        if local is None:
            service.mark(Status.ERROR, "couldn't inspect container")
            return
        if self._pulled_but_not_restarted(service, local):
            service.mark_update(*self._restart_pending(service, local))
            return
        if local.built_locally:
            service.mark(Status.LOCAL, "built locally")
            return

        try:
            remote = self._latest_in_registry(service.image, local)
        except LookupProblem as problem:
            service.mark(Status.ERROR, str(problem))
            return

        if local.matches(remote):
            service.mark(Status.CURRENT)
        else:
            service.mark_update(*describe_change(local, remote))

    @staticmethod
    def _pulled_but_not_restarted(service, local):
        """A newer image is already pulled under this tag, but the container
        still runs the old one. (Podman also drops the old image's registry
        digests when its tag moves, so it would otherwise look built here.)"""
        tagged = docker.image_id(service.image)
        return bool(tagged) and tagged != local.id

    @staticmethod
    def _restart_pending(service, local):
        old = local.version or (f"built {local.created[:10]}" if local.created else "older build")
        return old, "pulled, needs restart"

    def _latest_in_registry(self, image, local):
        cached = self._cache.get(image)
        if cached and (local.matches(cached) or cached.detailed):
            return cached

        if cached is None:
            digest = self._registry.digest(image)
            if digest and digest in local.digests:
                return self._remember(image, RemoteImage(digest=digest))

        # Changed (or the cheap lookup didn't work): get versions and dates.
        return self._remember(image, self._registry.details(image, local.platform))

    def _remember(self, image, remote):
        self._cache.put(image, remote)
        return remote
