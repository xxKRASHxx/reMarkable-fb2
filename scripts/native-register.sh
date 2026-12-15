#!/bin/bash
# Single writer, fixed fixtures, disposable guest only. Library access here is read-only.
set -eu
test -f /home/root/native/.disposable
test -f /run/native-import
epub=$1
source_hash=$2
[[ $source_hash =~ ^[0-9a-f]{64}$ ]]
library=/home/root/.local/share/remarkable/xochitl
state=/home/root/.local/share/remarkable-fb2/registration/$source_hash
mkdir -p "$state"

verify() {
    [[ $1 =~ ^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$ ]] &&
        test -s "$library/$1.metadata" && test -s "$library/$1.content" &&
        cmp -s "$epub" "$library/$1.epub"
}

# A lost reply or daemon crash must not lead to a second import. The plugin
# makes a byte-for-byte copy; don't trust a display name or a partial entry.
matches=()
for book in "$library"/*.epub; do
    if test -f "$book" && cmp -s "$epub" "$book"; then
        uuid=${book##*/}
        matches+=("${uuid%.epub}")
    fi
done
if (( ${#matches[@]} )); then
    test "${#matches[@]}" = 1
    verify "${matches[0]}"
    printf '%s\n' "${matches[0]}"
    exit 0
fi

test -p /run/xovi-mb
test -p /run/xovi-mb-out
# If a request could still be in flight, fail closed instead of retrying it.
mkdir "$state/requested"
# Never put caller-controlled text on the broker pipe.
if [[ $epub = /home/root/native/SampleEPUB.epub ]]; then
    input=$epub
else
    input="$state/FB2-${source_hash:0:12}.epub"
    if [[ $source_hash = "$(cat /run/native-import)" ]]; then
        input="$state/The Tide Post.epub"
    fi
    ln "$epub" "$input"
fi
uuid=$(systemd-run --pipe --quiet --wait -p RuntimeMaxSec=15 bash -ec \
    'echo ">eimportDocument:$1" > /run/xovi-mb; cat /run/xovi-mb-out' _ "$input")
if ! verify "$uuid"; then
    echo "Unconfirmed Librarian response: $uuid" >&2
    exit 1
fi
if [[ $input != "$epub" ]]; then rm "$input"; fi
printf '%s\n' "$uuid"
