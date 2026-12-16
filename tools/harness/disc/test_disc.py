"""Round-trip Xbox previews through the SDK in an isolated Sweet Storage lease."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import offline
import package


def exercise(content, xbe, root):
    """Exercise a native image, a larger boot extent, and corrupted data."""
    model = offline.build(content, xbe, root / "model", root)
    code = package.executable(xbe)
    for label in ["same", "larger"]:
        folder = root / label
        folder.mkdir()
        path = folder / package.BOOT
        path.write_bytes(code + (b"" if label == "same" else bytes(package.BLOCK)))
        image = package.preview(path, folder, model=model, content=content)
        result = package.verify(image, path, content=content)
        if label == "same":
            assert image.read_bytes() == model.read_bytes()
        else:
            assert result["xbeOffset"] == model.stat().st_size
        out = folder / "extracted"
        out.mkdir()
        subprocess.run([*offline.DOCKER, "-v", f"{image}:/game.iso:ro", "-v", f"{out}:/out",
                        offline.SDK, "-q", "-d", "/out", "-x", "/game.iso"], check=True)
        assert (out / package.BOOT).read_bytes() == path.read_bytes()
        for asset in package.assets(content).values():
            assert (out / asset.relative_to(content)).read_bytes() == asset.read_bytes()
        with image.open("r+b") as stream:
            stream.seek(result["xbeOffset"])
            stream.write(b"!")
        try:
            package.verify(image, path, content=content)
        except ValueError:
            continue
        raise AssertionError("Accepted a corrupted XBE")


if __name__ == "__main__":
    with TemporaryDirectory(dir=sys.argv[1]) as work:
        root = Path(work)
        if len(sys.argv) == 3:
            # A known XBE can be used before the new scene is staged.
            content = root / "content"
            scene = content / "cooked/scenes/test.hasset"
            scene.parent.mkdir(parents=True)
            scene.write_bytes(b"test scene")
            exercise(content, Path(sys.argv[2]), root)
        else:
            exercise(package.CONTENT, offline.NATIVE / "00/default.xbe", root)
    print("Xbox XISO tests passed")
