#!/bin/bash
# Read Xochitl's files; only Librarian may publish to the library.
set -euo pipefail
umask 077
shopt -s nullglob
uuid_re='^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$'
library=/home/root/.local/share/remarkable/xochitl
root=/home/root/.local/share/remarkable-fb2
jq=/home/root/.vellum/bin/jq
resolver=/home/root/.vellum/share/remarkable-fb2/native-folder.jq

pipes() {
    [[ -p /run/xovi-mb && ! -L /run/xovi-mb &&
       -p /run/xovi-mb-out && ! -L /run/xovi-mb-out ]]
}

broker() {
    pipes || return 1
    systemd-run --pipe --quiet --wait -p RuntimeMaxSec=15 bash -ec \
        'printf ">e%s\n" "$1" > /run/xovi-mb; cat /run/xovi-mb-out' _ "$1"
}

ready() {
    local invocation probe reply
    [[ -d $library && ! -L $library ]] && pipes || return 1
    invocation=$(systemctl show -p InvocationID --value xochitl) || return 1
    [[ $invocation =~ ^[a-f0-9]{32}$ ]] || return 1
    # A previous Xochitl process can leave both FIFOs and journal messages.
    journalctl -b "_SYSTEMD_INVOCATION_ID=$invocation" --no-pager |
        grep -F '[librarian]: Library resolved' >/dev/null || return 1
    # Librarian 0.4.0 echoes UUID lookups without changing the library.
    read -r probe < /proc/sys/kernel/random/uuid || return 1
    reply=$(broker "lookupEntry:$probe") || return 1
    [[ $reply == "$probe" && $(systemctl show -p InvocationID --value xochitl) == "$invocation" ]]
}

resolve() {
    [[ -n $destination ]] || return 0
    local file files=("$library"/*.metadata)
    for file in "${files[@]}"; do
        [[ -f $file && ! -L $file && -s $file ]] || return 1
    done
    "$jq" -ner --arg destination "$destination" --argjson count "${#files[@]}" \
        -f "$resolver" "${files[@]}" </dev/null
}

prepare() {
    test "$#" = 5
    book=$1
    source_hash=$2
    destination=$3
    name=$4
    format=$5
    [[ $source_hash =~ ^[0-9a-f]{64}$ && $book == /* && -f $book && ! -L $book && -s $book ]] || exit 1
    # Librarian 0.4.0 extracts RMDOC with unzip -o, reusing the archive's UUID.
    if [[ $format != epub && $format != pdf ]]; then
        echo "Unsupported safe registration format: $format" >&2
        exit 75
    fi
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
    [[ -d $library && ! -L $library ]] || exit 75
    parent=$(resolve) || exit 75
    title=${name%.*}
    if [[ ! $title =~ ^[[:alnum:]_-][[:alnum:]\ ._-]{0,120}$ ]]; then
        title="Book-${source_hash:0:12}"
    fi
}

check_job() {
    local job=$root/jobs/$source_hash source pinned payload actual
    state=$job/.librarian
    [[ $book == "$job/book.epub" && $format == epub || $book == "$job/original.$format" ]] || exit 1
    [[ -f $job/registering && ! -L $job/registering ]] || exit 1
    {
        read -r source
        read -r pinned
        read -r payload
    } < "$job/registering"
    actual=$(sha256sum "$book")
    # A path can be renamed or recreated between fb2d's lookup and our invocation.
    [[ $source == "$source_hash" && $pinned == "$parent" && $payload == "${actual%% *}" ]] || exit 1
}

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
    "$jq" -se --arg parent "$parent" --arg format "$format" '
        length == 2 and .[0].type == "DocumentType" and .[0].parent == $parent and
        (.[0].deleted == null or .[0].deleted == false) and .[1].fileType == $format
    ' "$base.metadata" "$base.content" >/dev/null
    checked=$(resolve)
    [[ $checked == "$parent" ]] || return 1
    printf '%s\n' "$id"
}

register() {
    local input checked uuid previous=$root/registration/$source_hash/requested
    find_matches
    if (( ${#matches[@]} )); then
        verify "${matches[0]}"
        return
    fi

    [[ ! -e $previous && ! -L $previous && ! -e $state && ! -L $state ]] || exit 1
    pipes || exit 75
    # Never propagate a broker's exit 75 after a possible write. Retain both
    # the daemon's intent and this marker on any uncertain outcome.
    mkdir "$state"
    input="$state/$title.$format"
    cp "$book" "$input"
    sync
    if [[ $parent == missing ]]; then
        parent=$(broker "ensureFolder:$destination") || exit 1
    fi
    if [[ -n $destination ]]; then
        [[ $parent =~ $uuid_re ]] || exit 1
    fi
    checked=$(resolve) || exit 1
    [[ $checked == "$parent" ]] || exit 1
    uuid=$(broker "importDocument:$input,$parent") || exit 1
    if [[ ! $uuid =~ $uuid_re ]]; then
        echo "Unconfirmed Librarian response; reconcile before retry" >&2
        exit 1
    fi
    find_matches
    verify "$uuid"
    rm "$input"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    if [[ $# == 1 && $1 == --ready ]]; then
        ready || exit 75
        exit 0
    fi
    prepare "$@"
    check_job
    register
fi
