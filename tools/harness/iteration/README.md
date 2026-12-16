# Original Xbox gameplay iteration

This is a development build of the Demo Disc gameplay module. The compiler takes the finalized unity include order and assembles two harness-owned translation units. The generated Core, startup manifest, scene catalog, native platform and shader headers are fixed for the session. The generated Harness component, state and component deserializer recompile on every request.

## Run locally

Use Windows Python 3.11 and the Docker image pinned in toolchain-lock.txt. Reserve a private Sweet Storage directory with request_folder, verify the lease with get_lease and point HELWORKS_SWEET_TEMP, TEMP, TMP and TMPDIR to it. The worker starts with a read-only image, no network and a private tmpfs. It checks the SDK's NXDK commit marker before compiling anything. No SDK installation changes are required.

After the prepare harness has staged the CLI projects under the sibling builds/helengine-xbox/xbox/harness/pair folder, run from the repository root.

~~~powershell
py -3.11 -B tools/harness/iteration/test_xbox_native.py
py -3.11 -B tools/harness/iteration/xbox_native.py --prepare A B
py -3.11 -B tools/harness/iteration/xbox_native.py --prepare Replay
py -3.11 -B tools/harness/iteration/xbox_native.py --managed --rom-only A B C:\path\to\edited\Harness A
~~~

The first prepare command creates iteration/kit, followed by iteration/native/00 and 01. Replay uses a separate startup catalog, kit/Replay and native/Replay. The managed command writes numbered slots under iteration/managed. All directories are reused across invocations. Use --prepare again after changing the immutable SDK identity, source trees, rendering adapter or staged CLI inputs.

The managed worker takes HarnessSceneComponent.cs and HarnessState.cs from the supplied directory. For A and B, it compares all four regenerated C++ products to the independent CLI results. Native mode takes those CLI files directly. Only supported method changes and constants with the original public interface are eligible for iteration.

## Worker API

~~~python
with xbox_native.Compiler(kit=xbox_native.PRESET, rom_only=False) as compiler:
    folder = compiler.build(index, emitted)
    image = folder / xbox_native.XBE
~~~

Pass the directory containing both generated cpp/hpp pairs. The default rom_only=True exports default.xbe alone. Full mode includes the matching main.exe and main.map. Pass REPLAY_KIT for the independent replay scene or probe=Path('probe.cpp') for a separate instrumentation unit. Read the result before the next request reuses the slot. End the session before releasing its private lease.

Use `Compiler(incremental=True)` or `--rom-only --incremental` to skip linker map generation entirely. Use full mode for a new symbol capture. On the local Windows host with a warm Docker session, seven edits cycling through A, B and a C# method body change (two ticks per update) produced the same XBE hashes as the corresponding builds with map generation. Median C# to verified XBE time was 1.35 s with map generation disabled, ranging from 1.28 to 1.97 s. Host contention can affect these timings.

## Build identity

The ROM headers of an unsigned nxdk image contain two wall-clock timestamps. The harness normalizes them to 1704067200, the same timestamp passed to LLD, before calculating the transfer digests. It leaves section payloads intact. Full builds check the PE code address, size and digest against the XBE and require gameplay symbols in the map. The harness uses the prepare project's text renderer adapter inside the private source archive and supplies the general decimal conversion missing from nxdk libc++. No generated source or installed SDK file is edited.

A receipt records the build inputs, executable hashes, section layout and phase measurements. The edit-to-XBE interval includes conversion when selected, code compilation, linking, cxbe, transfer and validation. Session startup, archival, disc packaging and emulator execution are separate costs.

Only use products listed in the current slot's `receipt.json`. Reusing a slot in XBE-only mode leaves earlier symbol files on disk. Repack any previously published ISO after changing the XBE.
