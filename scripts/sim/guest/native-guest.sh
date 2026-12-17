#!/bin/bash
# Simulator only. No reliance on USB, the web relay, or Xochitl's current folder.
set -eu
umask 077
shopt -s nullglob
cd /home/root/native
test -f .simulator
grep -qx 'IMG_VERSION="3.27.1.0"' /etc/os-release
root=/home/root/.local/share/remarkable-fb2
override=/run/systemd/system/xochitl.service.d/native.conf
library=/home/root/.local/share/remarkable/xochitl

publish_seeds() {
    local stage id hash
    for dir in "$root" "$root/staging" "$root/inbox"; do
        [[ -d $dir && ! -L $dir ]]
        chown root:root "$dir"
        chmod 700 "$dir"
    done
    for stage in "$root"/staging/seed-*; do
        id=${stage##*/}
        [[ $id =~ ^seed-[a-f0-9]{64}$ && -d $stage && ! -L $stage ]]
        for file in "$stage/payload" "$stage/metadata.json"; do
            [[ -f $file && -s $file && ! -L $file && $(stat -c %h "$file") == 1 ]]
            chown root:root "$file"
            chmod 600 "$file"
        done
        hash=$(sha256sum "$stage/payload")
        [[ ${hash%% *} == "${id#seed-}" ]]
        [[ ! -e $root/inbox/$id && ! -L $root/inbox/$id ]]
        chown root:root "$stage"
        chmod 700 "$stage"
        sync
        mv "$stage" "$root/inbox/$id"
        sync
    done
}

receipt() {
    local file id ids=()
    for file in "$root"/library/*.metadata; do
        if ./jq -e --arg hash "$1" '.sha256 == $hash' "$file" >/dev/null; then
            id=${file##*/}
            ids+=("${id%.metadata}")
        fi
    done
    [[ ${#ids[@]} == 1 && ! -e $root/jobs/$1 ]] || return 1
    printf '%s\n' "${ids[0]}"
}

check_demo() {
    local sample reference converted uuid i
    sample=$(cat demo.fb2.sha256)
    reference=$(cat demo.epub.sha256)
    echo "$sample" > /run/native-import
    for ((i=0; i<90; i++)); do
        if converted=$(receipt "$sample") && uuid=$(receipt "$reference"); then break; fi
        systemctl is-active --quiet native-fb2d
        if [[ -s $root/jobs/$sample/error.txt || -s $root/jobs/$reference/error.txt ]]; then
            journalctl -b -u native-fb2d --no-pager
            return 1
        fi
        sleep 1
    done
    test "$i" -lt 90
    test "$converted" != "$uuid"
    test "$(sha256sum "$root/library/$converted.fb2" | cut -d' ' -f1)" = "$sample"
    test "$(sha256sum "$library/$uuid.epub" | cut -d' ' -f1)" = "$reference"
    [[ -L $root/library/$converted.epub && -s $library/$converted.epub ]]
    [[ $root/library/$converted.epub -ef $library/$converted.epub ]]
    echo "Reference: $uuid"
    echo "Converted: $converted"
}

case "${1:-}" in
    start)
        trap 'rm -f /run/fb2-ready; echo NATIVE_FAILED "$LINENO"' ERR
        test ! -e /run/native-import
        rm -f /run/fb2-ready
        mkdir -p "${override%/*}"
        cat > "$override" <<'EOF'
[Service]
Environment=LD_PRELOAD=/home/root/native/xovi.so
Environment=XOVI_ROOT=/home/root/native/
Restart=no
EOF
        systemctl daemon-reload
        systemctl restart xochitl
        # Check this invocation, not stale log messages from an earlier start.
        invocation=$(systemctl show -p InvocationID --value xochitl)
        for ((i=0; i<60; i++)); do
            if [[ -p /run/xovi-mb && -p /run/xovi-mb-out ]] &&
                journalctl -b "_SYSTEMD_INVOCATION_ID=$invocation" --no-pager |
                    grep -Fq '[librarian]: Library resolved'; then
                break
            fi
            sleep 1
        done
        test "$i" -lt 60
        touch /run/native-import
        ./jq --version
        if [[ -f .reference-only && -f .disposable ]]; then
            hash=$(sha256sum SampleEPUB.epub)
            args=("$PWD/SampleEPUB.epub" "${hash%% *}" "" SampleEPUB.epub epub)
            uuid=$(./native-register.sh "${args[@]}")
            echo "Reference: $uuid"
            test "$(./native-register.sh "${args[@]}")" = "$uuid"
        else
            [[ -f .fb2-enabled && -x fb2-convert && -x native-register.sh ]]
            ./fb2d --help | grep -q -- '--library'
            publish_seeds
            cat > /run/systemd/system/native-fb2d.service <<EOF
[Unit]
BindsTo=xochitl.service
After=xochitl.service
[Service]
ExecStart=$PWD/fb2d --root $root --converter $PWD/fb2-convert --registrar $PWD/native-register.sh
ExecStopPost=/bin/rm -f /run/fb2-ready
EOF
            systemctl daemon-reload
            systemctl start native-fb2d
            invocation=$(systemctl show -p InvocationID --value native-fb2d)
            for ((i=0; i<90; i++)); do
                systemctl is-active --quiet native-fb2d
                if journalctl -b "_SYSTEMD_INVOCATION_ID=$invocation" --no-pager |
                    grep -Fq "watching $root/inbox"; then break; fi
                sleep 1
            done
            test "$i" -lt 90
            if test -f demo.fb2.sha256; then check_demo; fi
            # #region agent log
            systemctl is-active --quiet native-fb2d || {
                for service in native-fb2d xochitl; do
                    systemctl show "$service" -p ActiveState -p SubState -p Result \
                        -p ExecMainCode -p ExecMainStatus -p NRestarts -p OOMPolicy |
                        awk -v unit="$service" '{print "TRACE_UNIT",unit,$0}'
                done
                journalctl -b -u xochitl -u native-fb2d --no-pager -o cat |
                    awk '/Main process exited|Failed with result|Stopping |Stopped |watchdog|[Oo][Oo][Mm]/ {
                        kind="exit"
                        if (/Stopping |Stopped /) kind="stop"
                        if (/[Oo][Oo][Mm]/) kind="oom"
                        if (/watchdog/) kind="watchdog"
                        print "TRACE_UNIT event", NR, kind
                    }'
                false
            }
            # #endregion
            touch /run/fb2-ready
        fi
        echo NATIVE_READY
        ;;
    stock)
        if test -f /run/systemd/system/native-fb2d.service; then
            systemctl stop native-fb2d
            rm /run/systemd/system/native-fb2d.service
        fi
        rm -f "$override" /run/native-import /run/fb2-ready
        systemctl daemon-reload
        systemctl restart xochitl
        ;;
    *) echo 'Usage: native-guest.sh start|stock' >&2; exit 2 ;;
esac
