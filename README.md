# reMarkable-fb2

The goal is to send a plain `.fb2` file through the existing USB web
interface, convert it to EPUB on the tablet and let stock Xochitl import
the EPUB into the selected folder. This path would use no Librarian,
external service or cloud and would keep no permanent FB2 copy.

The earlier plan ruled out USB server changes. We now allow isolated
tests of a local QtWebApp adaptation. No server has been replaced.
Official cloud integration remains out of scope. A future contribution
to self-hosted rmfakecloud is a separate possibility, not a dependency
or a supported integration.

## Current status

**USB FB2 import is not available.** On simulated Paper Pro 3.27.1.0,
the stock page rejected FB2 and a direct `POST /upload` returned HTTP 400.
In a [separate control](docs/simulator.md#stock-upload-control-without-librarian),
we staged the FB2 over the guest console and converted it there. Xochitl
imported the resulting EPUB into a nested folder (HTTP 201).

In a [local Chrome test](docs/simulator.md#connected-chrome-and-arm64-fixture),
the adapted page sent FB2 files from the picker and a drop to the ARM64
converter. A recorder received the EPUBs. The folders were simulated
and Xochitl wasn't running. [USB integration remains blocked](docs/simulator.md#native-usb-integration-gate)
until we can verify library compatibility, safe activation and the
destination folder.

The [legacy simulator demo](docs/simulator.md#import-or-drop-an-fb2)
uses a host relay for FB2 uploads and Librarian for registration. The
current Vellum package still requires Librarian and omits the relay.

## Development

The [Vellum recipe](src/packages/remarkable-fb2/VELBUILD) targets only
Paper Pro firmware 3.27.1.0. Installation has been tested in the simulator
only, not on hardware.

Start with `make help` at the repository root. The [script index](scripts/README.md)
shows where each command runs. In VS Code, choose **Build:** for your model
to prepare the [simulator](docs/simulator.md), then **Debug:** to launch it.
**Integration test** runs `make package-test`, which checks
[installation, upgrades and removal](docs/vellum.md) in a disposable simulator.
It doesn't test interactive imports.

See the [release guide](docs/releasing.md) for pull requests and releases.

## License

The project code is available under the [MIT License](LICENSE). Keep the
license and both third-party notice files with the binaries. See the
[redistribution review](docs/redistribution.md) for package contents and
how to regenerate and test the notices.
