"""Build one replay-checked IRQ patch for the private 0027 adapter."""
import difflib
import hashlib
import os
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
    names = ["hw/pci/pci.c", "hw/xbox/nv2a/nv2a.c"]
    check = Path("/tmp/check")
    for name in names:
        (check / name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(tree / name, check / name)
    script = "diagnostic.py" if os.environ.get("IRQ_REVISION")=="1" else "apply.py"
    subprocess.run(["python3","-B",harness/"timeline/irq"/script,tree],check=True)
    extra = patches/"0028-helworks-irq.patch"
    with extra.open("x") as output:
        for name in names:
            before = (check/name).read_text().splitlines(True)
            after = (tree/name).read_text().splitlines(True)
            if before!=after:
                output.writelines(difflib.unified_diff(before,after,"a/"+name,"b/"+name))
    if not extra.stat().st_size:
        raise ValueError("empty IRQ patch")
    apply_patch(check,extra)
    for name in names:
        if (check/name).read_bytes()!=(tree/name).read_bytes():
            raise ValueError(name)
    lock.write_text(lock.read_text().replace(previous,stack(28)))
    print(stack(28),flush=True)


if __name__=="__main__":
    main()
