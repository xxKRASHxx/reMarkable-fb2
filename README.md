# remarkable-fb2

The next experiment is to open books as EPUBs in reMarkable’s built-in reader.
The Rust workspace contains two stubs, `converter` and `fb2d`. Neither converts
books or changes the tablet library yet.

## Development

Rust runs inside the [development image](Dockerfile). On Linux or Windows
under WSL, install Docker with Compose. On macOS, keep the checkout under
your home directory and set up Apple `container` once:

```sh
brew bundle
container system kernel set --recommended
```

From the repository root on either runtime:

```sh
make build
make test
make run PKG=converter
```

`make device` cross-compiles both binaries for ARM64 Linux. `make package`
also requires [vbuild](https://github.com/Eeems/vbuild) on the host.

## Simulator

Run `scripts/simulator.sh run` to open the [Paper Pro simulator](docs/simulator.md).
All supported simulator builds and launches copy [device-files/](device-files/)
into **My files** automatically. The three books contain the same illustrated
story in PDF, EPUB and FB2. Use `scripts/simulator.sh files` for a disposable session.
