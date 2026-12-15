# Simulator

[eink-emulator](https://github.com/katadelos/eink-emulator) boots reMarkable
firmware in QEMU. The default instance is Paper Pro (`ferrari`) on 3.27.1.0.
The simulator has no Wi-Fi, USB networking, cloud sync, or firmware updates.

## Setup

On macOS, run `brew bundle` from the repository root, then:

```sh
scripts/simulator.sh run
```

The first run downloads firmware, builds QEMU and creates the instance.
Later runs reuse the disk under `/var/tmp/remarkable-fb2/eink-emulator/machines/`.
Use `scripts/simulator.sh list` to see saved instances. Pass `rm1` or `rm2`
after `run` to select another model. Paper Pro Move does not boot here.

## My files

`scripts/simulator.sh setup` and `scripts/simulator.sh run` automatically copy
folders and `.pdf`, `.epub`, and `.fb2` files from [device-files/](../device-files/)
into **My files** on reMarkable 1, reMarkable 2, and Paper Pro. This includes
the editor's simulator Build and Debug actions. `scripts/sim-install.sh` copies
the same files when installing `fb2d` on Paper Pro. Hidden entries and symlinks
are skipped.

Close the simulator before refreshing its saved disk. Unchanged books keep
their reading position and notes. Replaced or removed sample books go to
Trash. Books created on the tablet stay in place. The first update saves
the previous disk as `disk.before-device-files.qcow2` beside `disk.qcow2`.

For an isolated session, run `scripts/simulator.sh files` or select
**Debug: Paper Pro (temporary)**. This starts a separate Paper Pro with
only the host samples. Closing the window discards the session and its notes.

The samples share the text, illustrations, and links of *The Tide Post*.
The PDF has five pages; EPUB and FB2 reflow according to reader settings.
Stock firmware can list FB2 but has no FB2 reader. The launcher does not
convert it or substitute a PDF.

## Controls and console

Click to tap. Press `T` for touch input or `P` for pen input. Use QEMU’s
Power key to wake the tablet. The macOS window keeps the display aspect ratio.

The terminal stays connected to the guest’s root console. The library lives
at `/home/root/.local/share/remarkable/xochitl/`. Back it up before changing it:

```sh
tar -C /home/root/.local/share/remarkable -czf /tmp/xochitl-backup.tgz xochitl
```

That archive is temporary and stays inside the guest. For a persistent backup,
run `poweroff` in the guest before copying its machine directory on the host.
