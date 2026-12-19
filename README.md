# reMarkable-fb2

reMarkable tablets can't import FB2 books directly.
The aim of the project is to let you send plain `.fb2` files to your tablet
over USB. reMarkable-fb2 automatically converts each book to EPUB and saves
it in **My files** so you can read and annotate it in the built-in reader.

Support is planned for all reMarkable models: reMarkable 1, reMarkable 2,
Paper Pro, Paper Pro Move and Paper Pure.

## Import a book (planned)

reMarkable-fb2 isn't on the [public Vellum index](docs/vellum.md#submit-to-vellum)
yet. FB2 import through the USB web interface works only in the simulator.
The current package doesn't enable it on a tablet.

If you already have Vellum installed, follow these steps once USB import
is available for your model:

1. On your tablet, run `vellum add remarkable-fb2`, then reopen the reader.
2. Connect the tablet to your computer by USB. In the tablet's settings,
   turn on **USB web interface**.
3. Open <http://10.11.99.1> in your computer's browser.
4. Open the folder where you want the book. Select **Import** and choose
   your `.fb2` file, or drag it into the browser window.
5. On the tablet, open the book in **My files**.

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
