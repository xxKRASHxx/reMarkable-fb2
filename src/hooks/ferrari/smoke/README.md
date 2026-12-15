# ferrari XOVI smoke extension

Minimal Paper Pro extension. `_xovi_construct` writes `FB2_XOVI_SMOKE pid=…` to
stderr (and `/tmp/fb2-xovi-smoke.marker`). No function overrides. Built against
XOVI v0.3.3.

Do not use `printf` to stdout here: on 3.27.1.0 that aborted xochitl with
`terminate called without an active exception`.

Generated and compiled artifacts stay under `/var/tmp/remarkable-fb2/xovi-smoke`.
