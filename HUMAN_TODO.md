# HUMAN_TODO

Things only a human can do or confirm.

- [x] (done 2026-12-02, buildx 0.30.1) Install the Docker buildx plugin on the build host (`sudo apt install docker-buildx`, or Docker's
  `docker-buildx-plugin`). Harbor 0.25.0 needs it to run any task with `network_mode = "no-network"`.
- [ ] Confirm with the organisers that `base_commit` under `[metadata]` in `task.toml` is acceptable.
  Harbor 0.25.0 lint rejects it as a top-level key (`unknown-config-field`), and `specs/` has no
  guide template.
- [ ] Confirm whether a shared-mode verifier is acceptable. Harbor's default lint rule
  `shared-verifier` flags it; the alternative is a separate verifier container fed by artifacts.
- [ ] Confirm with the organisers that adding Debian `less` to the task image is acceptable. click's
  repo does not declare it, but 24 of its pager tests need it and click's CI runners ship it.
