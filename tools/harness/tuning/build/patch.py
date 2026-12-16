"""Build two actual incremental patch files for the private 0027 adapter."""
import difflib
import hashlib
from pathlib import Path
import shutil
import subprocess

adapter = Path.cwd() / "adapters/xemu"
tree = adapter / "work/xemu"
patches = adapter / "patches"
harness = Path("/harness")
lock = adapter / "upstream.lock"
previous = "4fd788f0e593fe9d0cd8af86ef7a59fcd1b2bf4fd58f7ab6a612675cd6ce6389"


def stack(count):
    """Hash the concatenated numbered patch stack used by the MCP."""
    ordered = sorted(patches.glob("*.patch"))
    if len(ordered) != count or any(not p.name.startswith(f"{i:04d}-") for i, p in enumerate(ordered, 1)):
        raise ValueError("incomplete patch stack")
    return hashlib.sha256(b"".join(p.read_bytes() for p in ordered)).hexdigest()


def apply_patch(root, path):
    """Apply only to disposable, isolated source trees and reject fuzzy matches."""
    subprocess.run(["patch", "-p1", "-F0", "--batch", "--forward", "-i", path],
                   cwd=root, check=True)


def main():
    """Verify the 0027 baseline and check that the emitted diff recreates every edited file."""
    if stack(27) != previous or lock.read_text().count(previous) != 1:
        raise ValueError("wrong adapter")
    io = patches / "0028-helworks-io.patch"
    shutil.copyfile(harness / "xemu-io.patch", io)
    apply_patch(tree, io)
    names = ["system/vl.c", "hw/xbox/xbox.c", "accel/tcg/icount-common.c",
             "hw/xbox/nv2a/nv2a.c", "hw/xbox/nv2a/ptimer.c", "hw/xbox/nv2a/pgraph/pgraph.c",
             "include/helworks-xbox-clocks.h", "hw/xbox/nv2a/helworks-nv2a.h"]
    check = Path("/tmp/check")
    (check / "include").mkdir(parents=True)
    for name in names:
        if (tree / name).exists():
            (check / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(tree / name, check / name)
    for group in ("ram", "clocks", "trace"):
        subprocess.run(["python3", "-B", harness / "tuning" / group / "apply.py", tree], check=True)
    extra = patches / "0029-helworks-tuning.patch"
    with extra.open("x") as output:
        for name in names:
            original = check / name
            before = original.read_text().splitlines(True) if original.exists() else []
            after = (tree / name).read_text().splitlines(True)
            if before == after:
                raise ValueError(name)
            output.writelines(difflib.unified_diff(before, after, "a/"+name if before else "/dev/null", "b/"+name))
    apply_patch(check, extra)
    for name in names:
        if (check / name).read_bytes() != (tree / name).read_bytes():
            raise ValueError(name)
    lock.write_text(lock.read_text().replace(previous, stack(29)))
    print(stack(29), flush=True)


if __name__ == "__main__":
    main()
