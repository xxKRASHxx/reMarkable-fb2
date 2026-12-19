#!/bin/bash
# Read-only check after the disposable control's stock /documents/ response.
set -euo pipefail
trap 'echo WEB_FAILED "$LINENO"' ERR
test -f /home/root/control/.disposable
pid=$(pidof xochitl)
test "$(readlink "/proc/$pid/exe")" = /usr/bin/xochitl
lib=/usr/lib/libQtWebAppHttpServer.so.1.8.3
awk -v lib="$lib" '
    /xovi|librarian/ { exit 1 }
    $2 ~ /x/ && $6 == lib && NF == 6 { found = 1 }
    END { if (!found) exit 1 }
' "/proc/$pid/maps"
sha256sum /usr/bin/xochitl "$lib"
test "$(pidof xochitl)" = "$pid"
stty raw -echo
printf 'WEB_READY\n'
read -r _
