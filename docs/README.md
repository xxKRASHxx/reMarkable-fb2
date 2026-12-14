# remarkable-fb2 — design docs

Native FB2 support for reMarkable tablets: drop FB2, EPUB and PDF files through native
channels and see them side by side on the home screen.

| Document | Purpose |
| --- | --- |
| [design.md](design.md) | High-level system design |
| [decisions.md](decisions.md) | Decision log (what was decided and why) |
| [spike-plan.md](spike-plan.md) | Feasibility experiments that unblock open decisions |

Build, test, run, and package from the repository root with `make`. The targets and the editor tasks that call them are listed in the [root README](../README.md#commands).

Status: **draft**. Several decisions are deferred until the feasibility spike is done.
Statements about xochitl internals are based on community reverse-engineering and must
be verified on the target firmware.
