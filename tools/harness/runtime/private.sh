#!/usr/bin/env bash
# Called only inside run.sh's isolated mount and network namespaces.
set -euo pipefail
umask 077
test "$(id -u)" = 0
test "$(readlink /proc/self/ns/mnt)" != "$(readlink /proc/1/ns/mnt)"
test "$(readlink /proc/self/ns/net)" != "$(readlink /proc/1/ns/net)"
test "$(dirname "$HOME")" = "$HELWORKS_SWEET_TEMP"
ip link set lo up
mount -t tmpfs -o size=6144m,mode=0700,nosuid,nodev tmpfs "$HOME"
mkdir -m 700 "$TMPDIR" "$HOME/bin" "$HOME/config" "$HOME/data" "$HOME/cache" "$HOME/run" "$HOME/emu"
mount --bind "$TMPDIR" /tmp
mkdir -m 1777 /tmp/.X11-unix
export XDG_CONFIG_HOME="$HOME/config" XDG_DATA_HOME="$HOME/data" XDG_CACHE_HOME="$HOME/cache"
export XDG_RUNTIME_DIR="$HOME/run" EMUCAP_EMU_HOME="$HOME/emu"
export XAUTHORITY="$HOME/xauth" DISPLAY=:97
dep=$HELWORKS_X_DEPS
loader=$dep/ld-linux-x86-64.so.2
printf '%s\n' '#!/bin/sh' 'd=$HELWORKS_X_DEPS' \
  'exec "$d/ld-linux-x86-64.so.2" --library-path "$d" "$d/xkbcomp" "$@"' >"$HOME/bin/xkbcomp"
chmod 700 "$HOME/bin/xkbcomp"
# Xvfb has an absolute xkbcomp path. Overlay only inside this private namespace.
mount -t overlay overlay -o "ro,lowerdir=$HOME/bin:/usr/bin" /usr/bin
test -x /usr/bin/xkbcomp
touch "$XAUTHORITY"
printf 'add %s MIT-MAGIC-COOKIE-1 %s\n' "$DISPLAY" "$(mcookie)" | xauth -q -f "$XAUTHORITY" source -
base=$HOME/xbox
mkdir -p "$base/fw" "$base/candidate/dist"
while read -r expected rel; do
    if [[ $rel == fw/* || $rel == candidate/* ]]; then
        if [[ $rel == fw/xbox_hdd.qcow2 && -f "$HELWORKS_XBOX_BASE/$rel.gz" ]]; then
            dd if="$HELWORKS_XBOX_BASE/$rel.gz" bs=4M status=none | gzip -dc >"$base/$rel"
        else
            dd if="$HELWORKS_XBOX_BASE/$rel" of="$base/$rel" bs=4M status=none
        fi
    fi
done <"$HELWORKS_XBOX_RUNTIME/runtime.sha256"
chmod 700 "$base"/candidate/emucap-* "$base/candidate/dist/xemu"
if [[ -f "$HELWORKS_XBOX_BASE/deps.tar" ]]; then
    dd if="$HELWORKS_XBOX_BASE/deps.tar" of="$TMPDIR/deps.tar" bs=4M status=none
    echo "e5f562fbc531738ea08f72fd030bb9ac5e24817ebbab708da2077fe8c6b12f35  $TMPDIR/deps.tar" | sha256sum --quiet -c -
    tar xf "$TMPDIR/deps.tar" --no-same-owner -C "$base"
else
    cp -a "$HELWORKS_XBOX_BASE/deps" "$base/"
fi
export HELWORKS_XBOX_BASE="$(realpath -m ../builds/helengine-xbox/xbox/harness/runtime)"
host="$base/candidate"
d="$base/deps/usr/lib/x86_64-linux-gnu"
(cd "$base"; sha256sum --quiet -c "$HELWORKS_XBOX_RUNTIME/runtime.sha256")
export EMUCAP_MCP_BIN="$host/emucap-mcp"
export EMUCAP_XEMU_BIN="$host/dist/xemu"
export EMUCAP_XEMU_BRIDGE_BIN="$host/emucap-xemu-bridge"
export EMUCAP_XEMU_FIRMWARE="$base/fw"
export EMUCAP_REPO_ROOT="$(realpath -e ../reference/emucap)"
export ALSA_CONFIG_PATH=/dev/null
if test -d /dev/snd; then
    mount -t tmpfs -o size=4k,mode=000,nodev,nosuid,noexec tmpfs /dev/snd
fi
for exe in "$EMUCAP_XEMU_BIN" "$EMUCAP_MCP_BIN" "$EMUCAP_XEMU_BRIDGE_BIN"; do
    /lib64/ld-linux-x86-64.so.2 --library-path "$d" --list "$exe" >/dev/null
done
if [[ $1 == --check ]]; then echo "Xbox libraries ready"; exit 0; fi
shift
"$loader" --library-path "$dep" "$dep/Xvfb" "$DISPLAY" -screen 0 2200x1000x24 -nolisten tcp \
    -auth "$XAUTHORITY" -noreset >"$HOME/xvfb.log" 2>&1 &
xp=$!
export HELWORKS_XVFB_PID=$xp
trap 'kill "$xp" 2>/dev/null || true; wait "$xp" 2>/dev/null || true' EXIT
for ((i=0; i<200; i++)); do
    if [[ -S /tmp/.X11-unix/X97 ]]; then break; fi
    kill -0 "$xp" 2>/dev/null || { cat "$HOME/xvfb.log" >&2; exit 1; }
    sleep .05
done
[[ -S /tmp/.X11-unix/X97 ]] && kill -0 "$xp" || { cat "$HOME/xvfb.log" >&2; exit 1; }
LD_LIBRARY_PATH="$d" python3 -B "$@"
