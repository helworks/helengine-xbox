"""Pack code-only Xbox previews against the NXDK extract-xiso template."""
import argparse
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from struct import pack_into, unpack_from
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from iteration.xbe import sections

HARNESS = Path(__file__).resolve().parents[4] / "builds/helengine-xbox/xbox/harness"
MODEL = HARNESS / "iteration/disc/model/game.iso"
CONTENT = HARNESS / "pair/A/staged-content"
BOOT = "default.xbe"
BLOCK = 2048
ALIGN = 32 * BLOCK
MAGIC = b"MICROSOFT*XBOX*MEDIA"


def executable(path):
    """Validate little-endian XBE sections and require executable text."""
    data = path.read_bytes()
    sections(data)
    return data


def entries(image):
    """Walk XDVDFS binary trees and check all directory and payload extents."""
    if (len(image) % ALIGN or image[ALIGN:ALIGN+20] != MAGIC
            or image[ALIGN+BLOCK-20:ALIGN+BLOCK] != MAGIC):
        raise ValueError("Invalid XISO signature or alignment")
    if image[16*BLOCK:16*BLOCK+7] != b"\x01CD001\x01":
        raise ValueError("Expected the NXDK ISO volume descriptor")
    for endian, offset in [["<", 80], [">", 84]]:
        if unpack_from(endian+"I", image, 16*BLOCK+offset)[0] * BLOCK != len(image):
            raise ValueError("Invalid XISO volume length")
    folders = [["", *unpack_from("<II", image, ALIGN+20)]]
    seen = set()
    spans = []
    files = {}
    while folders:
        prefix, sector, length = folders.pop()
        base = sector * BLOCK
        if sector in seen or sector < 33 or length < 14 or base + length > len(image):
            raise ValueError("Invalid XISO directory")
        seen.add(sector)
        spans.append(range(base, base+length))
        pending = [0]
        records = set()
        while pending:
            offset = pending.pop()
            if offset in records or offset + 14 > length:
                raise ValueError("Invalid XISO tree")
            records.add(offset)
            pos = base + offset
            left, right, lba, size, mode, n = unpack_from("<HHIIBB", image, pos)
            if not n or offset + 14 + n > length or lba*BLOCK + size > len(image):
                raise ValueError("Invalid XISO record")
            name = image[pos+14:pos+14+n].decode("ascii").lower()
            if name in [".", ".."] or set(name).intersection("/\\\0"):
                raise ValueError("Invalid XISO filename")
            key = prefix + name
            if mode & 16:
                folders.append([key + "/", lba, size])
            else:
                if key in files or (size and lba < 33):
                    raise ValueError("Invalid XISO file " + key)
                area = range(lba*BLOCK, lba*BLOCK+size)
                files[key] = [pos, area]
                if size:
                    spans.append(area)
            pending.extend(index*4 for index in [left, right] if index)
    end = 0
    for area in sorted(spans, key=lambda part: part.start):
        if area.start < end:
            raise ValueError("XISO data overlap")
        end = area.stop
    if BOOT not in files:
        raise ValueError("Missing default.xbe")
    return files


def assets(content):
    """Resolve the complete cooked tree with Xbox case-insensitive names."""
    paths = {}
    for path in content.rglob("*"):
        if path.is_file():
            name = path.relative_to(content).as_posix().lower()
            if name in paths or name == BOOT:
                raise ValueError("Duplicate or reserved name " + name)
            paths[name] = path
    if not any(name.startswith("cooked/scenes/") and name.endswith(".hasset") for name in paths):
        raise ValueError("Missing Xbox scenes")
    return paths


def check(image, content, code=None):
    """Compare every XISO file with its source, optionally including the XBE."""
    files = entries(image)
    paths = assets(content)
    if files.keys() != paths.keys() | {BOOT}:
        raise ValueError("Xbox asset list changed")
    for name, record in files.items():
        if name == BOOT and code is None:
            continue
        expected = code if name == BOOT else paths[name].read_bytes()
        area = record[1]
        if memoryview(image)[area.start:area.stop] != expected:
            raise ValueError("Xbox payload mismatch " + name)
    return files


@lru_cache(maxsize=1)
def template(model, modified, content):
    """Validate and retain one immutable base for a resident editing session."""
    data = model.read_bytes()
    return [data, check(data, content)[BOOT]]


def preview(xbe, folder, *, model=None, content=None):
    """Write game.iso to a new file while preserving all other file locations."""
    model = MODEL if model is None else model
    content = CONTENT if content is None else content
    data, record = template(model, model.stat().st_mtime_ns, content)
    pos, area = record
    code = executable(xbe)
    start = area.start
    capacity = (len(area) + BLOCK - 1) // BLOCK * BLOCK
    result = bytearray(data)
    if len(code) > capacity:
        # Relocate the boot file and update both endian encodings of the disc size.
        result[start:start+capacity] = bytes(capacity)
        start = len(result)
        result.extend(code)
        result.extend(bytes(-len(result) % ALIGN))
        pack_into("<I", result, 16*BLOCK+80, len(result)//BLOCK)
        pack_into(">I", result, 16*BLOCK+84, len(result)//BLOCK)
    else:
        result[start:start+len(code)] = code
        result[start+len(code):start+capacity] = bytes(capacity-len(code))
    pack_into("<II", result, pos+4, start//BLOCK, len(code))
    path = folder / "game.iso"
    with path.open("xb+") as stream:
        stream.write(result)
        stream.seek(start)
        if stream.read(len(code)) != code:
            raise ValueError("Embedded XBE differs from source")
    return path


def verify(image, xbe, *, content=None):
    """Independently verify the disc, returning the executable and image identities."""
    data = image.read_bytes()
    code = executable(xbe)
    files = check(data, CONTENT if content is None else content, code)
    return dict(platform="xbox", files=len(files), imageBytes=len(data), xbeOffset=files[BOOT][1].start,
                imageSha256=sha256(data).hexdigest(), xbeSha256=sha256(code).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xbe", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--model", type=Path, default=MODEL)
    parser.add_argument("--content", type=Path, default=CONTENT)
    args = parser.parse_args()
    output = preview(args.xbe, args.folder, model=args.model, content=args.content)
    print(json.dumps(verify(output, args.xbe, content=args.content)))
