#!/usr/bin/env bash
set -euo pipefail
umask 077
export LC_ALL=C TZ=UTC GIT_OPTIONAL_LOCKS=0 CARGO_NET_OFFLINE=true
repo=$HOME/dev/helworks-emu/emucap
x=$repo/adapters/xemu/work/xemu
tools=$HOME/.rustup/toolchains/stable-x86_64-unknown-linux-gnu
export CARGO_HOME=$HOME/.cargo CARGO_TARGET_DIR=$repo/target PATH=$tools/bin:$PATH
mkdir -p "$repo" "$tools" "$CARGO_HOME"
cd /inputs
sha256sum --strict --quiet -c /harness/timeline/irq/build/archives.sha256
python3 -B /harness/timeline/irq/build/candidate.py gate
cd /tmp
tar -xzf /inputs/rust.tgz
mv bin lib "$tools/"
mv cargo/registry "$CARGO_HOME/"
mv mcp/.git "$repo/"
cp -a mcp/. "$repo/"
mv target "$repo/"
mkdir -p "$x"
tar -xzf /inputs/sources.tgz -C "$x"
tar -xzf /inputs/cache.tgz
mv ninja "$x/build"
cp -a patched/. "$x/"
(cd "$x" && sha256sum --strict --quiet -c /harness/tuning/build/sources.sha256)
cd "$repo"
test "$(git rev-parse --short HEAD)" = d1d301c
rustc -V | grep '1.99.1'
python3 -B /harness/timeline/irq/build/patch.py
cd "$x/build"
ninja -n qemu-system-i386 > /out/plan.log
wc -l /out/plan.log
ninja -j4 qemu-system-i386 > /out/native.log 2>&1 || { tail -c 2000 /out/native.log; exit 1; }
cd "$repo"
cargo build --frozen --release -j4 --bin emucap-mcp > /out/cargo.log 2>&1 || { tail -c 2000 /out/cargo.log; exit 1; }
python3 -B /harness/timeline/irq/build/finish.py
python3 -B /harness/timeline/irq/build/candidate.py build
