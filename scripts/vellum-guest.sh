#!/bin/bash
# Only staged as native-guest.sh in smoke-vellum.py's fresh Paper Pro home.
set -eu
trap 'echo "Vellum check failed at line $LINENO"' ERR
cd /home/root/native
test "$1" = start
test -f .simulator
test -f .disposable
test ! -e "$HOME/.vellum"
test ! -e "$HOME/xovi"
grep -x 'IMG_VERSION="3.27.1.0"' /etc/os-release
grep Ferrari /sys/devices/soc0/machine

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

# Check the queue-only recipe's actual dependency expression without installing it.
(
    . ./VELBUILD
    read -ra requirements <<< "$depends"
    apk.vellum --root "$HOME/.vellum" --install-root / --no-network \
        add --simulate "${requirements[@]}"
)

# Let the unmodified simulator adapter use the installed files, not native-assets.
ln -s "$HOME/.vellum/bin/jq" jq
for item in xovi.so extensions.d exthome; do
    ln -s "$HOME/xovi/$item" "$item"
done
sha256sum xovi.so extensions.d/*.so jq
./start.sh start

root=$HOME/.local/share/remarkable-fb2
hash=$(cat sample.sha256)
for ((i=0; i<60; i++)); do
    if [[ ! -e $root/jobs/$hash ]] && compgen -G "$root/library/*.metadata" >/dev/null; then
        break
    fi
    if [[ -s $root/jobs/$hash/error.txt ]]; then
        cat "$root/jobs/$hash/error.txt"
        exit 1
    fi
    sleep 1
done
test "$i" -lt 60
receipt=$(jq -ner --arg hash "$hash" '
    [inputs | select(.sha256 == $hash and .targetFormat == "epub") | input_filename] |
    if length == 1 then .[0] else error("expected one receipt") end
' "$root"/library/*.metadata)
uuid=${receipt##*/}
echo "Receipt: ${uuid%.metadata}"
