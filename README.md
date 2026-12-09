# stackup

A basic helper for my self-hosting setup. Nothing fancy: I used to go into each
folder and run `docker compose pull` and `docker compose up -d` by hand. This does
that in bulk, with a menu so I can see what changed and pick what to update.
Afterwards it prunes the old images the updates replaced, so they don't pile up
and eat disk space.

In more detail, it checks the compose stacks under `STACKS_ROOT` (default `~/containers`, plus any extra folders you list)
for newer images, shows a menu of the ones with updates, then pulls and restarts
the stacks you pick.

## Use

```
./updater.py            # check, choose, update
./updater.py --dry-run  # same menu, only prints the commands
./updater.py --fresh    # ignore today's saved check
```

Menu keys: arrows or `j`/`k` to move, space or enter to toggle, `a` for all or none,
`r` to run, `q` to quit. While updating, press `q` to stop after the current step.

## Settings (.env)

Copy `.env.example` to `.env`. All settings are optional.

```
# Folder with one sub-folder per stack (default ~/containers)
STACKS_ROOT=~/containers

# Stack folders outside STACKS_ROOT (space-separated)
EXTRA_STACK_DIRS=/home/chris/site/chrisandcodie

# Only check these services in a stack (stack = folder name)
ONLY_SERVICES=chrisandcodie:cloudflared
```

Stacks that start unticked are set in `stack_updater/config.py`.

## Good to know

- Only running containers are updated. Stopped containers and stopped stacks
  are listed as skipped, and are never pulled or started.
- Only the services with updates are pulled and restarted (`--no-deps`), so
  nothing else in the stack is touched.
- Images built on this machine are listed as yours to manage and are never pulled.
- Registry results are saved in `.cache/` and reused for the rest of the day,
  which keeps you under Docker Hub's rate limit. Delete `.cache/` or use `--fresh`
  to check again.
- Registries on the host machine may be plain HTTP. All
  others must be HTTPS.
- If neither podman nor docker is on PATH, or a stack's containers can't be
  listed (permissions, a broken compose file), that's reported up front
  instead of the stack just quietly not showing up.

Needs Python 3.10+ and podman or docker (with the `compose` plugin). If both
are installed, it asks once which to use and remembers the answer in
`.engine`. No pip installs.
