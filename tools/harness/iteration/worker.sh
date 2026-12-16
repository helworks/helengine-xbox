#!/bin/sh
set -eu
cd /slot/ram
mkdir tmp
export TMPDIR=$PWD/tmp TEMP=$PWD/tmp TMP=$PWD/tmp
test "$(cat /opt/nxdk/HELENGINE_NXDK_COMMIT)" = "$EXPECTED_COMMIT"
tar xf /slot/source.tar
if [ "$1" = prepare ]; then
    mkdir build
    make -j4 -f fixed.mk fixed V=1 > /slot/fixed.log 2>&1
    exit 0
fi
tar xf /slot/fixed.tar
make -f session.mk warm > /slot/warm.log 2>&1
echo ready
while read -r index; do
    case "$index" in *[!0-9]*|'') exit 2 ;; esac
    cp /slot/edit/*.hpp /slot/edit/*.cpp game/
    make -f session.mk edit V=1 > log 2>&1 || { cp log /slot/; exit 1; }
    python3 -B xbe.py
    files=default.xbe
    if [ "$FULL" = 1 ]; then
        files="default.xbe main.exe main.map"
    fi
    sha256sum $files game/HarnessSceneComponent.hpp game/HarnessSceneComponent.cpp game/HarnessState.hpp game/HarnessState.cpp > hashes &
    task=$!
    cp $files log phases /slot/
    wait "$task"
    cp hashes /slot/
    echo "$index"
done
