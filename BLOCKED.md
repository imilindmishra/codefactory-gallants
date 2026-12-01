# BLOCKED

Items that failed three attempts, with what was tried and what is needed. A missing model API key is not a blocker; those items are marked `needs-key` in `IMPLEMENTATION_PLAN.md`.

## 0.4 Harbor no-network run on this host (not a missing API key)
- What fails: any `harbor run` on a task with `[environment] network_mode = "no-network"` raises
  `RuntimeError: Failed to build Docker image harbor-prebuilt:harbor-docker-egress-control-sidecar...
  unknown flag: --file`. Harbor calls `docker buildx build`; `docker buildx version` fails here.
- Tried: the same task with `network_mode = "public"` runs fine (nop 0.0, oracle 1.0).
- Not tried, on purpose: installing the plugin. It is a system change outside this repository
  (hard rule 8).
- Needed from a human: `sudo apt install docker-buildx` (candidate 0.30.1 is available), then
  re-run `docker buildx version`. After that, untick-and-retry 0.4.
