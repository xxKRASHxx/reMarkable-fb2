#!/bin/bash
# One disposable Paper Pro. Only the fixture and test results cross the console.
set -Eeuo pipefail
trap 'echo WEB_FAILED "$LINENO" "$BASH_COMMAND"' ERR
umask 077
bin=/home/root/control
lib=/home/root/.local/share/remarkable/xochitl
url=http://10.11.99.1
test "$0" = "$bin/stock-upload.sh"
test -f "$bin/.disposable"
grep -q ' /run tmpfs ' /proc/mounts
work=$(mktemp -d /run/stock-upload.XXXXXX)
trap 'rm -rf "$work"' EXIT
cd "$work"

listeners() {
    awk '$4=="0A" {print $2}' /proc/net/tcp /proc/net/tcp6 | sort
}

stock() {
    test "$(pidof xochitl)" = "$pid"
    test "$(readlink "/proc/$pid/exe")" = /usr/bin/xochitl
    test "$(listeners)" = "$initial"
    test ! -e /run/xovi-mb
    test ! -e /home/root/.local/share/remarkable-fb2
    awk '
        /xovi|librarian/ { exit 1 }
        $2 ~ /x/ && $6 == "/usr/lib/libQtWebAppHttpServer.so.1.8.3" && NF == 6 { found = 1 }
        END { if (!found) exit 1 }
    ' "/proc/$pid/maps"
    wget -T 5 -qO index.js "$url/assets/index.js"
    test "$(sha256sum index.js)" = "$js  index.js"
}

finish_control() {
    stock
    cd /
    rm -rf "$work"
    trap - EXIT
    printf '%s\n' "$1"
}

# Each record is one line. The host checks the JSON and digest evidence in order.
record() {
    printf '%s ' "$1"
    tr -d '\r\n' < "$2"
    printf '\n'
}

listing() {
    wget -T 5 -qO listing "$url/documents/$2"
    record "$1" listing
}

