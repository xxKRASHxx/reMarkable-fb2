# Feasibility spike plan

Goal: answer the questions that block D5 (registrar strategy), D6 (sync policy), D7 and D8,
without modifying xochitl.

The current spike runs on the Paper Pro (`ferrari`) instance from
[simulator.md](simulator.md). Paper Pro Move (`chiappa`) does not boot in that
emulator. Record the guest firmware version (`cat /etc/os-release`) for every
result. Wi-Fi, USB networking, cloud, and firmware updates are unavailable, so
S3 and S5 stay out. Paper Pro results for firmware 3.27.1.0 are in
[spike-results.md](spike-results.md).

Back up the xochitl library from the serial console before changing it. The
console logs in as root. The archive stays on the instance disk:

```sh
tar -C /home/root/.local/share/remarkable -czf /tmp/xochitl-backup.tgz xochitl
```

| ID | Question | Experiment | Pass criteria |
| --- | --- | --- | --- |
| S1 | Does xochitl list an entry with an unknown `fileType`? | Copy an EPUB in under a new UUID; set `.content` to `{"fileType":"fb2"}`; restart xochitl; tap it. Watch `journalctl -u xochitl`. | Entry appears. Note icon and what happens on open. |
| S2 | Does an extra `<uuid>.fb2` next to an entry cause problems? | Add `<uuid>.fb2` next to a working EPUB entry; restart; open, close, rename, move to folder. | No errors in logs; entry behaves normally. |
| S3 | What does the sync service do with these files? | Out of the current spike. | — |
| S4 | How are EPUB highlights and position anchored? | Highlight text and read to a page; inspect the entry's sidecar files; swap the EPUB for a restyled but structurally identical one; reopen. | Anchoring format identified; highlights survive a structure-preserving swap. |
| S5 | Where does the USB web interface reject `.fb2`? | Out of the current spike. | — |
| S6 | Can hooks and service talk via `xovi-message-broker`? | Install it; send a message from a minimal extension to a test process. | Round trip works on target firmware. |
| S7 | Can xochitl pick up new entries without a restart? | Add an entry while xochitl runs; check whether it appears (and after which triggers). | Reload mechanism found, or restart confirmed as required. |
| S8 | Can a crash loop be detected reliably? | Inspect systemd restart counters and timing for xochitl. | Signal identified for the firmware guard. |

## Exit

Results from this spike are Paper Pro firmware. Paper Pro Move still has to be
checked on a device.

- S1 pass → strategy B viable for listing; S1 fail → strategy A (or deeper model hook).
- S2 fail → move originals out of the library directory (revisit D7).
- S4 fail → re-conversion always takes the backup path (D9).
- S3 and S5 are deferred. Sync policy (D6) and the upload-hook target stay open.
