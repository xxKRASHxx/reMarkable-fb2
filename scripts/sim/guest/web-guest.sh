#!/bin/bash
# Only staged by scripts.sim in the simulator's home partition.
set -eu
trap 'echo WEB_FAILED "$LINENO"' ERR
cd /home/root
test "$0" = /home/.sim-web.sh
[[ ${1:-} =~ ^(stock|native|koreader|control)$ ]]
if [[ $1 == control ]]; then
    test -f /home/root/control/.disposable
    test ! -e /home/root/native
fi
grep -qx 'IMG_VERSION="3.27.1.0"' /etc/os-release

# Autosuspend can start as soon as the initial Xochitl job finishes.
if test -w /sys/power/wake_lock; then
    echo web-demo > /sys/power/wake_lock
fi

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
    control) systemctl start xochitl ;;
    stock)
        if test -f /home/root/native/.fb2-enabled; then
            /home/root/native/native-guest.sh start
        else
            systemctl start xochitl
        fi
        ;;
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
if [[ $1 == control ]]; then
    # The control speaks to Xochitl inside the guest, never via the relay.
    exec bash /home/root/control/stock-upload.sh
fi
ip addr add 127.0.0.1/8 dev usb0

# The host owns the serial port. Only the private local console can request
# an interactive shell. HTTP payloads are always length-framed binary data.
trap 'echo RELAY_FAILED "$LINENO"' ERR
umask 077
mkdir /run/web-demo
cd /run/web-demo

fb2_root=/home/root/.local/share/remarkable-fb2
fb2_ready() {
    [[ -f /run/fb2-ready && ! -L /run/fb2-ready ]] || return 1
    local dir device
    for dir in "$fb2_root" "$fb2_root"/{staging,inbox,jobs,library}; do
        [[ -d $dir && ! -L $dir ]] || return 1
    done
    device=$(stat -c %d "$fb2_root/staging") || return 1
    [[ -n $device && $device == "$(stat -c %d "$fb2_root/inbox")" ]]
}

publish_fb2() {
    # The host frames one ASCII JSON line followed by the exact source bytes.
    # Only a kernel-generated UUID is ever used as a path component.
    local id=$1 stage=$fb2_root/staging/$1 target=$fb2_root/inbox/$1 metadata check
    [[ $id =~ ^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$ ]] || return 1
    [[ ! -e $target && ! -L $target ]] && mkdir "$stage" || return 1
    {
        IFS= read -r metadata && printf '%s\n' "$metadata" > "$stage/metadata.json" &&
            cat > "$stage/payload"
    } < request || return 1
    [[ -s $stage/payload ]] || return 1
    check=$(cat "$stage/metadata.json" "$stage/payload" | sha256sum) || return 1
    [[ ${check%% *} == "$digest" ]] || return 1
    hash=$(sha256sum "$stage/payload") || return 1
    hash=${hash%% *}
    sync && mv "$stage" "$target"
}

