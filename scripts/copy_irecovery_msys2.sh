#!/usr/bin/env bash
# Run inside an MSYS2 UCRT64 shell after:
#   pacman -S --noconfirm mingw-w64-ucrt-x86_64-libirecovery
# Copies irecovery.exe and all of its UCRT64 DLL dependencies into tools/windows.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/tools/windows"
mkdir -p "$OUT"

BIN="/ucrt64/bin"
SEEN=""

copy_deps() {
    local target="$1"
    ldd "$target" 2>/dev/null | awk '/=> \/ucrt64\/bin\// {print $3}' | while read -r dll; do
        [ -f "$dll" ] || continue
        cp -f "$dll" "$OUT/"
    done
}

cp -f "$BIN/irecovery.exe" "$OUT/"
cp -f "$BIN/libirecovery-1.0.dll" "$OUT/"
copy_deps "$BIN/irecovery.exe"
copy_deps "$BIN/libirecovery-1.0.dll"

# Copy transitive dependencies until the set stops growing.
for _ in 1 2 3 4; do
    for dll in "$OUT"/*.dll; do
        [ -f "$dll" ] || continue
        copy_deps "$dll"
    done
done

echo "Bundled irecovery files:"
ls -1 "$OUT" | sort
