#!/bin/bash
# Only staged by device-files.py in the simulator's home partition.
set -eu
trap 'echo WEB_FAILED "$LINENO"' ERR
cd /home/root
test "$0" = /home/.sim-web.sh
[[ ${1:-} =~ ^(stock|native|koreader)$ ]]
grep -qx 'IMG_VERSION="3.27.1.0"' /etc/os-release

# The emulated gadget's carrier state varies by board. Give Xochitl an isolated, up
# interface with the stock name and the USB address as its first IPv4.
systemctl stop xochitl
if systemctl is-active --quiet systemd-networkd; then
    systemctl stop systemd-networkd.socket systemd-networkd.service
fi
if test -e /sys/class/net/usb0; then
    ip link set usb0 down
    ip addr flush dev usb0
    ip link set usb0 name unplugged0
fi
ip link set lo down
ip link set lo name usb0
ip link set usb0 up
ip addr del 127.0.0.1/8 dev usb0
ip addr add 10.11.99.1/27 dev usb0
if test -w /sys/power/wake_lock; then
    echo web-demo > /sys/power/wake_lock
fi

# Keep the existing settings and library on saved guests. Only change the
# stock web preference, while Xochitl is stopped so it can't race the edit.
conf=$HOME/.config/remarkable/xochitl.conf
mkdir -p "${conf%/*}"
if ! test -f "$conf"; then
    printf '[General]\nWebInterfaceEnabled=true\n' > "$conf"
else
    awk '
        /^\[/ { general = $0 == "[General]" }
        general && /^WebInterfaceEnabled=/ { next }
        { print }
        /^\[General\]$/ { print "WebInterfaceEnabled=true"; found=1 }
        END { if (!found) print "\n[General]\nWebInterfaceEnabled=true" }
    ' "$conf" > "$conf.web"
    chmod 600 "$conf.web"
    mv "$conf.web" "$conf"
fi

echo "Starting Xochitl with isolated USB address"
case "$1" in
    stock) systemctl start xochitl ;;
    native) /home/root/native/native-guest.sh start ;;
    koreader)
        echo "Preparing KOReader and Qt resources"
        bash /home/root/fb2-guest.sh start > /run/koreader-start.log 2>&1 || {
            cat /run/koreader-start.log
            echo WEB_FAILED
            exit 1
        }
        ;;
    *) exit 2 ;;
esac
# Xochitl can answer HTTP 200 with [] while it is still indexing. Give a
# populated library a chance to appear, but allow an empty root or just Trash.
empty=0
for ((i=0; i<60; i++)); do
    if listing=$(wget -T 2 -qO - http://10.11.99.1/documents/ 2>/dev/null); then
        if [[ $listing == *'"ID"'* ]] || (( empty >= 15 )) ||
            ! compgen -G "$HOME/.local/share/remarkable/xochitl/*.metadata" >/dev/null; then
            break
        fi
        ((++empty))
    fi
    sleep 1
done
if (( i == 60 )); then
    journalctl -b -u xochitl --no-pager | grep -i httplistener
fi
test "$i" -lt 60
unset listing
ip addr add 127.0.0.1/8 dev usb0

# The host owns the serial port. Only the private local console can request
# an interactive shell. HTTP payloads are always length-framed binary data.
trap 'echo RELAY_FAILED "$LINENO"' ERR
umask 077
mkdir /run/web-demo
cd /run/web-demo
# Charger ADC warnings otherwise get mixed into HTTP frames on ttymxc1.
# Keep kernel logs in the guest journal, off the serial transport.
echo 1 > /proc/sys/kernel/printk
stty raw -echo -ixon -ixoff
echo WEB_READY
while read -r size digest; do
    if [[ $size = CONSOLE ]]; then
        stty sane
        (cd "$HOME" && exec bash -i) || true
        stty raw -echo -ixon -ixoff
        printf '\nWEB_RESUMED\n'
        continue
    fi
    [[ $size =~ ^[0-9]{1,8}$ && $digest =~ ^[0-9a-f]{64}$ ]]
    (( size > 0 && size <= 16777216 ))
    printf 'SEND\n'
    # A tty can return short reads. ARM32 BusyBox lacks dd's iflag=fullblock.
    # The sender waits for the response before transmitting the next header.
    if head -c 0 </dev/null 2>/dev/null; then
        head -c "$size" > request
    else
        dd bs=1 count="$size" of=request 2>/dev/null
    fi
    if [[ $(sha256sum request) != "$digest  request" ]]; then
        echo "Checksum mismatch: expected $size bytes, received $(wc -c < request)"
        exit 1
    fi
    exec 3<>/dev/tcp/10.11.99.1/80
    cat request >&3
    cat <&3 > response
    exec 3>&-
    printf 'HTTP %s %s\n' "$(wc -c <response)" "$(sha256sum response | cut -d' ' -f1)"
    cat response
    rm request response
done
