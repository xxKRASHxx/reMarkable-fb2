#!/bin/bash
# Only staged in smoke-vellum.py's fresh Paper Pro home.
set -Eeu
trap 'line=$LINENO; journalctl -b -u fb2d --no-pager || :; echo "WEB_FAILED Vellum check at line $line"' ERR
cd /home/root/vellum-test
test "$0" = /home/root/vellum-test/vellum-guest.sh
test "$HOME" = /home/root
test -f .disposable
test ! -e "$HOME/.vellum"
test ! -e "$HOME/xovi"
root=$HOME/.local/share/remarkable-fb2
library=$HOME/.local/share/remarkable/xochitl
[[ ! -e $root && ! -L $root ]]
grep -x 'IMG_VERSION="3.27.1.0"' /etc/os-release
grep Ferrari /sys/devices/soc0/machine
if test -w /sys/power/wake_lock; then echo vellum-test > /sys/power/wake_lock; fi

bash bootstrap.sh --offline "$PWD"
vellum_root=$HOME/.vellum
keys=$vellum_root/etc/apk/keys
unit=/etc/systemd/system/fb2d.service
export PATH="$vellum_root/bin:$PATH"
# Use only the generated virtual packages and the unmodified stable index.
printf '%s\n' "$vellum_root/local-repo" "$PWD" > "$vellum_root/etc/apk/repositories"
vellum update
vellum verify aarch64/*.apk
mapfile -t packages < packages
vellum add --no-progress "${packages[@]}"
installed=$(vellum info -v)
printf '%s\n' "$installed"
for spec in rmpp=1.0.0-r0 remarkable-os=3.27.1.0-r0 "${packages[@]}"; do
    grep -Fxq "${spec/=/-}" <<< "$installed"
done

sha256sum "$HOME"/xovi/{xovi.so,extensions.d/*.so} "$vellum_root/bin/jq"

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

# Only the release and guest-generated keys are trusted so far.
reject 'base.apk: UNTRUSTED signature' vellum add --no-progress "$PWD/base.apk"
test "$(vellum info -v)" = "$installed"
test ! -e "$unit"
test ! -e "$root"
cp vellum-dev.rsa.pub "$keys/"
vellum verify base.apk upgrade.apk

# Vellum repairs the real board/OS packages on every invocation. Run its apk
# solver on a separate installed DB with only those two identities varied.
# Omit repositories so it cannot silently reinstall the supported target.
probe=$PWD/probe
mkdir -p "$probe"/{lib/apk/db,etc/apk/keys}
cp "$keys"/*.pub "$probe/etc/apk/keys/"
: > "$probe/etc/apk/repositories"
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
for package in base.apk upgrade.apk; do
    solve rmpp 3.27.1.0 "$package"
    reject '[rmpp]' solve rmppmove 3.27.1.0 "$package"
    reject '[remarkable-os>=3.27.1.0]' solve rmpp 3.27.0.9 "$package"
    reject '[remarkable-os<3.27.1.1]' solve rmpp 3.27.1.1 "$package"
done

mount_state() {
    awk '$2 == "/" || $2 == "/etc" { split($4, options, ","); print $2, $3, options[1] }' /proc/mounts
}
mounts=$(mount_state)
test -n "$mounts"
running() {
    local i
    test "$(mount_state)" = "$mounts"
    test "$(systemctl show -p FragmentPath --value fb2d)" = "$unit"
    systemctl is-enabled --quiet fb2d
    systemctl is-active --quiet fb2d
    invocation=$(systemctl show -p InvocationID --value fb2d)
    test -n "$invocation"
    for ((i=0; i<30; i++)); do
        if journalctl -b --no-pager "_SYSTEMD_INVOCATION_ID=$invocation" |
            grep -Fq "watching $root/inbox"; then break; fi
        sleep 1
    done
    test "$i" -lt 30
    pid=$(systemctl show -p MainPID --value fb2d)
    [[ /proc/$pid/exe -ef $vellum_root/bin/fb2d ]]
    version=$(vellum info -v | grep '^remarkable-fb2-')
    [[ $version =~ ^remarkable-fb2-0\.1\.0_alpha-r([0-9]+)$ ]]
    revision=${BASH_REMATCH[1]}
    echo "$version active, PID $pid"
}

vellum add --no-progress "$PWD/base.apk"
running
first_revision=$revision
hash=$(cat sample.sha256)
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
test ! -e /run/xovi-mb
test ! -e "$root/jobs/$hash/registering"
test ! -e "$root/jobs/$hash/error.txt"
echo "Converted before broker startup"
"$HOME/xovi/start"
for ((i=0; i<60; i++)); do
    if [[ ! -e $root/jobs/$hash ]] && compgen -G "$root/library/*.metadata" >/dev/null; then
        break
    fi
    if [[ -s $root/jobs/$hash/error.txt ]]; then
        cat "$root/jobs/$hash/error.txt"
        false
    fi
    sleep 1
done
test "$i" -lt 60
receipt=$(jq -ner --arg hash "$hash" '
    [inputs | select(.sha256 == $hash and .originalFormat == "fb2" and .targetFormat == "epub") | input_filename] |
    if length == 1 then .[0] else error("expected one receipt") end
' "$root"/library/*.metadata)
uuid=${receipt##*/}
uuid=${uuid%.metadata}
[[ $uuid =~ ^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$ ]]
base=$root/library/$uuid
test "$(sha256sum "$base.fb2" | cut -d' ' -f1)" = "$hash"
[[ -L $base.epub && $base.epub -ef $library/$uuid.epub ]]
echo "Receipt: $uuid"

