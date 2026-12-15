#!/bin/bash
# XOVI smoke: prove + rollback on disposable xovi-smoke.
# Serial via expect/nc (no Python guest helper).
set -euo pipefail

STATE=${REMARKABLE_FB2_STATE:-/var/tmp/remarkable-fb2}
SOCK=$STATE/eink-emulator/machines/xovi-smoke/xovi-smoke.serial.sock
LOG=$STATE/eink-emulator/machines/xovi-smoke/xovi-smoke.serial.log
OUT=$STATE/xovi-smoke
SCR=$OUT/screens
QMP=(python3 "$STATE/eink-emulator/scripts/eink-qmp.py" --machine xovi-smoke)
mkdir -p "$SCR" "$OUT"

if [[ ! -S $SOCK ]]; then
	echo "xovi-smoke is not running (missing serial socket)." >&2
	exit 1
fi

tail800=$(tail -c 800 "$LOG" || true)
if echo "$tail800" | grep -q 'rM>'; then
	echo "leaving U-Boot..."
	printf 'boot\r' | nc -U "$SOCK" >/dev/null || true
fi

echo "waiting for live root prompt..."
ready=0
for _ in $(seq 1 90); do
	# Require the prompt at the end of the log, not a stale earlier match.
	if tail -c 160 "$LOG" | tr -d '\r' | grep -q 'root@remarkable-paper-pro:~# *$'; then
		ready=1
		break
	fi
	sleep 2
done
if [[ $ready -ne 1 ]]; then
	echo "timed out waiting for shell" >&2
	tail -c 1500 "$LOG" >&2 || true
	exit 1
fi
echo READY
sleep 1

rm -f "$OUT/ui-done" "$OUT/expect.log" "$OUT/prove-done"
EXP=$OUT/session.exp

# xochitl's light-sleep timer (~60s) reboots the qemu guest when freeze fails.
# Keep the UI awake with light taps until prove finishes.
(
	while [[ ! -f $OUT/prove-done ]]; do
		"${QMP[@]}" tap --size 1620 2160 810 1100 >/dev/null 2>&1 || true
		sleep 20
	done
) &
keep_pid=$!
trap 'touch "$OUT/prove-done"; kill "$keep_pid" 2>/dev/null || true' EXIT

# Serial session in background: stock → XOVI → wait for UI → poll 60s → rollback
cat > "$EXP" << 'EOF'
set timeout 120
set sock [lindex $argv 0]
set out [lindex $argv 1]
log_user 0

