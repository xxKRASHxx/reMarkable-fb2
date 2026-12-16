#!/bin/bash
# Only staged in smoke-vellum.py's fresh Paper Pro home.
set -eu
trap 'journalctl -b -u fb2d --no-pager; echo "WEB_FAILED Vellum check at line $LINENO"' ERR
cd /home/root/vellum-test
test -f .disposable
test ! -e "$HOME/.vellum"
test ! -e "$HOME/xovi"
grep -x 'IMG_VERSION="3.27.1.0"' /etc/os-release
grep Ferrari /sys/devices/soc0/machine
if test -w /sys/power/wake_lock; then echo vellum-test > /sys/power/wake_lock; fi

bash bootstrap.sh --offline "$PWD"
export PATH="$HOME/.vellum/bin:$PATH"
# Use only the generated virtual packages and the unmodified stable index.
printf '%s\n' "$HOME/.vellum/local-repo" "$PWD" > "$HOME/.vellum/etc/apk/repositories"
vellum update
mapfile -t packages < packages
vellum add --no-progress "${packages[@]}"
installed=$(vellum info -v)
printf '%s\n' "$installed"
for spec in rmpp=1.0.0-r0 remarkable-os=3.27.1.0-r0 "${packages[@]}"; do
    grep -Fxq "${spec/=/-}" <<< "$installed"
done

# Exercise package() and the exact unit, without installing an unsigned APK.
(
    . ./VELBUILD
    read -ra requirements <<< "$depends"
    apk.vellum --root "$HOME/.vellum" --install-root / --no-network \
        add --simulate "${requirements[@]}"
)
cp -r pkg/home/root/.vellum/. "$HOME/.vellum/"
sha256sum "$HOME"/xovi/{xovi.so,extensions.d/*.so} "$HOME/.vellum/bin/jq"
cp "$HOME/.vellum/share/remarkable-fb2/fb2d.service" /run/systemd/system/
systemctl daemon-reload
root=$HOME/.local/share/remarkable-fb2
library=$HOME/.local/share/remarkable/xochitl
hash=$(cat sample.sha256)
chown -R root:root "$root"
chmod 700 "$root" "$root/inbox" "$root/staging"
systemctl start fb2d
mv "$root/staging/seed-$hash" "$root/inbox/sample"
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
base=$root/library/$uuid
test "$(sha256sum "$base.fb2" | cut -d' ' -f1)" = "$hash"
[[ -L $base.epub && $base.epub -ef $library/$uuid.epub ]]
echo "Receipt: $uuid"

# A duplicate at root after a service restart must not move or replace the book.
systemctl restart fb2d
cp "$base.fb2" "$root/staging/again"
mv "$root/staging/again" "$root/inbox/again.fb2"
for ((i=0; i<30; i++)); do
    if journalctl -b -u fb2d --no-pager | grep -Fq "My files/Vellum/Harbour/SampleFB2"; then break; fi
    sleep 1
done
test "$i" -lt 30
epubs=("$library"/*.epub)
[[ ${#epubs[@]} == 1 && ${epubs[0]} == "$library/$uuid.epub" ]]
test ! -e "$root/jobs/$hash"
echo "Offline duplicate kept $uuid"

# Only now enable stock web access, for an independent listing after restart.
exec bash /home/.sim-web.sh stock
