# remarkable-fb2

Native FB2 support for reMarkable tablets: drop FB2 files through native channels and see them side by side on the home screen.

They belong in the native library beside EPUB and PDF, opened by the built-in reader. The first device is the Paper Pro Move.

Status: draft. The programs build and run. They do not convert or register books yet.

## Quick start

Development uses virtualisation. Install the runtime for your OS, then build. Rust stays in that environment. You do not install it on your machine.

| OS | Runtime | What you install |
| --- | --- | --- |
| macOS | Apple [`container`](https://github.com/apple/container) machine | [`Brewfile`](Brewfile) is macOS only. `brew bundle`, then `container system kernel set --recommended`. |
| Linux | Docker Compose ([`compose.yaml`](compose.yaml)) | Docker |
| Windows | Same as Linux, inside WSL | Docker Desktop. The scripts do not run in native Windows. |

On macOS the checkout must live under your home directory. Apple container only shares that directory into the machine.

macOS:

```sh
brew bundle
container system kernel set --recommended
make build
```

Linux, and Windows from WSL:

```sh
make build
```

The editor uses the same build.

## Commands

[`Makefile`](Makefile) is the command interface. A terminal and the editor run the same targets.

| `make` | VS Code / Cursor task | What it does |
| --- | --- | --- |
| `make build` | `build` | Debug build of both binaries. Default build task. |
| `make test` | `test` | `cargo test --workspace` |
| `make run PKG=fb2d` | `run` | Run one binary. The task asks for the binary and an optional `.fb2` path. |
| `make debug PKG=fb2d` | `debug` | `rust-lldb` on that binary, inside the image. |
| `make device` | `device` | Static release binaries for the tablet. |
| `make package` | `package` | `make device`, then `vbuild`. |
| `make env` | `env` | Rebuild the image and recreate the machine or container. |

`make package` runs [`vbuild`](https://github.com/Eeems/vbuild) on your machine. `vbuild` calls Docker or Podman for its Alpine build, including on macOS.

The Run menu and **Tasks: Run Task** use these targets. See [`.vscode/launch.json`](.vscode/launch.json) and [`.vscode/tasks.json`](.vscode/tasks.json).

Hooks run on the tablet, loaded into xochitl by the package. There is no host command for them.

## Simulator

There is no official reMarkable simulator. The spike uses [eink-emulator](https://github.com/katadelos/eink-emulator) on the host, outside the development virtualisation. It boots stock xochitl for reMarkable 1, reMarkable 2, and Paper Pro (`ferrari`). Paper Pro Move (`chiappa`) does not boot. The emulator has no Wi-Fi, USB networking, cloud, or firmware updates. [`scripts/simulator.sh`](scripts/simulator.sh) prepares the Paper Pro instance under `/var/tmp/remarkable-fb2`. Details are in [docs/simulator.md](docs/simulator.md).

```sh
brew bundle
scripts/simulator.sh
scripts/simulator.sh run
```

## Structure

| Path | Role |
| --- | --- |
| [`src/fb2d/`](src/fb2d) | Cargo package. Background service. |
| [`src/converter/`](src/converter) | Cargo package. FB2 → EPUB binary. Size budget is still open. |
| [`src/ipc/`](src/ipc) | Messages between `fb2d` and the hooks. Transport is still open. |
| [`src/hooks/rmppm/`](src/hooks/rmppm) | Paper Pro Move hooks inside xochitl. Firmware-specific code stays here. |
| [`src/packages/remarkable-fb2/`](src/packages/remarkable-fb2) | Vellum recipe: `VELBUILD`, systemd unit, `postosupgrade`. |
| [`scripts/`](scripts) | Environment runner, package script, and the host-side simulator. |
| [`dist/`](dist) | Staged Vellum package and apk. Created by `make package`. |
| [`docs/`](docs) | Design, decisions, spike plan. |

`fb2d` and `converter` stay device-neutral. Device-specific hooks live beside `hooks/rmppm/`.

## Documentation

| Document | Purpose |
| --- | --- |
| [design.md](docs/design.md) | High-level system design |
| [decisions.md](docs/decisions.md) | Decision log (what was decided and why) |
| [spike-plan.md](docs/spike-plan.md) | Feasibility experiments that unblock open decisions |
| [simulator.md](docs/simulator.md) | Host-side Paper Pro simulator for the spike |

Statements about xochitl internals are based on community reverse-engineering and must be verified on the target firmware. Sync behaviour (S3) and the USB rejection point (S5) are out of the current spike.
