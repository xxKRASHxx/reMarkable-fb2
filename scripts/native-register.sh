#!/bin/bash
# Simulator only. Read Xochitl's files; only Librarian may publish to the library.
set -euo pipefail
umask 077
shopt -s nullglob
cd /home/root/native
test -f .simulator
test -f /run/native-import
test "$#" = 5
book=$1
source_hash=$2
destination=$3
name=$4
format=$5
[[ $source_hash =~ ^[0-9a-f]{64}$ && $book == /* && -f $book && ! -L $book && -s $book ]] || exit 1
uuid_re='^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$'
library=/home/root/.local/share/remarkable/xochitl
root=/home/root/.local/share/remarkable-fb2
test -d "$library"
test ! -L "$library"

# Librarian 0.4.0 extracts RMDOC with unzip -o, reusing the archive's UUID.
# It cannot safely guarantee a new, byte-verifiable document.
if [[ $format != epub && $format != pdf ]]; then
    echo "Unsupported safe registration format: $format" >&2
    exit 75
fi

broker() {
    test -p /run/xovi-mb && test -p /run/xovi-mb-out || return 1
    systemd-run --pipe --quiet --wait -p RuntimeMaxSec=15 bash -ec \
        'printf ">e%s\n" "$1" > /run/xovi-mb; cat /run/xovi-mb-out' _ "$1"
}

resolve() {
    [[ -n $destination ]] || return 0
    local file files=("$library"/*.metadata)
    for file in "${files[@]}"; do
        [[ -f $file && ! -L $file && -s $file ]] || return 1
    done
    ./jq -ner --arg destination "$destination" --argjson count "${#files[@]}" \
        -f native-folder.jq "${files[@]}" </dev/null
}

# The broker uses newline frames, colon-separated commands and comma-separated
# arguments. Only allow unambiguous path components for ensureFolder.
if [[ -n $destination && ! $destination =~ $uuid_re ]]; then
    if [[ $destination == /* || $destination == */ || $destination == *//* ||
          $destination =~ (^|/)\.{1,2}(/|$) || $destination =~ [[:cntrl:]:,\>\<\\] ||
          ${#destination} -gt 512 ]]; then
        echo "Invalid folder path" >&2
        exit 75
    fi
fi
parent=$(resolve) || exit 75

find_matches() {
    local file id
    matches=()
    for file in "$library"/*."$format"; do
        [[ -f $file && ! -L $file ]] || return 1
        if cmp -s "$book" "$file"; then
            id=${file##*/}
            matches+=("${id%.*}")
        else
            # A read error is not evidence that the book is absent.
            test "$?" = 1
        fi
    done
}

verify() {
    local id=$1 base="$library/$1" checked
    [[ $id =~ $uuid_re && ${#matches[@]} == 1 && ${matches[0]} == "$id" ]] || return 1
    [[ $parent != missing && ! -L $base.metadata && ! -L $base.content &&
       -f $base.metadata && -f $base.content ]] || return 1
    ./jq -se --arg parent "$parent" --arg format "$format" '
        length == 2 and .[0].type == "DocumentType" and .[0].parent == $parent and
        (.[0].deleted == null or .[0].deleted == false) and .[1].fileType == $format
    ' "$base.metadata" "$base.content" >/dev/null
    checked=$(resolve)
    [[ $checked == "$parent" ]] || return 1
    printf '%s\n' "$id"
}

find_matches
if (( ${#matches[@]} )); then
    verify "${matches[0]}"
    exit 0
fi

# Never replay an uncertain request. Keep the marker with the retained job,
# where it survives a crash but not a successful archive commit.
test ! -e "$root/registration/$source_hash/requested"
job=$root/jobs/$source_hash
state=$job/.librarian
if [[ $book == "$PWD/SampleEPUB.epub" && -f .reference-only ]]; then
    state=/run/reference-import
else
    [[ $book == "$job/book.epub" || $book == "$job/original.$format" ]] || exit 1
    # A path can be renamed or recreated between fb2d's lookup and our
    # invocation. Do not publish into a different, same-named folder.
    {
        read -r source
        read -r pinned
    } < "$job/registering"
    [[ $source == "$source_hash" && $pinned == "$parent" ]] || exit 1
fi
test ! -e "$state"
if [[ $parent == missing ]]; then
    parent=$(broker "ensureFolder:$destination")
fi
if [[ -n $destination ]]; then
    [[ $parent =~ $uuid_re ]] || exit 1
fi
title=${name%.*}
if [[ $source_hash == 1c8aea240cac775ae71e61ccf6c579730ef73b7898890793fef0d83e0dbb6f39 ]]; then
    title="The Tide Post"
elif [[ ! $title =~ ^[[:alnum:]_-][[:alnum:]\ ._-]{0,120}$ ]]; then
    title="Book-${source_hash:0:12}"
fi
mkdir "$state"
input="$state/$title.$format"
cp "$book" "$input"
sync
checked=$(resolve)
[[ $checked == "$parent" ]] || exit 1
uuid=$(broker "importDocument:$input,$parent")
rm "$input"
if [[ ! $uuid =~ $uuid_re ]]; then
    echo "Unconfirmed Librarian response; reconcile before retry" >&2
    exit 1
fi
find_matches
verify "$uuid"
