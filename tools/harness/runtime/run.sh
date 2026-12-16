#!/usr/bin/env bash
# Private xemu environment for Demo Disc. No desktop, real audio or network.
set -euo pipefail
umask 077
here=$(dirname "$(realpath -e "$0")")
test "$PWD" = "$(realpath -e "$here/../../..")"
lease=${HELWORKS_SWEET_TEMP:?set the verified Sweet Storage path}
test "$(dirname "$lease")" = /mnt/c/sweet-temp
test "$(realpath -e "$lease")" = "$lease"
if test -d "$lease/xbox"; then
    base=$(realpath -e "$lease/xbox")
else
    base=$(realpath -e ../builds/helengine-xbox/xbox/harness/runtime)
fi
dep=$(realpath -e ../builds/helengine-n64/code-runtime-20261216/deps)
case "${1:-}" in
    --check) test "$#" = 1 ;;
    --) test -f "$2" ;;
    *) exit 2 ;;
esac
(cd "$dep"; sha256sum --quiet -c "$here/display.sha256")
home=$(mktemp -d "$lease/xbox.XXXXXXXX")
trap 'rmdir "$home"' EXIT
unshare --user --map-root-user --mount --net --propagation private env -i \
    PATH=/usr/sbin:/usr/bin:/bin HOME="$home" TMPDIR="$home/tmp" HELWORKS_SWEET_TEMP="$lease" \
    HELWORKS_XBOX_BASE="$base" HELWORKS_X_DEPS="$dep" HELWORKS_XBOX_RUNTIME="$here" \
    QEMU_AUDIO_DRV=none SDL_AUDIODRIVER=dummy SDL_VIDEODRIVER=x11 LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=0 TZ=UTC \
    PYTHONDONTWRITEBYTECODE=1 LANG=C.UTF-8 bash "$here/private.sh" "$@"
