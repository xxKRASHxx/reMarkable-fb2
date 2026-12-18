#!/bin/bash
# Only staged in scripts.sim.smoke_vellum's fresh Paper Pro home.
set -Eeuo pipefail
failed() {
    if declare -F mount_state >/dev/null; then mount_state || :; fi
    journalctl -b -u fb2d --no-pager || :
    echo "WEB_FAILED Vellum check at line $1"
}
trap 'failed "$LINENO"' ERR
cd /home/root/vellum-test
test "$0" = /home/root/vellum-test/vellum-guest.sh
test "$HOME" = /home/root
[[ -f .disposable && ! -L .disposable && $(pwd -P) == "$PWD" ]]
[[ $# == 0 || ( $# == 1 && $1 == resume ) ]]
root=$HOME/.local/share/remarkable-fb2
library=$HOME/.local/share/remarkable/xochitl
archive=$root/library
vellum_root=$HOME/.vellum
keys=$vellum_root/etc/apk/keys
unit=/etc/systemd/system/fb2d.service
share=$vellum_root/share/remarkable-fb2
daemon=$vellum_root/bin/fb2d
converter=$vellum_root/bin/fb2-convert
registrar=$share/native-register.sh
owned=("$daemon" "$converter" "$registrar" "$share/native-folder.jq" "$share/fb2d.service"
       "$vellum_root/hooks/post-os-upgrade/remarkable-fb2")
args=(--root "$root" --library "$library" --converter "$converter"
      --registrar "$registrar" --wait-for-registrar)
uuid_re='^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$'
boot_id=$(cat /proc/sys/kernel/random/boot_id)
[[ $boot_id =~ $uuid_re ]]
grep -x 'IMG_VERSION="3.27.1.0"' /etc/os-release
grep Ferrari /sys/devices/soc0/machine
if test -w /sys/power/wake_lock; then echo vellum-test > /sys/power/wake_lock; fi
# Keep guest kernel warnings from interleaving with serial evidence.
echo 1 > /proc/sys/kernel/printk

# On slow boots the login prompt precedes keystore initialization. Xochitl
# can still be queued behind it with a 60s job timeout and an emergency
# action on failure. We only need the UI when XOVI starts it in register().
systemctl stop xochitl
for ((i=0; i<60; i++)); do
    if systemctl is-active --quiet keystore; then break; fi
    if systemctl is-failed --quiet keystore; then break; fi
    sleep 1
done
systemctl is-active keystore

absent() {
    local path
    for path; do [[ ! -e $path && ! -L $path ]] || return 1; done
}

offline() {
    local conf=$HOME/.config/remarkable/xochitl.conf
    absent "$HOME/native" "$HOME/fb2-guest.sh" /run/native-import /run/fb2-ready \
        /run/systemd/system/native-fb2d.service /run/systemd/system/xochitl.service.d/native.conf \
        "$share/sim-register.sh" "$PWD/sim-register.sh" "$PWD/fb2d" "$PWD/fb2-convert"
    if [[ -f $conf ]]; then
        awk '/^WebInterfaceEnabled=/ && $0 != "WebInterfaceEnabled=false" { exit 1 }' "$conf"
    fi
    # Never enable the stock HTTP listener until after purge.
    awk '$2 ~ /:0050$/ && $4 == "0A" { exit 1 }' /proc/net/tcp*
}

digest() {
    sha256sum "$1" | cut -d' ' -f1
}

check_inputs() {
    local file version_re='^remarkable-fb2-[0-9][0-9a-z._]*-r[0-9]+$'
    absent vellum-{dev,release}.rsa "$keys"/vellum-{dev,release}.rsa
    for file in candidate artifacts.sha256 base.apk upgrade.apk SampleFB2.fb2 sample.sha256; do
        [[ -f $file && ! -L $file && -s $file ]] || return 1
    done
    # Treat the host's build identities as data, never source them as shell code.
    read -r base_version upgrade_version public < candidate
    [[ $base_version =~ $version_re && $upgrade_version =~ $version_re ]] || return 1
    [[ $public == vellum-dev.rsa.pub || $public == vellum-release.rsa.pub ]] || return 1
    [[ -f $public && ! -L $public && -s $public ]] || return 1
    # Compare the exact allowlist before passing a checksum file to sha256sum.
    sha256sum base.apk upgrade.apk "$public" > observed.sha256
    cmp artifacts.sha256 observed.sha256
    cat observed.sha256
    awk '
        NR == 1 { if ($0 != "-----BEGIN PUBLIC KEY-----") exit 1; next }
        done { exit 1 }
        /^-----END PUBLIC KEY-----$/ { done=1; next }
        !/^[A-Za-z0-9+\/=]+$/ { exit 1 }
        END { if (!done || NR < 3) exit 1 }
    ' "$public"
    hash=$(cat sample.sha256)
    test "$hash" = "$(digest SampleFB2.fb2)"
}

offline
check_inputs
export PATH="$vellum_root/bin:$PATH"

reject() {
    local expected=$1
    shift
    if "$@" > rejection.log 2>&1; then
        echo "Unexpected success: $*"
        return 1
    fi
    cat rejection.log
    grep -Fq "$expected" rejection.log
}

# Vellum repairs the real board/OS packages on every invocation. Run its apk
# solver on a separate installed DB with only those two identities varied.
# Omit repositories so it cannot silently reinstall the supported target.
probe=$PWD/probe
solve() {
    local board=$1 version=$2 package=$3
    printf '%s\n' "$board" remarkable-os > "$probe/etc/apk/world"
    awk -v board="$board" -v version="$version" '
        /^P:/ { os = ($0 == "P:remarkable-os") }
        /^P:rmpp$/ { $0 = "P:" board }
        os && /^V:/ { $0 = "V:" version "-r0" }
        { print }
    ' "$vellum_root/lib/apk/db/installed" > "$probe/lib/apk/db/installed"
    apk.vellum --root "$probe" --arch aarch64 --no-network add --simulate --no-progress "$PWD/$package"
}

bootstrap() {
    local packages spec package
    absent "$vellum_root" "$HOME/xovi" "$root" "$unit" "$probe" boot.id
    bash bootstrap.sh --offline "$PWD"
    # Use only the generated virtual packages and the unmodified stable index.
    printf '%s\n' "$vellum_root/local-repo" "$PWD" > "$vellum_root/etc/apk/repositories"
    vellum update
    vellum verify aarch64/*.apk
    mapfile -t packages < packages
    vellum add --no-progress "${packages[@]}"
    vellum info -v > installed
    cat installed
    for spec in rmpp=1.0.0-r0 remarkable-os=3.27.1.0-r0 "${packages[@]}"; do
        grep -Fxq "${spec/=/-}" installed
    done
    sha256sum "$HOME"/xovi/{xovi.so,extensions.d/*.so} "$vellum_root/bin/jq"

    # Only the release and guest-generated keys are trusted so far.
    reject 'base.apk: UNTRUSTED signature' vellum add --no-progress "$PWD/base.apk"
    test "$(vellum info -v)" = "$(cat installed)"
    absent "$unit" "$root" "$keys/$public" "${owned[@]}"
    cp "$public" "$keys/"
    vellum verify base.apk upgrade.apk

    mkdir -p "$probe"/{lib/apk/db,etc/apk/keys}
    cp "$public" "$probe/etc/apk/keys/"
    : > "$probe/etc/apk/repositories"
    for package in base.apk upgrade.apk; do
        solve rmpp 3.27.1.0 "$package"
        reject '[rmpp]' solve rmppmove 3.27.1.0 "$package"
        reject '[remarkable-os>=3.27.1.0]' solve rmpp 3.27.0.9 "$package"
        reject '[remarkable-os<3.27.1.1]' solve rmpp 3.27.1.1 "$package"
        # A separate, non-executed reference copy signed by the test key alone.
        mkdir "$probe/$package"
        apk.vellum --root "$probe" --arch aarch64 --no-network extract \
            --destination "$probe/$package" "$PWD/$package"
    done
}

mount_state() {
    awk '$2 == "/" || $2 == "/etc" { split($4, options, ","); print $2, $3, options[1] }' /proc/mounts
}

# A reader can arrive after the /proc check, even between the package hook
# and Vellum's marker write. Retry only util-linux's exact busy failure,
# inside mount-rw. Neither the hook nor the transaction may be replayed.
mkdir -m 700 /run/vellum-test
cat > /run/vellum-test/umount <<'UMOUNT'
#!/bin/sh
if [ "$#" != 2 ] || [ "$1" != -R ] || [ "$2" != /etc ]; then
    exec /usr/bin/umount "$@"
fi
export LC_ALL=C
for attempt in 1 2 3 4; do
    message=$(/usr/bin/umount "$@" 2>&1)
    status=$?
    if [ "$status" != 32 ] || [ "$message" != 'umount: /etc: target is busy.' ]; then
        if [ -n "$message" ]; then printf '%s\n' "$message" >&2; fi
        exit "$status"
    fi
    echo "$message Retrying unmount ($attempt/4)" >&2
    sleep 0.2 || exit 1
done
exec /usr/bin/umount "$@"
UMOUNT
chmod 700 /run/vellum-test/umount

wait_for_overlay() {
    # Both services periodically open /etc/ssl/certs. They can race not
    # just the APK hook but Vellum's second unmount for its re-enable marker.
    # XOVI or the stock web check starts Xochitl after the transactions.
    systemctl stop xochitl mdm-agent
    # Drain other readers before mount-rw. Never retry a failed transaction.
    local readers i
    for ((i=0; i<15; i++)); do
        readers=$( { ls -ldn /proc/[0-9]*/{cwd,fd/*} 2>/dev/null || :; } |
            awk '/ -> \/etc(\/|$)/')
        if [[ -z $readers ]]; then return; fi
        echo "Waiting for /etc: $readers"
        sleep 1
    done
    return 1
}

with_overlay() {
    wait_for_overlay
    # apk resets PATH unless --preserve-env is set (implicit for purge).
    # Pass only the disposable guest's command path and home to the CLI.
    env -i HOME="$HOME" PATH="/run/vellum-test:/usr/sbin:/usr/bin:/sbin:/bin:$vellum_root/bin" "$@"
}

logged() {
    journalctl -b --no-pager "_SYSTEMD_INVOCATION_ID=$invocation" | grep -F "$1" >/dev/null
}

running() {
    local package=$1 version=$2 i path owners
    offline
    test "$(mount_state)" = "$(cat mounts)"
    # On resume, require a new auto-started watcher before invoking Vellum.
    for ((i=0; i<30; i++)); do
        if systemctl is-active --quiet fb2d; then break; fi
        sleep 1
    done
    test "$i" -lt 30
    test "$(systemctl show -p FragmentPath --value fb2d)" = "$unit"
    test -z "$(systemctl show -p DropInPaths --value fb2d)"
    [[ -f $unit && ! -L $unit && ! $unit -ef $share/fb2d.service ]]
    cmp "$share/fb2d.service" "$unit"
    systemctl is-enabled --quiet fb2d
    invocation=$(systemctl show -p InvocationID --value fb2d)
    [[ $invocation =~ ^[a-f0-9]{32}$ ]]
    for ((i=0; i<30; i++)); do
        if logged "watching $root/inbox"; then break; fi
        sleep 1
    done
    test "$i" -lt 30
    pid=$(systemctl show -p MainPID --value fb2d)
    [[ /proc/$pid/exe -ef $daemon && $(readlink "/proc/$pid/exe") == "$daemon" ]]
    printf '%s\0' "$daemon" "${args[@]}" > expected.cmdline
    cmp expected.cmdline "/proc/$pid/cmdline"
    [[ -f $keys/$public && ! -L $keys/$public ]]
    cmp "$public" "$keys/$public"
    test "$(vellum info -v | grep '^remarkable-fb2-')" = "$version"
    owners=$(vellum info --who-owns "${owned[@]}")
    for path in "${owned[@]}"; do
        [[ -f $path && ! -L $path ]]
        grep -Fxq "$path is owned by $version" <<< "$owners"
        cmp "$probe/$package$path" "$path"
    done
    [[ -x $daemon && -x $converter && -x $registrar ]]
    test "$(systemctl show -p InvocationID --value fb2d)" = "$invocation"
    echo "$version active, PID $pid"
}

queued() {
    local job=$root/jobs/$1
    [[ -s $job/book.epub && ! -L $job/book.epub ]]
    absent "$job"/{registering,registered,imported.uuid,registrar.stdout,error.txt,.librarian}
    cmp "$2" "$job/original.fb2"
    jq -e --arg name "$2" --arg source "$3" --arg dest "$4" '
        . == {originalName:$name, source:$source, destination:$dest}
    ' "$job/metadata.json" >/dev/null
}

# Activate the installed XOVI only after inspecting the offline job. Confirm
# that the pre-activation EPUB bytes are exactly what Librarian published.
register() {
    local job=$root/jobs/$1 expected i receipt
    offline
    absent /run/xovi-mb /run/xovi-mb-out
    expected=$(digest "$job/book.epub")
    "$HOME/xovi/start"
    for ((i=0; i<60; i++)); do
        if [[ ! -e $job ]]; then break; fi
        if [[ -s $job/error.txt ]]; then
            cat "$job/error.txt"
            return 1
        fi
        sleep 1
    done
    test "$i" -lt 60
    test "$(systemctl show -p InvocationID --value fb2d)" = "$invocation"
    offline
    systemctl stop xochitl
    receipt=$(jq -ner --arg hash "$1" --arg name "$2" --arg source "$3" '
        [inputs | select(.sha256 == $hash and .originalName == $name and .source == $source
            and .originalFormat == "fb2" and .targetFormat == "epub") | input_filename] |
        if length == 1 then .[0] else error("expected one receipt") end
    ' "$archive"/*.metadata </dev/null)
    registered=${receipt##*/}
    registered=${registered%.metadata}
    [[ $registered =~ $uuid_re ]]
    test "$(digest "$archive/$registered.fb2")" = "$1"
    test "$(digest "$library/$registered.epub")" = "$expected"
    sha256sum "$library/$registered.epub" >> native.sha256
    sha256sum "$archive/$registered.fb2" "$receipt" >> private.sha256
}

# Xochitl may rewrite timestamps and other metadata on startup. Pin the
# complete identity chain, not the serialization of those mutable fields.
chain() {
    jq -ner --arg id "$1" --arg path "$2" --arg uuid "$uuid_re" '
        (reduce inputs as $doc ({};
            (input_filename | split("/")[-1] | rtrimstr(".metadata")) as $key |
            if has($key) then error("duplicate metadata") else .[$key] = $doc end
        )) as $index |
        def parent($key; $kind; $name):
            $index[$key] |
            select(($key | test($uuid)) and .type == $kind and .visibleName == $name
                   and (.deleted == null or .deleted == false)) | .parent;
        ($path | split("/")) as $names |
        parent($id; "DocumentType"; $names[2]) as $inner |
        parent($inner; "CollectionType"; $names[1]) as $outer |
        select(parent($outer; "CollectionType"; $names[0]) == "") |
        [$outer, $inner, $id] | join("/")
    ' "$library"/*.metadata </dev/null
}

sample_path=Vellum/Harbour/SampleFB2
drive_path=Offline/Fiction/DriveBook
drive_uuid=

native_intact() {
    local id file ids=("$uuid") epubs=("$library"/*.epub) metadata=("$library"/*.metadata)
    [[ -d $library && ! -L $library && -f $ink && ! -L $ink ]]
    test "$(chain "$uuid" "$sample_path")" = "$(cat sample.chain)"
    if [[ -n $drive_uuid ]]; then
        ids+=("$drive_uuid")
        test "$(chain "$drive_uuid" "$drive_path")" = "$(cat drive.chain)"
    fi
    # A fresh library must have exactly two folders per EPUB and no extra
    # document (including a Notebook, trashed duplicate or raw FB2).
    (( ${#epubs[@]} == ${#ids[@]} && ${#metadata[@]} == 3 * ${#ids[@]} ))
    for file in "${metadata[@]}" "$library"/*.content; do
        [[ -f $file && ! -L $file && -f ${file%.*}.metadata ]]
    done
    for file in "$library"/*.[fF][bB]2; do echo "Unexpected native FB2: $file"; return 1; done
    for id in "${ids[@]}"; do
        [[ -f $library/$id.epub && ! -L $library/$id.epub ]]
        jq -se 'length == 1 and .[0].fileType == "epub"' "$library/$id.content" >/dev/null
    done
    sha256sum -c native.sha256 >/dev/null
}

preserved() {
    local id files=("$archive"/*) jobs=("$root"/jobs/*) intent=("$uncertain"/*)
    offline
    native_intact
    [[ -d $root && ! -L $root && -d $archive && ! -L $archive ]]
    sha256sum -c private.sha256 >/dev/null
    absent "$root/jobs/$hash" "$root/pending" "$root/legacy"
    (( ${#intent[@]} == 2 ))
    if [[ -z $drive_uuid ]]; then
        (( ${#files[@]} == 3 && ${#jobs[@]} == 2 ))
        queued "$drive_hash" DriveBook.fb2 usb-drive Offline/Fiction
        sha256sum -c queued.sha256 >/dev/null
    else
        (( ${#files[@]} == 6 && ${#jobs[@]} == 1 ))
        absent "$root/jobs/$drive_hash"
    fi
    for id in "$uuid" "$drive_uuid"; do
        if [[ -z $id ]]; then continue; fi
        [[ ! -L $archive/$id.fb2 && ! -L $archive/$id.metadata &&
           -L $archive/$id.epub && $archive/$id.epub -ef $library/$id.epub &&
           $(readlink "$archive/$id.epub") == "../../remarkable/xochitl/$id.epub" ]]
    done
}

scan_drive() {
    local drive=$PWD/drive
    mkdir "$drive"
    mount -t tmpfs tmpfs "$drive"
    mkdir -p "$drive/Import/Offline/Fiction"
    cp DriveBook.fb2 "$drive/Import/Offline/Fiction/"
    cp SampleFB2.fb2 "$drive/Import/Renamed.fb2"
    mount -t tmpfs -o remount,ro tmpfs "$drive"
    awk -v drive="$drive" '$2 == drive && $3 == "tmpfs" && $4 ~ /^ro,/ { found=1 }
        END { exit !found }' /proc/mounts
    offline
    # No registrar in this one-shot scan. Only the enabled unit may recover
    # the job on the next boot, with the drive already disconnected.
    "$daemon" --root "$root" --library "$library" --converter "$converter" \
        --import-drive "$drive" > drive.log 2>&1 || { cat drive.log; return 1; }
    cat drive.log
    grep -Fxq "$hash: duplicate of $uuid at \"My files/$sample_path\"" drive.log
    cmp DriveBook.fb2 "$drive/Import/Offline/Fiction/DriveBook.fb2"
    cmp SampleFB2.fb2 "$drive/Import/Renamed.fb2"
    umount "$drive"
    rmdir "$drive"
}

if [[ $# == 0 ]]; then
    bootstrap
    mount_state > mounts
    test -s mounts
    with_overlay vellum add --preserve-env --no-progress "$PWD/base.apk"
    running base.apk "$base_version"
    systemctl start mdm-agent
    shopt -s nullglob
    mkdir "$root/staging/sample"
    cp SampleFB2.fb2 "$root/staging/sample/payload"
    printf '%s\n' '{"originalName":"SampleFB2.fb2","source":"local","destination":"Vellum/Harbour"}' \
        > "$root/staging/sample/metadata.json"
    mv "$root/staging/sample" "$root/inbox/"
    for ((i=0; i<30; i++)); do
        if [[ -s $root/jobs/$hash/book.epub ]]; then break; fi
        sleep 1
    done
    test "$i" -lt 30
    queued "$hash" SampleFB2.fb2 local Vellum/Harbour
    echo "Converted before broker startup"
    register "$hash" SampleFB2.fb2 local
    uuid=$registered
    chain "$uuid" "$sample_path" > sample.chain
    echo "Receipt: $uuid"

    # Stop the watcher to release its exclusive lock, leaving it enabled.
    systemctl stop fb2d
    systemctl is-enabled --quiet fb2d
    mkdir -p "$library/$uuid"
    ink=$library/$uuid/$(cat /proc/sys/kernel/random/uuid).rm
    printf 'disposable pen strokes\n' > "$ink"
    sha256sum "$ink" >> native.sha256
    native_intact
    sha256sum "$library"/*.metadata "$library"/*.content > before-scan.sha256
    sed 's/The Tide Post/DriveBook/g' SampleFB2.fb2 > DriveBook.fb2
    drive_hash=$(digest DriveBook.fb2)
    test "$drive_hash" != "$hash"
    scan_drive
    sha256sum "$root/jobs/$drive_hash"/{book.epub,original.fb2,metadata.json} > queued.sha256

    # A separate uncertain registration is never safe to retry, even when
    # XOVI becomes available again. Also retain rejected and partial inputs.
    cp SampleFB2.fb2 "$root/staging/queued"
    printf '\n' >> "$root/staging/queued"
    uncertain=$root/jobs/$(digest "$root/staging/queued")
    mkdir "$uncertain"
    touch "$uncertain/registering"
    mv "$root/staging/queued" "$uncertain/original.fb2"
    echo rejected > "$root/rejected/fixture"
    echo partial > "$root/staging/.partial"
    sha256sum "$uncertain"/{registering,original.fb2} "$root/rejected/fixture" \
        "$root/staging/.partial" >> private.sha256
    preserved
    sha256sum -c before-scan.sha256 >/dev/null
    printf '%s\n' "$boot_id" "$uuid" "$ink" "$uncertain" > boot.id
    sha256sum boot.id mounts installed candidate artifacts.sha256 sample.sha256 SampleFB2.fb2 DriveBook.fb2 \
        sample.chain queued.sha256 native.sha256 private.sha256 > resume.sha256
    echo "VELLUM_REBOOT $boot_id"
    sync
    systemctl reboot
    exit 0
fi

shopt -s nullglob
sha256sum -c resume.sha256
mapfile -t state < boot.id
[[ ${state[0]} =~ $uuid_re && ${state[0]} != "$boot_id" && ${state[1]} =~ $uuid_re ]]
uuid=${state[1]}
ink=${state[2]}
uncertain=${state[3]}
drive_hash=$(digest DriveBook.fb2)
running base.apk "$base_version"
preserved
echo "VELLUM_RESUMED $boot_id"
register "$drive_hash" DriveBook.fb2 usb-drive
drive_uuid=$registered
test "$uuid" != "$drive_uuid"
chain "$drive_uuid" "$drive_path" > drive.chain
# Xochitl is stopped again. Pin even mutable files byte-for-byte through
# upgrade, re-enable, ordinary removal, reinstall and purge.
cat native.sha256
sha256sum "$library"/*.metadata "$library"/*.content >> native.sha256
preserved
echo "Drive receipt: $drive_uuid"

# Adding a newer local APK invokes apk's upgrade transaction and hooks.
previous=$invocation
sha256sum -c artifacts.sha256
with_overlay vellum add --preserve-env --no-progress "$PWD/upgrade.apk"
running upgrade.apk "$upgrade_version"
test "$invocation" != "$previous"
preserved

# Re-submit both originals at root after the upgrade's restart. Wait for
# claim cleanup too: the duplicate log precedes removal of pending/.
duplicate() {
    local id=$1 path=$2 i
    cp "$archive/$id.fb2" "$root/staging/again"
    mv "$root/staging/again" "$root/inbox/again.fb2"
    for ((i=0; i<30; i++)); do
        if logged "duplicate of $id at \"My files/$path\"" && [[ ! -e $root/pending ]]; then break; fi
        sleep 1
    done
    test "$i" -lt 30
    absent "$root/inbox/again.fb2"
    preserved
    echo "Offline duplicate kept $id"
}
duplicate "$uuid" "$sample_path"
duplicate "$drive_uuid" "$drive_path"

# Model an OS replacement: /home survives but the installed system unit,
# enablement and Vellum marker are gone. Test both recovery and a repeat call.
with_overlay mount-rw
systemctl disable --now fb2d
test -f "$unit"
rm "$unit" /etc/vellum/reenabled
systemctl daemon-reload
mount-restore
reject needed vellum reenable status
preserved
for pass in 1 2; do
    previous=$invocation
    echo "Vellum re-enable $pass"
    with_overlay vellum reenable > reenable.log 2>&1
    cat reenable.log
    # Vellum 0.3.3 can return success after a failed hook.
    if grep -q 'warning:' reenable.log; then false; fi
    test "$(vellum reenable status)" = ok
    running upgrade.apk "$upgrade_version"
    test "$invocation" != "$previous"
    preserved
done

removed() {
    test "$(mount_state)" = "$(cat mounts)"
    test "$(vellum info -v)" = "$(cat installed)"
    test ! -e "/proc/$pid"
    test "$(systemctl show -p LoadState --value fb2d)" = not-found
    absent "$unit" /etc/systemd/system/multi-user.target.wants/fb2d.service "${owned[@]}"
}

with_overlay vellum del --preserve-env remarkable-fb2
removed
preserved
sha256sum -c artifacts.sha256
with_overlay vellum add --preserve-env --no-progress "$PWD/upgrade.apk"
running upgrade.apk "$upgrade_version"
preserved

# Alongside the real EPUB link, include links to native ink, the whole
# native directory and an absent target. Purge must unlink, never traverse.
ln -s "$ink" "$root/library/redirected.epub"
ln -s "$library" "$root/staging/native"
ln -s "$library/missing.epub" "$root/library/dangling.epub"
with_overlay vellum purge remarkable-fb2
removed
absent "$root" "$library/missing.epub"
native_intact
offline
echo "Vellum lifecycle passed; native book and annotation unchanged"

# Only now enable stock web access, for an independent listing after restart.
systemctl start mdm-agent
exec bash /home/.sim-web.sh stock
