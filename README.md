# remarkable-fb2

Native FB2 support for reMarkable tablets: drop FB2, EPUB and PDF files through native
channels and see them side by side on the home screen.

Status: **draft**. Module boundaries are in place. `fb2d` and `converter` build and run
inside the dev image. They do not convert or register books yet.

| Path | Role |
| --- | --- |
| [`src/fb2d/`](src/fb2d) | Cargo package. Background service. |
| [`src/converter/`](src/converter) | Cargo package. FB2 → EPUB binary. Size budget is still open. |
| [`src/ipc/`](src/ipc) | Messages between `fb2d` and the hooks. Transport is still open. |
| [`src/hooks/rmppm/`](src/hooks/rmppm) | Paper Pro Move hooks inside xochitl. Firmware-specific code stays here. |
| [`src/packages/remarkable-fb2/`](src/packages/remarkable-fb2) | Vellum recipe: `VELBUILD`, systemd unit, `postosupgrade`. |
| [`scripts/`](scripts) | Environment runner and package script. |
| [`dist/`](dist) | Staged Vellum package and apk. Created by `make package`. |
| [`docs/`](docs) | Design, decisions, spike plan. |

```
src/
  fb2d/                      cargo package; main.rs sits next to Cargo.toml
    adapters/
      usb/                   files forwarded by the upload hook
      rmfakecloud/
    registrar/
      plain-epub/            strategy A — the library entry is the converted EPUB
      fb2-entry/             strategy B — a .fb2 entry that opens the EPUB
    store/
    backup/
    guard/
  converter/                 cargo package; main.rs sits next to Cargo.toml
  ipc/
  hooks/rmppm/
    upload/
    notice/
    context-menu/            QML patch
  packages/remarkable-fb2/   Vellum packages/<name> recipe
scripts/
dist/                        make package output
```

`Cargo.toml` at the repository root is the workspace. `Dockerfile` and `compose.yaml`
stay at the root because that directory is the Docker and Apple container build context.

`fb2d` and `converter` stay device-neutral. Paper Pro hooks, when that device is in scope,
land beside `hooks/rmppm/`.

## Bootstrap

The dev environment is the image in [`Dockerfile`](Dockerfile). It contains Cargo, the
musl target, and `cargo-zigbuild`. Crates come from crates.io through `Cargo.lock`.
Nothing from that toolchain is installed on the developer machine.

[`scripts/dev.sh`](scripts/dev.sh) selects the runtime from the OS:

| OS | Runtime | What you install |
| --- | --- | --- |
| macOS | Apple [`container`](https://github.com/apple/container) machine | [`Brewfile`](Brewfile), via `brew bundle`. Then `container system kernel set --recommended`. The script runs `container system start`. |
| anything else | Docker Compose ([`compose.yaml`](compose.yaml)) | Docker |

On macOS the checkout must live under the home directory because Apple container only shares that directory into the machine, at the same path. The guest workdir is that checkout path. Docker Compose mounts the repository at `/workspace` and sets the workdir there.

```sh
brew bundle
container system kernel set --recommended
make build
```

`make` is the interface. The targets call [`scripts/dev.sh`](scripts/dev.sh), which selects
Apple container or Docker. VS Code and Cursor tasks call the same targets.

`rust-toolchain.toml` applies when Cargo runs inside the image. The integrated terminal
and rust-analyzer call [`scripts/bin/cargo`](scripts/bin/cargo), which uses the same script.

Packaging the apk still runs [`vbuild`](https://github.com/Eeems/vbuild) on the machine
where you invoke it. `vbuild` calls Docker or Podman for its Alpine build, including on macOS.

## Commands

The command interface is the [`Makefile`](Makefile). A terminal and the editor run the same targets.

| `make` | VS Code / Cursor task | What it does |
| --- | --- | --- |
| `make build` | `build` | Debug build of both binaries. Default build task. |
| `make test` | `test` | `cargo test --workspace` |
| `make run PKG=fb2d` | `run` | Run one binary. The task asks for the binary and an optional `.fb2` path. |
| `make debug PKG=fb2d` | `debug` | `rust-lldb` on that binary, inside the image. |
| `make device` | `device` | Static release binaries for the tablet. |
| `make package` | `package` | `make device`, then `vbuild`. |
| `make env` | `env` | Rebuild the image and recreate the machine or container. |

The Run menu reads [`.vscode/launch.json`](.vscode/launch.json). Each entry runs the `make` target with the same name. **Tasks: Run Task** uses [`.vscode/tasks.json`](.vscode/tasks.json) for the same targets. `debug` starts `rust-lldb` inside the Linux image.

XOVI hooks are not a host action. They are shared objects loaded into xochitl, and the
package installs them once the sources exist.

| Document | Purpose |
| --- | --- |
| [design.md](docs/design.md) | High-level system design |
| [decisions.md](docs/decisions.md) | Decision log (what was decided and why) |
| [spike-plan.md](docs/spike-plan.md) | Feasibility experiments that unblock open decisions |

Statements about xochitl internals are based on community reverse-engineering and must
be verified on the target firmware. Sync behaviour (S3) and the USB rejection point (S5)
are out of the current spike.
