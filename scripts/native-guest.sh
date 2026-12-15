#!/bin/bash
# Staged by sim-native.py on a fresh Paper Pro home partition only.
set -eu
cd /home/root/native
test -f .disposable
grep -qx 'IMG_VERSION="3.27.1.0"' /etc/os-release
root=/home/root/.local/share/remarkable-fb2
override=/run/systemd/system/xochitl.service.d/native.conf

case "${1:-}" in
    start)
        trap 'echo NATIVE_FAILED' ERR
        test ! -e /run/native-import
        mkdir -p "${override%/*}"
        cat > "$override" <<'EOF'
[Service]
Environment=LD_PRELOAD=/home/root/xovi/xovi.so
Environment=XOVI_ROOT=/home/root/xovi/services/xochitl.service/
Restart=no
EOF
        systemctl daemon-reload
        systemctl restart xochitl
        # The pipes can exist before Librarian has resolved the library.
        for ((i=0; i<60; i++)); do
            if journalctl -b -u xochitl --no-pager | grep -Fq '[librarian]: Library resolved'; then
                break
            fi
            sleep 1
        done
        test "$i" -lt 60
        umask 077
        touch /run/native-import
        hash=$(sha256sum SampleEPUB.epub)
        uuid=$(./native-register.sh "$PWD/SampleEPUB.epub" "${hash%% *}")
        echo "Reference: $uuid"
        again=$(./native-register.sh "$PWD/SampleEPUB.epub" "${hash%% *}")
        test "$again" = "$uuid"
        if test -x fb2d; then
            ./fb2d --help | grep -q -- '--registrar'
            # mke2fs -d preserves the host uid. This tree belongs to fb2d only.
            chown -R root:root "$root"
            chmod 600 "$root/inbox/.sample.part"
            hash=$(sha256sum "$root/inbox/.sample.part")
            echo "${hash%% *}" > /run/native-import
            job=$root/jobs/${hash%% *}
            cat > /run/systemd/system/native-fb2d.service <<EOF
[Service]
ExecStart=$PWD/fb2d --root $root --converter $PWD/fb2-converter --registrar $PWD/native-register.sh
EOF
            systemctl daemon-reload
            systemctl start native-fb2d
            mv "$root/inbox/.sample.part" "$root/inbox/SampleFB2.fb2"
            for ((i=0; i<90; i++)); do
                if test -s "$job/imported.uuid" || test -s "$job/error.txt"; then break; fi
                systemctl is-active --quiet native-fb2d
                sleep 1
            done
            test -s "$job/imported.uuid"
            converted=$(cat "$job/imported.uuid")
            test "$converted" != "$uuid"
            test "$(sha256sum "$job/original.fb2" | cut -d' ' -f1)" = "${hash%% *}"
            echo "Converted: $converted"
            sha256sum "$job/original.fb2" "$job/book.epub"
        fi
        echo NATIVE_READY
        ;;
    stock)
        if test -f /run/systemd/system/native-fb2d.service; then
            systemctl stop native-fb2d
            rm /run/systemd/system/native-fb2d.service
        fi
        rm -f "$override" /run/native-import
        systemctl daemon-reload
        systemctl restart xochitl
        ;;
    *) echo 'Usage: native-guest.sh start|stock' >&2; exit 2 ;;
esac
