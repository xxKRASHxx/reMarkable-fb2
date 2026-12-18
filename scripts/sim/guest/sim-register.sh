#!/bin/bash
# Simulator-only entry point, staged as ~/native/native-register.sh.
set -euo pipefail
cd /home/root/native
test -f .simulator
test -f /run/native-import
# shellcheck source=scripts/native-register.sh
source ./librarian.sh
jq=./jq
resolver=native-folder.jq
prepare "$@"
if [[ $book == "$PWD/SampleEPUB.epub" && -f .reference-only && -f .disposable ]]; then
    state=/run/reference-import
else
    check_job
fi
if [[ $source_hash == 1c8aea240cac775ae71e61ccf6c579730ef73b7898890793fef0d83e0dbb6f39 ]]; then
    title="The Tide Post"
fi
register
