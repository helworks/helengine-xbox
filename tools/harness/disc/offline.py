"""Create Xbox code-iteration and Replay templates with the pinned offline SDK."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time
from tempfile import TemporaryDirectory

import package

SDK = "sha256:acdb4a9fae971b5791b2732571fa0df72118301ef1760861e71892d36f80782a"
TOOL = "/opt/nxdk/tools/extract-xiso/build/extract-xiso"
DOCKER = ["docker", "run", "--rm", "--pull=never", "--network=none", "--entrypoint", TOOL]
NATIVE = package.HARNESS / "iteration/native"
PAIR = package.HARNESS / "pair"


def build(content, xbe, folder, lease):
    """Retain an XISO with the unaltered native executable and staged files."""
    code = package.executable(xbe)
    files = package.assets(content)
    with TemporaryDirectory(dir=lease) as work:
        root = Path(work)
        for path in files.values():
            target = root / path.relative_to(content)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        (root / package.BOOT).write_bytes(code)
        folder.mkdir(parents=True)
        subprocess.run([*DOCKER, "-v", f"{root}:/disc:ro", "-v", f"{folder.resolve()}:/out",
                        SDK, "-q", "-m", "-c", "/disc", "/out/game.iso"], check=True)
    image = folder / "game.iso"
    package.verify(image, xbe, content=content)
    return image


def prepare(lease, replay):
    """Use one shared A/B template only when both variants have identical cooked data."""
    if replay:
        return build(PAIR / "Replay/staged-content", NATIVE / "Replay/default.xbe",
                     package.MODEL.parent.with_name("replay"), lease)
    first = package.assets(package.CONTENT)
    second = package.assets(PAIR / "B/staged-content")
    if first.keys() != second.keys() or any(first[k].read_bytes() != second[k].read_bytes() for k in first):
        raise ValueError("Different cooked inputs for A and B")
    return build(package.CONTENT, NATIVE / "00/default.xbe", package.MODEL.parent, lease)


def publish(model, replay):
    """Produce the requested native images and check each against its own variant."""
    content = PAIR / ("Replay" if replay else "A") / "staged-content"
    slots = {"Replay": "Replay"} if replay else {"00": "A", "01": "B"}
    for slot, variant in slots.items():
        folder = NATIVE / slot
        xbe = folder / package.BOOT
        start = time.perf_counter()
        image = package.preview(xbe, folder, model=model, content=content)
        elapsed = time.perf_counter() - start
        result = package.verify(image, xbe, content=PAIR / variant / "staged-content")
        print(json.dumps(dict(variant=variant, previewSeconds=elapsed, **result)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lease", type=Path)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    model = prepare(args.lease.resolve(strict=True), args.replay)
    print(model)
    if args.publish:
        publish(model, args.replay)