# Freeze the native writer before taking hashes. The .rm is an annotation
# sentinel, not a reader test. Simulate a retained, uncertain registration.
systemctl stop xochitl
mkdir -p "$library/$uuid"
ink=$library/$uuid/$(cat /proc/sys/kernel/random/uuid).rm
printf 'disposable pen strokes\n' > "$ink"
sha256sum "$library/$uuid.epub" "$library"/*.metadata "$library"/*.content "$ink" > native.sha256
cp SampleFB2.fb2 "$root/staging/queued"
printf '\n' >> "$root/staging/queued"
job=$root/jobs/$(sha256sum "$root/staging/queued" | cut -d' ' -f1)
mkdir "$job"
touch "$job/registering"
mv "$root/staging/queued" "$job/original.fb2"
echo rejected > "$root/rejected/fixture"
echo partial > "$root/staging/.partial"
sha256sum "$base.fb2" "$receipt" "$job"/{registering,original.fb2} \
    "$root/rejected/fixture" "$root/staging/.partial" > private.sha256

native_intact() {
    local epubs=("$library"/*.epub)
    [[ ${#epubs[@]} == 1 && ${epubs[0]} == "$library/$uuid.epub" ]]
    sha256sum -c native.sha256 > /dev/null
}
preserved() {
    native_intact
    sha256sum -c private.sha256 > /dev/null
    [[ -L $base.epub && $base.epub -ef $library/$uuid.epub ]]
}

# Adding a newer local APK invokes apk's upgrade transaction and hooks.
previous=$invocation
vellum add --no-progress "$PWD/upgrade.apk"
running
[[ $revision -gt $first_revision && $invocation != "$previous" ]]
upgraded=$version
preserved

# A duplicate at root after the upgrade's restart must not move or replace the book.
cp "$base.fb2" "$root/staging/again"
mv "$root/staging/again" "$root/inbox/again.fb2"
for ((i=0; i<30; i++)); do
    if journalctl -b --no-pager "_SYSTEMD_INVOCATION_ID=$invocation" |
        grep -Fq "duplicate of $uuid at \"My files/Vellum/Harbour/SampleFB2\""; then break; fi
    sleep 1
done
test "$i" -lt 30
test ! -e "$root/inbox/again.fb2"
test ! -e "$root/jobs/$hash"
preserved
echo "Offline duplicate kept $uuid"

# Model an OS replacement: /home survives but the installed system unit,
# enablement and Vellum marker are gone. Test both recovery and a repeat call.
mount-rw
systemctl disable --now fb2d
test -f "$unit"
rm "$unit" /etc/vellum/reenabled
systemctl daemon-reload
mount-restore
reject needed vellum reenable status
for pass in 1 2; do
    echo "Vellum re-enable $pass"
    vellum reenable > reenable.log 2>&1
    cat reenable.log
    # Vellum 0.3.3 can return success after a failed hook.
    if grep -q 'warning:' reenable.log; then false; fi
    test "$(vellum reenable status)" = ok
    running
    test "$version" = "$upgraded"
    preserved
done

removed() {
    test "$(mount_state)" = "$mounts"
    test "$(vellum info -v)" = "$installed"
    test ! -e "/proc/$pid"
    test "$(systemctl show -p LoadState --value fb2d)" = not-found
    for path in "$unit" /etc/systemd/system/multi-user.target.wants/fb2d.service \
        "$vellum_root/bin/fb2d" "$vellum_root/bin/fb2-convert" \
        "$vellum_root/share/remarkable-fb2/native-register.sh"; do
        [[ ! -e $path && ! -L $path ]]
    done
    native_intact
}

vellum del remarkable-fb2
removed
preserved
vellum add --no-progress "$PWD/upgrade.apk"
running
test "$version" = "$upgraded"
preserved

# Alongside the real EPUB link, include links to native ink, the whole
# native directory and an absent target. Purge must unlink, never traverse.
ln -s "$ink" "$root/library/redirected.epub"
ln -s "$library" "$root/staging/native"
ln -s "$library/missing.epub" "$root/library/dangling.epub"
vellum purge remarkable-fb2
removed
[[ ! -e $root && ! -L $root ]]
test ! -e "$library/missing.epub"
echo "Vellum lifecycle passed; native book and annotation unchanged"

# Only now enable stock web access, for an independent listing after restart.
exec bash /home/.sim-web.sh stock
