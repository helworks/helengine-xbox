"""Build the isolated RAM probe XBE and its disc from the immutable A kit."""
import io
import tarfile
import json
from pathlib import Path
import re
import shutil
import struct
import sys

from verify import FIELDS, MARKER, expected

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/'iteration'))
sys.path.insert(0, str(HERE.parents[1]))
import xbox_native as native
import xbe
from disc import package

DEST = native.OUTPUT.parent/'tuning/ram'


def probe_image(data, symbols):
    """Remove nxdk's default 64 MiB limit only from this newly linked unsigned probe."""
    sections = xbe.sections(data)
    if any(data[4:0x104]) or struct.unpack_from('<I', data, 0x124)[0] != 5:
        raise ValueError('unexpected cxbe header')
    pos = data.index(MARKER)
    section = sections['.data']
    offset = pos - section['offset']
    if data.count(MARKER) != 1 or not section['flags'] & 1 or not 0 <= offset <= section['size']-64:
        raise ValueError('expected one initialized writable Xbox report')
    va = section['address'] + offset
    addresses = re.findall(r'\s_xbox_ram_report\s+([a-fA-F0-9]+)\s', symbols)
    if [int(a, 16) for a in addresses] != [va]:
        raise ValueError(f'Xbox RAM symbol not confirmed at {va:#x}: {addresses}')
    image = data[:0x124] + b'\x01' + data[0x125:]
    if xbe.sections(image) != sections:
        raise ValueError('section identity changed')
    return image, va


def wrap_entry(slot):
    """Compile the probe with the original main.cpp, replacing only the private entry object."""
    archive = slot/'source.tar'
    with tarfile.open(archive, 'r') as src, tarfile.open(slot/'entry.tar', 'w') as dst:
        if src.getnames().count('session.mk') != 1 or 'src/main.cpp' not in src.getnames():
            raise ValueError('unexpected Xbox source archive')
        for entry in src:
            stream = src.extractfile(entry) if entry.isfile() else None
            if entry.name == 'session.mk':
                rules = stream.read()
                if rules.count(b'build/probe.obj') != 2:
                    raise ValueError('unexpected Xbox probe rules')
                rules = rules.replace(b'build/probe.obj', b'build/src/main.obj')
                entry.size = len(rules)
                stream = io.BytesIO(rules)
            dst.addfile(entry, stream)
    (slot/'entry.tar').replace(archive)


def build():
    """Publish only after independent section, symbol and disc checks."""
    source = native.PAIR/'A/generated-core'
    before = native.tree(source)
    compiler = native.Compiler(rom_only=False, probe=HERE/'probe.cpp')
    wrap_entry(compiler.slot)
    with compiler:
        slot = compiler.build(0, source)
        original = slot/native.XBE
        image, va = probe_image(original.read_bytes(), (slot/native.MAP).read_text(errors='replace'))
        if native.tree(source) != before:
            raise ValueError('generated sources changed during build')
        stage = slot/'probe'
        stage.mkdir()
        boot = stage/native.XBE
        boot.write_bytes(image)
        disc = package.preview(boot, stage)
        info = package.verify(disc, boot)
        info.update(memoryType='cpu', virtualAddress=va, bytes=64, fieldsLE32=FIELDS,
                    marker=MARKER.decode(), expected={str(n): expected(n) for n in (64, 128)},
                    originalXbeSha256=native.sha(original), initFlags=[5, 1],
                    probeSha256=native.sha(HERE/'probe.cpp'), mapSha256=native.sha(slot/native.MAP),
                    kitSha256=native.sha(native.PRESET/'manifest.json'))
        DEST.mkdir(exist_ok=True, parents=True)
        for file in (disc, boot, slot/native.MAP, slot/native.PE):
            shutil.copyfile(file, DEST/file.name)
            if native.sha(DEST/file.name) != native.sha(file):
                raise ValueError(f'copy failed for {file.name}')
        manifest = DEST/'manifest.json'
        manifest.write_text(json.dumps(info, indent=2)+'\n', encoding='utf8')
        print(hex(va), info['imageSha256'], native.sha(manifest))


if __name__ == '__main__':
    build()
