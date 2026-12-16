"""Recheck private pilot2 evidence. Physical offsets apply only to this build."""
from hashlib import sha256
from pathlib import Path
import json
import struct
import sys
import zlib


def word(memory, address):
    return struct.unpack_from("<I", memory, address)[0]


def memory(path, digest):
    ram = bytearray()
    with path.open("rb") as f:
        for _ in range(1024):
            size, = struct.unpack("<I", f.read(4))
            stream = zlib.decompressobj()
            block = stream.decompress(f.read(min(size, 131072)), 65537)
            if len(block) != 65536 or not stream.eof or stream.unused_data:
                raise ValueError("bad 64 KiB RAM block")
            ram.extend(block)
        if f.read(1) or sha256(ram).hexdigest() != digest:
            raise ValueError("RAM identity")
    return ram


def diagnose(folder):
    proof = json.loads((folder / "divergence.json").read_bytes())
    expected, actual = proof["expected"], proof["actual"]
    if expected["clock"] != actual["clock"] or actual["frame"] != 759:
        raise ValueError("clock")
    start = memory(folder / "point-010.ramz",
                   "41cc0b3f63e8d55dac31cb93eacebb86cf23d547d9de34ff7bd6ad7a1501a55c")
    previous = word(start, 0x35C14)
    del start
    good = memory(folder / "point-011.ramz", expected["ram"])
    failed = memory(folder / "diverged.ramz", actual["ram"])
    if (actual["regs"]["cpu.esp"] != 0xD003C9B8
            or actual["regs"]["cpu.eip"] != 0x80014406
            or word(failed, 0x3E1978) != 0x8001AEAC
            or word(failed, 0x3E1968) != 0x2CC798):
        raise ValueError("unexpected interrupt stack")
    return {
        "clock": actual["clock"],
        "irqDeltaExpected": word(good, 0x35C14) - previous,
        "irqDeltaObserved": word(failed, 0x35C14) - previous,
        "ohciDoneHead": [word(ram, 0x3899084) for ram in (good, failed)],
        "changedPages": sum(good[i:i + 4096] != failed[i:i + 4096]
                            for i in range(0, len(good), 4096)),
    }


if __name__ == "__main__":
    print(json.dumps(diagnose(Path(sys.argv[1]))))
