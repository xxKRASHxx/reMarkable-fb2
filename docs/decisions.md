# Decision log

| # | Topic | Decision | Status |
| --- | --- | --- | --- |
| D1 | Target devices | Paper Pro Move first. Device/firmware-specific hook code isolated. Paper Pro next, rM2 deferred. | Decided (working assumption) |
| D2 | Conversion location | On device, self-contained static AARCH64 FB2→EPUB converter. | Decided |
| D3 | Ingestion | Adapter-based. v1: USB web interface (XOVI hook) and rmfakecloud. | Decided |
| D4 | Official cloud and Send to reMarkable | Deferred; same adapter interface keeps the door open. | Deferred |
| D5 | Library representation | Pluggable registrar: A (plain EPUB) or B (true FB2 entry with open redirect). | Pending spike |
| D6 | Cloud sync of converted books | Configurable policy. Until decided, entries may sync by default. | Deferred |
| D7 | Original FB2 | Kept as `<uuid>.fb2` next to the library entry. | Decided (spike verifies tolerance) |
| D8 | Converter upgrades | Re-convert in place, preserving highlights and position. | Decided |
| D9 | Re-conversion that breaks annotations | Back up old EPUB and annotations outside the library, convert anyway, offer restore. | Decided |
| D10 | User-facing surface | Native only: notices via XOVI, actions in the book's context menu; logs in background. | Decided |
| D11 | Unverified firmware | Try hooks; crash-loop guard and self-check disable them; service continues in degraded mode. | Decided |
| D12 | Where logic runs | Separate background service; thin hooks inside xochitl; local IPC. | Decided (recommended) |
| D13 | Build and dependencies | Cargo workspace for `fb2d` and `converter`. `Cargo.lock` plus crates.io is the bootstrap; no private registry and no Yocto SDK for those binaries. Device builds are static `aarch64-unknown-linux-musl`. Vellum packages them. XOVI hooks stay outside Cargo. | Decided (working assumption) |
| D14 | Dev environment | One image, `Dockerfile`. macOS runs it as an Apple container machine. Other systems run it with Docker Compose. Cargo stays in the image. The command interface is the Makefile; editor tasks call `make`. | Decided (working assumption) |
| D15 | Spike stand-in | eink-emulator on the host, Paper Pro (`ferrari`) firmware 3.27.1.0. Paper Pro Move does not boot there. No Wi-Fi, USB networking, cloud, or firmware updates, so S3 and S5 stay out. The dev image and Makefile do not build or launch it. | Decided (working assumption) |