# macOS nc drops the unix serial session between commands; reconnect each time.
proc sh {cmd} {
	global sock
	set tries 0
	while {$tries < 5} {
		incr tries
		if {[catch {spawn nc -U $sock} err]} {
			puts stderr "spawn failed ($tries): $err"
			sleep 2
			continue
		}
		send "\r"
		set ok 0
		expect {
			-re {root@remarkable-paper-pro:~# } { set ok 1 }
			timeout { }
			eof { }
		}
		if {!$ok} {
			catch {close}
			catch {wait}
			sleep 2
			continue
		}
		send -- "$cmd\r"
		expect {
			-re {root@remarkable-paper-pro:~# } {
				set buf $expect_out(buffer)
				regsub -all {\r} $buf "" buf
				catch {close}
				catch {wait}
				return $buf
			}
			timeout {
				catch {close}
				catch {wait}
			}
			eof {
				catch {close}
				catch {wait}
			}
		}
		sleep 2
	}
	puts stderr "failed after retries: $cmd"
	exit 1
}
proc save {path text} {
	set f [open $path w]
	puts -nonewline $f $text
	close $f
}

sh {systemctl mask --runtime sleep.target suspend.target hibernate.target hybrid-sleep.target}

set os [sh {cat /etc/os-release}]
save "$out/os-release.txt" $os
puts $os

set hashes [sh {sha256sum /home/root/xovi/xovi.so /home/root/xovi/extensions.d/fb2-xovi-smoke.so}]
save "$out/hashes.txt" $hashes
puts $hashes

set stock [sh {systemctl show xochitl.service -p MainPID -p NRestarts -p ActiveState -p SubState}]
save "$out/stock-baseline.txt" $stock
puts "STOCK $stock"

sh {mkdir -p /run/systemd/system/xochitl.service.d}
sh {printf '%s\n' '[Service]' 'Environment=LD_PRELOAD=/home/root/xovi/xovi.so' > /run/systemd/system/xochitl.service.d/xovi-smoke.conf}
sh {systemctl daemon-reload}
sh {systemctl restart xochitl.service}
# Remask after restart; keep suspend from racing the smoke window.
sh {systemctl mask --runtime sleep.target suspend.target hibernate.target hybrid-sleep.target}

# First XOVI inject often dies once (NRestarts bumps); wait for a PID that holds.
set show ""
set pid 0
set nr 0
set last 0
set stable 0
for {set i 0} {$i < 40} {incr i} {
	sleep 3
	set show [sh {systemctl show xochitl.service -p MainPID -p NRestarts -p ActiveState -p SubState -p DropInPaths -p Environment}]
	puts "wait$i $show"
	set cur 0
	if {[regexp {ActiveState=active} $show] && [regexp {SubState=running} $show] && [regexp {MainPID=([1-9]\d*)} $show -> cur]} {
		if {$cur == $last} {
			incr stable
		} else {
			set stable 1
			set last $cur
		}
	} else {
		set stable 0
		set last 0
	}
	if {$stable >= 3} {
		set pid $cur
		regexp {NRestarts=(\d+)} $show -> nr
		break
	}
}
save "$out/xovi-show.txt" $show
puts "XOVI $show"
if {$pid == 0} { puts stderr "xochitl never became stable under XOVI"; exit 1 }
if {![regexp {LD_PRELOAD=/home/root/xovi/xovi.so} $show]} { puts stderr "LD_PRELOAD missing"; exit 1 }
if {![regexp {xovi-smoke.conf} $show]} { puts stderr "drop-in missing"; exit 1 }


set marker [sh {journalctl -u xochitl.service -b --no-pager | grep FB2_XOVI_SMOKE | tail -n 10}]
save "$out/xovi-marker.txt" $marker
puts $marker
if {![regexp "FB2_XOVI_SMOKE pid=$pid" $marker]} {
	puts stderr "marker PID mismatch (want $pid)"
	exit 1
}

set maps [sh "grep -E 'xovi\\.so|fb2-xovi-smoke' /proc/$pid/maps || true"]
save "$out/xovi-maps.txt" $maps
puts $maps
if {![regexp {xovi\.so} $maps] || ![regexp {fb2-xovi-smoke} $maps]} {
	puts stderr "missing library mappings"
	exit 1
}

save "$out/xovi-pid.txt" "$pid\n$nr\n"
puts "PROVE_SERIAL_OK pid=$pid nrestarts=$nr"

# Host will tap UI, then we poll for 60s without dropping the session.
puts "WAITING_FOR_UI"
# Block until host writes a go-file
set go "$out/ui-done"
set waited 0
while {![file exists $go] && $waited < 120} {
	sleep 1
	incr waited
}
if {![file exists $go]} { puts stderr "UI step timed out"; exit 1 }
file delete -force $go

puts "watchdog poll 60s"
for {set i 0} {$i < 4} {incr i} {
	sleep 15
	set show2 [sh {systemctl show xochitl.service -p MainPID -p NRestarts -p ActiveState -p SubState}]
	puts "poll$i $show2"
	if {![regexp "MainPID=$pid" $show2]} { puts stderr "PID changed during watchdog"; exit 1 }
	if {![regexp "NRestarts=$nr" $show2]} { puts stderr "NRestarts changed during watchdog"; exit 1 }
	if {![regexp {ActiveState=active} $show2]} { puts stderr "xochitl not active"; exit 1 }
}
save "$out/xovi-after-watchdog.txt" $show2
puts PROVE_OK

# Rollback
sh {rm -f /run/systemd/system/xochitl.service.d/xovi-smoke.conf}
sh {systemctl daemon-reload}
sh {systemctl restart xochitl.service}
sleep 6
sh {systemctl mask --runtime sleep.target suspend.target hibernate.target hybrid-sleep.target}

set rb [sh {systemctl show xochitl.service -p MainPID -p NRestarts -p ActiveState -p SubState -p DropInPaths -p Environment}]
save "$out/rollback-show.txt" $rb
puts "ROLLBACK $rb"
if {![regexp {MainPID=(\d+)} $rb -> rpid]} { puts stderr "no rollback MainPID"; exit 1 }
if {![regexp {ActiveState=active} $rb]} { puts stderr "not active"; exit 1 }
if {[regexp {xovi-smoke.conf} $rb]} { puts stderr "drop-in still present"; exit 1 }
if {[regexp {LD_PRELOAD=/home/root/xovi/xovi.so} $rb]} { puts stderr "LD_PRELOAD still set"; exit 1 }

set rmaps [sh "grep -E 'xovi\\.so|fb2-xovi-smoke' /proc/$rpid/maps || echo none"]
save "$out/rollback-maps.txt" $rmaps
puts $rmaps
if {![regexp {none} $rmaps]} { puts stderr "mappings remain"; exit 1 }

set rmark [sh "journalctl -u xochitl.service -b --no-pager | grep FB2_XOVI_SMOKE | grep pid=$rpid || echo none"]
save "$out/rollback-marker.txt" $rmark
puts $rmark
if {![regexp {none} $rmark]} { puts stderr "fresh marker on stock PID"; exit 1 }

save "$out/rollback-pid.txt" "$rpid\n"
puts ROLLBACK_OK
exit 0
EOF
expect -f "$EXP" "$SOCK" "$OUT" >"$OUT/expect.log" 2>&1 &
expect_pid=$!

# Wait until serial prove is ready for UI (or failed)
for _ in $(seq 1 180); do
	if grep -q 'WAITING_FOR_UI' "$OUT/expect.log" 2>/dev/null; then
		break
	fi
	if ! kill -0 "$expect_pid" 2>/dev/null; then
		echo "expect exited before UI stage" >&2
		cat "$OUT/expect.log" >&2 || true
		exit 1
	fi
	sleep 1
done
if ! grep -q 'WAITING_FOR_UI' "$OUT/expect.log"; then
	echo "timed out waiting for WAITING_FOR_UI" >&2
	kill "$expect_pid" 2>/dev/null || true
	cat "$OUT/expect.log" >&2 || true
	exit 1
fi

PID=$(sed -n '1p' "$OUT/xovi-pid.txt")
echo "UI taps with XOVI pid=$PID"
"${QMP[@]}" tap --size 1620 2160 70 70 >/dev/null
sleep 1
"${QMP[@]}" screendump "$SCR/xovi-menu.png" >/dev/null
"${QMP[@]}" tap --size 1620 2160 180 120 >/dev/null
sleep 1
"${QMP[@]}" screendump "$SCR/xovi-myfiles.png" >/dev/null
"${QMP[@]}" tap --size 1620 2160 900 900 >/dev/null
sleep 1
"${QMP[@]}" screendump "$SCR/xovi-closed.png" >/dev/null
touch "$OUT/ui-done"

# Wait for expect to finish prove+rollback
if ! wait "$expect_pid"; then
	echo "prove/rollback expect failed" >&2
	cat "$OUT/expect.log" >&2 || true
	exit 1
fi
cat "$OUT/expect.log"

"${QMP[@]}" screendump "$SCR/xovi-after-watchdog.png" >/dev/null || true
"${QMP[@]}" tap --size 1620 2160 70 70 >/dev/null
sleep 1
"${QMP[@]}" screendump "$SCR/rollback-menu.png" >/dev/null
"${QMP[@]}" tap --size 1620 2160 180 120 >/dev/null
sleep 1
"${QMP[@]}" screendump "$SCR/rollback-myfiles.png" >/dev/null

touch "$OUT/prove-done"
kill "$keep_pid" 2>/dev/null || true

expect -c "
set timeout 20
spawn nc -U $SOCK
send \"\r\"
expect -re {root@remarkable-paper-pro:~# }
send \"poweroff\r\"
sleep 2
" >/dev/null || true

echo DONE