fb2_receipt() {
    # No match means "still waiting". A bad or non-unique record is uncertain.
    shopt -s nullglob
    local file files=("$fb2_root"/library/*.metadata)
    (( ${#files[@]} )) || return 0
    for file in "${files[@]}"; do
        [[ -f $file && -s $file && ! -L $file ]] || return 1
    done
    /home/root/native/jq -ner --arg hash "$hash" --argjson count "${#files[@]}" '
        def utc:
            sub("\\.[0-9]+(?=Z$)"; "") | . == (fromdateiso8601 | todateiso8601);
        def valid:
            keys == ["importedAt","originalFormat","originalName","sha256","source","targetFormat"]
            and .originalFormat == "fb2" and .targetFormat == "epub"
            and (.originalName == null or (.originalName | utf8bytelength <= 255 and
                test("^[^/\\\\[:cntrl:]]+\\.fb2$"; "i")))
            and (.source as $s | [null,"demo","local","web","usb-drive"] | index($s) != null)
            and (.importedAt == null or (.importedAt | utc));
        reduce inputs as $r ({};
            (input_filename | split("/")[-1] | rtrimstr(".metadata")) as $id |
            if has($id) or ($r.sha256 | test("^[a-f0-9]{64}$") | not) then error("bad receipt")
            else .[$id] = $r end
        ) | select(length == $count) | [to_entries[] | select(.value.sha256 == $hash)] |
        if length == 0 then ""
        elif length == 1 and (.[0].value | valid) then .[0].key
        else error("ambiguous or invalid receipt") end
    ' "${files[@]}" </dev/null
}

fb2_evidence() {
    # Verify the bytes, not just the receipt. Do not repair or follow a
    # replacement original, or trust a link to a different native document.
    local id=$1 library=${fb2_root%/*}/remarkable/xochitl file sum mime
    local archive=$fb2_root/library/$1 native=$library/$1
    [[ $id =~ ^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$ && -d $library && ! -L $library ]] || return 1
    for file in "$archive".{metadata,fb2} "$native".{metadata,content,epub}; do
        [[ -f $file && -s $file && ! -L $file && $(stat -c %h "$file") == 1 ]] || return 1
    done
    sum=$(sha256sum "$archive.fb2") || return 1
    [[ ${sum%% *} == "$hash" && -L $archive.epub && $archive.epub -ef $native.epub &&
        $(readlink "$archive.epub") == "../../remarkable/xochitl/$id.epub" ]] || return 1
    set -o pipefail
    mime=$(unzip -p "$native.epub" mimetype | dd bs=1 count=21) || return 1
    [[ $mime == application/epub+zip ]] || return 1
    for file in "$library"/*.epub; do
        [[ $file != "$native.epub" ]] || continue
        [[ -f $file && ! -L $file ]] || return 1
        if cmp -s "$native.epub" "$file"; then return 1; else [[ $? == 1 ]] || return 1; fi
    done

    # Resolve the current location, including renamed books and trashed
    # ancestors. Never use the upload destination to infer a duplicate's path.
    local files=("$library"/*.metadata)
    for file in "${files[@]}"; do
        [[ -f $file && ! -L $file ]] || return 1
    done
    /home/root/native/jq -ner --arg id "$id" --arg hash "$hash" --argjson count "${#files[@]}" \
        --slurpfile content "$native.content" '
        select(($content | length) == 1 and $content[0].fileType == "epub") |
        (reduce inputs as $doc ({};
            (input_filename | split("/")[-1] | rtrimstr(".metadata")) as $key |
            if has($key) then error("duplicate metadata") else .[$key] = $doc end
        )) as $index | select(($index | length) == $count) |
        def path_for($key; $kind; $seen):
            $index[$key] as $doc |
            select(($key | test("^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$"))
                   and ($seen | has($key) | not) and $doc.type == $kind
                   and ($doc.parent | type == "string")
                   and ($doc.deleted == null or ($doc.deleted | type == "boolean"))
                   and ($doc.visibleName | type == "string" and length > 0 and (test("[[:cntrl:]]") | not))) |
            (if $doc.deleted or $doc.parent == "trash" then "Trash"
             elif $doc.parent == "" then "My files"
             else path_for($doc.parent; "CollectionType"; $seen + {($key):true}) end)
            + "/" + $doc.visibleName;
        path_for($id; "DocumentType"; {}) as $location |
        (if $location | startswith("Trash/") then "409 Trash" else "201 Verified" end) as $status |
        "HTTP/1.0 \($status)\r\nX-FB2-UUID: \($id)\r\n\r\n" +
        ({sha256:$hash, originalFormat:"fb2", targetFormat:"epub", location:$location} | tojson)
    ' "${files[@]}" </dev/null
}

fb2_result() {
    # Bound the wait: a receipt can appear just before final job cleanup.
    local job=$fb2_root/jobs/$hash id i reply
    for ((i=0; i<6; i++)); do
        if (( i > 0 )); then sleep 1; fi
        if ! id=$(fb2_receipt 2>/dev/null); then
            printf 'HTTP/1.0 409 Uncertain\r\n\r\n'
            return
        fi
        if [[ -n $id && ! -e $job && ! -L $job ]]; then
            if reply=$(fb2_evidence "$id" 2>/dev/null); then
                printf '%s\n' "$reply"
            else
                printf 'HTTP/1.0 409 Uncertain\r\n\r\n'
            fi
            return
        fi
        [[ ! -f $job/error.txt ]] || break
    done
    if [[ -n $id || -f $job/registering ]]; then
        printf 'HTTP/1.0 409 Uncertain\r\n\r\n'
    elif [[ -f $job/error.txt ]]; then
        printf 'HTTP/1.0 422 Error\r\n\r\n'
    else
        printf 'HTTP/1.0 202 Queued\r\n\r\n'
    fi
}

# Charger ADC warnings otherwise get mixed into HTTP frames on ttymxc1.
# Keep kernel logs in the guest journal, off the serial transport.
echo 1 > /proc/sys/kernel/printk
stty raw -echo -ixon -ixoff
if fb2_ready; then echo "WEB_READY FB2"; else echo WEB_READY; fi
# Probe once, before accepting any frame. Paper Pro lacks head -c, but
# supports fullblock, which combines short tty reads without losing bytes.
if head -c 0 </dev/null 2>/dev/null; then
    receive_frame() { head -c "$1"; }
elif dd iflag=fullblock count=0 </dev/null 2>/dev/null; then
    receive_frame() { dd iflag=fullblock bs="$1" count=1 2>/dev/null; }
else
    # Older ARM32 BusyBox builds have neither option.
    receive_frame() { dd bs=1 count="$1" 2>/dev/null; }
fi
while read -r size digest tag; do
    if [[ $size = CONSOLE ]]; then
        stty sane
        (cd "$HOME" && exec bash -i) || true
        stty raw -echo -ixon -ixoff
        printf '\nWEB_RESUMED\n'
        continue
    fi
    [[ $size =~ ^[1-9][0-9]{0,7}$ && $digest =~ ^[0-9a-f]{64}$ && ( -z $tag || $tag = FB2 ) ]]
    (( size > 0 && size <= 16777216 ))
    printf 'SEND\n'
    receive_frame "$size" > request
    if (( $(wc -c < request) != size )) || [[ $(sha256sum request) != "$digest  request" ]]; then
        echo "Checksum mismatch: expected $size bytes, received $(wc -c < request)"
        exit 1
    fi
    if [[ $tag = FB2 ]]; then
        if fb2_ready && publish_fb2 "$(< /proc/sys/kernel/random/uuid)"; then
            sync
            fb2_result > response
        else
            printf 'HTTP/1.0 503 Unavailable\r\n\r\n' > response
        fi
    else
        exec 3<>/dev/tcp/10.11.99.1/80
        cat request >&3
        cat <&3 > response
        exec 3>&-
    fi
    printf 'HTTP %d %s\n' "$(wc -c <response)" "$(sha256sum response | cut -d' ' -f1)"
    cat response
    rm request response
done
