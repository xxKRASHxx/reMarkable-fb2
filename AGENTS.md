# Working in this repository

- Start with `make help`. Identify where the change runs: on the host, in
  Docker, in a disposable guest or on a device. Extend the [existing entry
  point](scripts/README.md) before adding a script.
- Follow the nearest implementation and its tests. Run the smallest relevant
  check first. Report which checks passed or failed. List skipped and
  blocked checks separately.
- Change `pkgver` only on request. Use `make release-prep` for [derived
  files](docs/releasing.md). When a packaged file changes, review the source
  allowlist, recipe, [notice checks](docs/redistribution.md) and archive together.
- Keep simulator assets out of production. Use [disposable state](docs/simulator.md)
  for tests. Get explicit permission before modifying saved disks, touching
  hardware, changing signing material, tagging, publishing or submitting upstream.
- Keep commands in the [Makefile](Makefile) and explanations in [docs/](docs/).
