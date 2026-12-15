# Simulator

There is no official reMarkable simulator. The spike uses
[eink-emulator](https://github.com/katadelos/eink-emulator), a QEMU fork that boots
stock firmware, including xochitl. It runs on the host. The dev image and the
Makefile do not build or launch it.

The prepared instance is Paper Pro (`ferrari`), firmware 3.27.1.0. That is the
closest stock xochitl this emulator boots. Paper Pro Move (`chiappa`) is still
the product target in [design.md](design.md), and it does not boot here.

## Devices

| Device | Script id | Model id | Stock xochitl |
| --- | --- | --- | --- |
| reMarkable 1 | `rm1` | `remarkable-1` | Boots |
| reMarkable 2 | `rm2` | `remarkable-2` | Boots |
| Paper Pro (`ferrari`) | `ferrari` | `remarkable-paper-pro` | Boots. This is the default instance. |
| Paper Pro Move (`chiappa`) | `chiappa` | — | Does not boot |

`scripts/simulator.sh setup rm1` prepares that instance. `scripts/simulator.sh run rm2` opens reMarkable 2. With no id, both commands use Paper Pro. The editor has a build and a debug action for each of these four. Paper Pro Move exits with an error.

## Limits

Support is experimental. The instance has no Wi-Fi, USB networking, cloud
service, or firmware update path. The Paper Pro display is grayscale. The
serial console logs in as root.

S1, S2, S4, S7, and S8 can run on this instance. S4 still depends on the EPUB
reader and pen input behaving. S6 needs XOVI installed into the image; the
stock boot does not include it. S3 and S5 stay out of the spike, because cloud
sync and the USB web interface are absent. A pass or fail here is a Paper Pro
result. It still has to be checked on Paper Pro Move firmware.

## Setup

Host packages for macOS are in the [`Brewfile`](../Brewfile). The checkout,
QEMU build, firmware, and instance disk live under `/var/tmp/remarkable-fb2`,
beside the Cargo target directory. Firmware is the official Paper Pro update
`remarkable-production-image-3.27.1.0-ferrari-public.swu`. The eink-emulator
commit and the firmware checksum are pinned in
[`scripts/simulator.sh`](../scripts/simulator.sh).

```sh
brew bundle
scripts/simulator.sh
scripts/simulator.sh run
```

`scripts/simulator.sh` prepares the selected instance. `run` opens the window
and leaves the serial console on that terminal. The editor action `debug`
opens Paper Pro. `scripts/simulator.sh list` prints saved instances.

Click the display to tap. The pointer starts in pen mode. `T` selects finger
input and `P` returns to the pen. QEMU's Power key is the power button. Idle
autosuspend is on; the power key wakes the tablet.

On macOS the window can be resized. It keeps the tablet's aspect ratio. The
panel itself stays at its native resolution: 1620×2160 on Paper Pro, and
1404×1872 on reMarkable 1 and 2.

## Spike use

The library directory is `/home/root/.local/share/remarkable/xochitl/`.

`scripts/sim-install.sh` copies the static aarch64 `fb2d` binary onto the stopped Paper Pro disk at `/home/fb2d`. reMarkable 1 and 2 cannot run that binary.

### XOVI smoke (disposable instance)

Artifacts and builds live under `/var/tmp/remarkable-fb2/xovi-smoke` (not in Git). The disposable guest is `xovi-smoke`; scripts refuse to touch `paperpro`.

```sh
scripts/sim-xovi-smoke.sh create   # once, from local Paper Pro firmware
scripts/sim-xovi-smoke.sh stage    # xovi.so + fb2-xovi-smoke.so onto stopped disk
(cd /var/tmp/remarkable-fb2/eink-emulator && \
  ./eink run xovi-smoke --serial-socket --qmp-socket -- \
  -display cocoa,show-cursor=on,zoom-to-fit=on)
# wait until the serial log ends with root@remarkable-paper-pro:~#
scripts/sim-xovi-prove.sh
```

`sim-xovi-prove.sh` masks sleep targets at runtime, enables a temporary `/run` drop-in for `LD_PRELOAD`, checks the `FB2_XOVI_SMOKE` journal marker against `MainPID`, taps My files over QMP, polls for 60s, then removes the drop-in and returns to stock. Do not send serial traffic during U-Boot’s autoboot countdown.

Record the firmware version from the guest:

```sh
cat /etc/os-release
```

Restart xochitl and read its log from the serial console:

```sh
systemctl restart xochitl
journalctl -u xochitl
```

Back up the library before changing it. The archive stays on the instance disk:

```sh
tar -C /home/root/.local/share/remarkable -czf /tmp/xochitl-backup.tgz xochitl
```

Stop the guest with `poweroff` before copying `machines/paperpro/` out of the
checkout. The instance disk is a sparse file; its virtual size is the Paper
Pro eMMC, 64 GiB.
