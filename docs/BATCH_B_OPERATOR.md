# Batch B operator acceptance

Canonical Docker acceptance is performed from a qualified clean Git checkout
or worktree of the scoped Batch-B commit.  The checkout must contain the
Dockerfile, compose file, lockfile, active-v5 package, scripts, tests, and
golden release committed at that checkpoint.

Before building, run `git status --short` and require no output.  Do not use a
copied directory, ad hoc staging context, host virtualenv, or ordinary source
bind mount as a substitute for the checkout.

From the checkout root, run:

```text
docker compose -f docker/docker-compose.benchmark.yml build benchmark
```

Canonical mode bakes `/workspace` into the image.  Only the explicit
read-only `/inputs` mount and isolated writable `/outputs` mount are supplied
by Compose; `/tmp` is an isolated writable tmpfs.