library() {
    # Include entries outside the selected folder, e.g. an accidental root import.
    local metadata=("$lib"/*.metadata) content=("$lib"/*.content)
    local originals=("$lib"/*.[fF][bB]2) books=("$lib"/*.epub)
    test -f "$lib/$outer.metadata"
    test -f "$lib/$inner.metadata"
    (( ${#metadata[@]} == 2 + $1 && ${#content[@]} == 2 + $1 ))
    (( ${#originals[@]} == 0 && ${#books[@]} == $1 ))
}

boundary=StockUploadControl
multipart() {
    local name=$1 mime=$2
    {
        printf -- '--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n' "$boundary" "$name"
        printf 'Content-Type: %s\r\n\r\n' "$mime"
        cat "$name"
        printf '\r\n--%s--\r\n' "$boundary"
    } > "$name.body"
}

post_headers() {
    printf 'POST /upload HTTP/1.1\r\nHost: 10.11.99.1\r\nOrigin: %s\r\nConnection: close\r\n' "$url"
    if [[ $2 != - ]]; then printf 'X-FB2-Destination: %s\r\n' "$2"; fi
    printf 'Content-Type: multipart/form-data; boundary=%s\r\n' "$boundary"
    printf 'Content-Length: %s\r\n\r\n' "$(wc -c < "$1.body")"
}

response() {
    cat > reply
    local version code rest
    read -r version code rest < reply
    echo "$1 $code"
    [[ $version == HTTP/1.1 && $code == "$2" ]]
}

upload() {
    multipart "$1" "$2"
    exec 3<>/dev/tcp/10.11.99.1/80
    post_headers "$1" - >&3
    cat "$1.body" >&3
    response "$1" "$3" <&3
    exec 3>&-
    rm "$1.body"
}

# Read one stock listing, leaving this exact socket open for its POST.
select_folder() {
    local fd=$1 parent=$2 header length= chunked=0 chunk
    case $fd in
        3) exec 3<>/dev/tcp/10.11.99.1/80 ;;
        4) exec 4<>/dev/tcp/10.11.99.1/80 ;;
    esac
    printf 'GET /documents/%s HTTP/1.1\r\nHost: 10.11.99.1\r\nConnection: keep-alive\r\n\r\n' "$parent" >&"$fd"
    IFS= read -r -t 5 -u "$fd" header
    [[ $header == "HTTP/1.1 200 "* ]]
    while IFS= read -r -t 5 -u "$fd" header; do
        [[ $header != $'\r' ]] || break
        case ${header,,} in
            content-length:*) length=${header#*:}; length=${length//[[:space:]]/} ;;
            transfer-encoding:*chunked*) chunked=1 ;;
            connection:*close*) echo "Stock listing closed connection"; exit 1 ;;
        esac
    done
    [[ $header == $'\r' ]]
    if (( chunked )); then
        test -z "$length"
        length=0
        : > listing
        while :; do
            IFS= read -r -t 5 -u "$fd" chunk
            chunk=${chunk%$'\r'}
            [[ $chunk =~ ^[0-9a-fA-F]{1,4}$ ]]
            chunk=$((16#$chunk))
            if (( chunk )); then
                (( (length += chunk) < 65536 ))
                dd iflag=fullblock bs="$chunk" count=1 <&"$fd" >> listing 2>/dev/null
            fi
            IFS= read -r -t 5 -u "$fd" header
            [[ $header == $'\r' ]]
            (( chunk )) || break
        done
    else
        [[ $length =~ ^[1-9][0-9]{0,4}$ ]]
        dd iflag=fullblock bs="$length" count=1 <&"$fd" > listing 2>/dev/null
    fi
    (( $(wc -c < listing) == length ))
    record "select:$fd:${parent:-root}" listing
}

# Normal Content-Length request split inside the EPUB. Only finish_post can
# send its remaining bytes, so no timing or scheduler assumptions are needed.
begin_post() {
    local fd=$1 name=$2 dest=$3
    post_headers "$name" "$dest" >&"$fd"
    cat "$name.first" >&"$fd"
    printf 'begin:%s:%s ' "$fd" "$dest"
    sha256sum "$name"
}

finish_post() {
    local fd=$1 name=$2
    cat "$name.last" >&"$fd"
    response "finish:$fd:$name" 201 <&"$fd"
    case $fd in
        3) exec 3>&- ;;
        4) exec 4>&- ;;
    esac
    ((++total))
    library "$total"
}

prepare_book() {
    local name=$1.epub half
    sed "s/The Tide Post/$1/g" SampleFB2.fb2 > "$1.fb2"
    "$bin/fb2-convert" "$1.fb2" "$name"
    rm "$1.fb2"
    test "$(unzip -p "$name" mimetype)" = application/epub+zip
    multipart "$name" application/epub+zip
    half=$(( $(wc -c < "$name.body") / 2 ))
    (( half > 512 && half < 524288 ))
    dd bs="$half" count=1 < "$name.body" > "$name.first" 2>/dev/null
    dd bs="$half" skip=1 < "$name.body" > "$name.last" 2>/dev/null
    cat "$name.first" "$name.last" | cmp - "$name.body"
}

destinations() {
    local name total=0
    for name in Nested Root NestedThenRoot RootThenNested StockA StockB TaggedA NativeB; do
        prepare_book "$name"
    done
    rm SampleFB2.fb2

    select_folder 3 "$inner"
    begin_post 3 Nested.epub -
    finish_post 3 Nested.epub
    select_folder 3 ""
    begin_post 3 Root.epub root
    finish_post 3 Root.epub

    # A second connection finishes navigating before the first starts POST.
    select_folder 3 "$inner"
    listing other:root ""
    begin_post 3 NestedThenRoot.epub "$inner"
    finish_post 3 NestedThenRoot.epub
    select_folder 3 ""
    listing "other:$inner" "$inner"
    begin_post 3 RootThenNested.epub root
    finish_post 3 RootThenNested.epub

    # B selects and uploads while A's body is incomplete. Finish B before A.
    select_folder 3 "$inner"
    begin_post 3 StockA.epub -
    select_folder 4 ""
    begin_post 4 StockB.epub -
    finish_post 4 StockB.epub
    finish_post 3 StockA.epub
    select_folder 3 ""
    begin_post 3 TaggedA.epub root
    select_folder 4 "$inner"
    begin_post 4 NativeB.epub -
    finish_post 4 NativeB.epub
    finish_post 3 TaggedA.epub
}

# This mutex exists only in the disposable test directory. Contention is
# established by a failed atomic mkdir, not inferred from a delay.
wait_for() {
    local deadline=$((SECONDS + 15))
    until test -f "$1"; do
        (( SECONDS < deadline ))
        sleep 0.05
    done
}

expect_busy() {
    if mkdir selection.lock 2>/dev/null; then
        echo "Unexpected lock acquisition: $1"
        exit 1
    fi
    test -d selection.lock
    : > "$1"
}

acquire() {
    local deadline=$((SECONDS + 15))
    until mkdir selection.lock 2>/dev/null; do
        (( SECONDS < deadline ))
        sleep 0.05
    done
}

serialized_upload() {
    local name=$1 parent=$2 count=$3 role=$4
    acquire
    if test -e uncertain; then
        echo "refuse:$name uncertain"
        rmdir selection.lock
        return
    fi
    select_folder 3 "$parent"
    # Local loss injection only: drain a normal stock reply, then withhold
    # it from the client. No partial requests or changes to Xochitl.
    if [[ $role == lose-selection ]]; then rm listing; fi
    if ! test -s listing; then
        exec 3>&-
        echo "refuse:$name selection"
        rmdir selection.lock
        return
    fi
    begin_post 3 "$name.epub" -
    if [[ $role == first || $role == second ]]; then
        : > "$name.half"
        if [[ $role == first ]]; then
            wait_for "$name.competing"
            echo "blocked:$name producer"
        fi
        wait_for "$name.prefetch"
        echo "blocked:$name prefetch"
    fi
    cat "$name.epub.last" >&3
    if [[ $role == lose-response ]]; then
        cat <&3 >/dev/null
        : > reply
    else
        cat <&3 > reply
    fi
    exec 3>&-
    if grep -q '^HTTP/1\.1 201 ' reply && grep -q '"Upload successful"' reply; then
        echo "finish:3:$name.epub 201"
        library "$count"
    else
        : > uncertain
        echo "finish:3:$name.epub unknown"
    fi
    rmdir selection.lock
}

producer() {
    local -r title=$1 destination=$2
    local first=$3 role=$4 count=$5
    echo "capture:$title ${destination:-root}" > "$title.intent"
    : > "$title.ready"
    wait_for "$first.start"
    prepare_book "$title"
    if [[ $role == first ]]; then
        wait_for "$first.stale"
    else
        wait_for "$first.half"
        expect_busy "$first.competing"
    fi
    serialized_upload "$title" "$destination" "$count" "$role"
}

serialized_pair() {
    local first=$1 second=$2 a b
    producer "$first" "$3" "$first" first "$5" &
    a=$!
    producer "$second" "$4" "$first" second "$(($5 + 1))" &
    b=$!
    wait_for "$first.ready"
    wait_for "$second.ready"
    cat "$first.intent" "$second.intent"
    : > "$first.start"

    # This third actor changes the selection before A can upload, then
    # queues a prefetch. Give B priority and prove both writers exclude it.
    acquire
    listing "stale:${4:-root}" "$4"
    rmdir selection.lock
    : > "$first.stale"
    wait_for "$first.half"
    expect_busy "$first.prefetch"
    wait_for "$second.half"
    expect_busy "$second.prefetch"
    acquire
    test ! -e uncertain
    listing "prefetch:${3:-root}" "$3"
    rmdir selection.lock
    wait "$a"
    wait "$b"
}

serialized() {
    serialized_pair FirstNested NextRoot "$inner" "" 1
    serialized_pair FirstRoot NextNested "" "$inner" 3
    prepare_book NoSelection
    serialized_upload NoSelection "$inner" 4 lose-selection
    library 4
    prepare_book Lost
    serialized_upload Lost "" 5 lose-response
    test -f uncertain
    prepare_book Queued
    serialized_upload Queued "$inner" 6 normal
    library 5
    rm SampleFB2.fb2
}

inventory() {
    local book
    listing final:root ""
    listing final:Books "$outer"
    listing final:Fiction "$inner"
    for book in "$lib"/*.epub; do
        test -f "$book"
        test ! -L "$book"
        sha256sum "$book"
        record metadata "${book%.epub}.metadata"
        record content "${book%.epub}.content"
    done
}

shopt -s nullglob
pid=$(pidof xochitl)
initial=$(listeners)
echo 1 > /proc/sys/kernel/printk
stty raw -echo -ixon -ixoff
printf 'WEB_READY\n'
read -r size digest js outer inner mode
[[ $size =~ ^[1-9][0-9]{0,5}$ && $digest =~ ^[a-f0-9]{64}$ ]]
printf 'SEND\n'
dd iflag=fullblock bs="$size" count=1 2>/dev/null > SampleFB2.fb2
test "$(sha256sum SampleFB2.fb2)" = "$digest  SampleFB2.fb2"
stock
library 0
listing root ""
listing Books "$outer"
listing before "$inner"
if [[ $mode == destinations ]]; then
    destinations
    inventory
    finish_control DESTINATIONS_DONE
    exit 0
fi
if [[ $mode == serialized ]]; then
    serialized
    inventory
    finish_control SERIALIZED_DONE
    exit 0
fi
test -z "$mode"
upload SampleFB2.fb2 application/x-fictionbook+xml 400
grep -q '"Unsupported file type: fb2"' reply
listing rejected "$inner"
library 0

"$bin/fb2-convert" SampleFB2.fb2 Converted.epub
rm SampleFB2.fb2
test "$(unzip -p Converted.epub mimetype)" = application/epub+zip
sha256sum Converted.epub
# As in the stock page, select the destination immediately before the POST.
listing destination "$inner"
upload Converted.epub application/epub+zip 201
listing imported "$inner"
library 1
books=("$lib"/*.epub)
book=${books[0]%.epub}
test -f "$book.epub"
test ! -L "$book.epub"
record metadata "$book.metadata"
record content "$book.content"
sha256sum "$book.epub"
cmp Converted.epub "$book.epub"
finish_control STOCK_DONE
