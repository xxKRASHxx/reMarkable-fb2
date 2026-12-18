#!/bin/bash
# Staged only on a throwaway simulator disk by scripts.sim koreader.
set -eu
cd /home/root/xovi
test -f .fb2-simulator
grep -qx 'IMG_VERSION="3.27.1.0"' /etc/os-release
dir=/run/systemd/system/xochitl.service.d
config=$dir/fb2-test.conf
case "${1:-}" in
    start)
        if [ ! -s exthome/qt-resource-rebuilder/hashtab ]; then
            echo | ./rebuild_hashtable
            test -s exthome/qt-resource-rebuilder/hashtab
        fi
        mkdir -p "$dir"
        cat > "$config" <<'EOF'
[Service]
Environment=LD_PRELOAD=/home/root/xovi/xovi.so
Environment=XOVI_ROOT=/home/root/xovi/services/xochitl.service/
Environment=QML_DISABLE_DISK_CACHE=1
Environment=QML_XHR_ALLOW_FILE_READ=1
Restart=no
EOF
        ;;
    stock) rm -f "$config" ;;
    *) echo 'Usage: bash /home/root/fb2-guest.sh start|stock' >&2; exit 2 ;;
esac
systemctl daemon-reload
systemctl restart xochitl
