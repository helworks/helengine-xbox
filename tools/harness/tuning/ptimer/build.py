"""Build the isolated PTIMER probe XBE and its disc from the immutable A kit."""
import io
import tarfile
import json
from pathlib import Path
import re
import shutil
import sys

MARKER = b'XBPTIMR!'

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/'iteration'))
sys.path.insert(0, str(HERE.parents[1]))
import xbox_native as native
import xbe
from disc import package

DEST = native.OUTPUT.parent/'tuning/ptimer'


def probe_image(data, symbols):
    """Verify the independent PTIMER report in the freshly linked image."""
    sections = xbe.sections(data)
    pos = data.index(MARKER)
    section = sections['.data']
    offset = pos - section['offset']
    if data.count(MARKER) != 1 or not section['flags'] & 1 or not 0 <= offset <= section['size']-192:
        raise ValueError('expected one initialized writable Xbox report')
    va = section['address'] + offset
    addresses = re.findall(r'\s_xbox_ptimer_report\s+([a-fA-F0-9]+)\s', symbols)
    if [int(a, 16) for a in addresses] != [va]:
        raise ValueError(f'Xbox PTIMER symbol not confirmed at {va:#x}: {addresses}')
    return va


def wrap_entry(slot, early):
    """Compile the probe with the original XboxVideo.cpp, using only private objects."""
    archive = slot/'source.tar'
    with tarfile.open(archive, 'r') as src, tarfile.open(slot/'entry.tar', 'w') as dst:
        if src.getnames().count('session.mk') != 1 or 'src/platform/xbox/XboxVideo.cpp' not in src.getnames():
            raise ValueError('unexpected Xbox source archive')
        for entry in src:
            stream = src.extractfile(entry) if entry.isfile() else None
            if early and entry.name == 'probe.cpp':
                prefix, sep, _ = stream.read().replace(b'\r\n', b'\n').partition(
                    b'#ifndef HELWORKS_PTIMER_TEST\n#define pb_wait_for_vbl()')
                if not sep:
                    raise ValueError('unexpected sampling source')
                code = prefix + (HERE/'entry.cpp').read_bytes()
                stream = io.BytesIO(code)
                entry.size = len(code)
            if entry.name == 'session.mk':
                rules = stream.read()
                if rules.count(b'build/probe.obj') != 2:
                    raise ValueError('unexpected Xbox probe rules')
                rules = rules.replace(b'build/probe.obj', b'build/src/platform/xbox/XboxVideo.obj')
                if early:
                    end = b'-c probe.cpp -o build/src/platform/xbox/XboxVideo.obj'
                    if rules.count(end) != 1:
                        raise ValueError('unexpected private build')
                    rules = rules.replace(end, end + b'\n\t$(CXX) $(NXDK_CXXFLAGS) $(CXXFLAGS)'
                                          b' -Dmain=xbox_game_main -c src/main.cpp -o build/src/main.obj')
                entry.size = len(rules)
                stream = io.BytesIO(rules)
            dst.addfile(entry, stream)
    (slot/'entry.tar').replace(archive)


def build(early=False):
    """Publish only after independent section, symbol and disc checks."""
    source = native.PAIR/'A/generated-core'
    before = native.tree(source)
    compiler = native.Compiler(rom_only=False, probe=HERE/'probe.cpp')
    compiler.cmd[compiler.cmd.index('--cpus=4')] = '--cpus=2'
    video = (native.ROOT/'src/platform/xbox/XboxVideo.cpp').read_text()
    if video.count('    pb_wait_for_vbl();') != 1:
        raise ValueError('unexpected frame entry point')
    wrap_entry(compiler.slot, early)
    dest = DEST/'entry-r2' if early else DEST
    with compiler:
        slot = compiler.build(0, source)
        original = slot/native.XBE
        image = original.read_bytes()
        va = probe_image(image, (slot/native.MAP).read_text(errors='replace'))
        if native.tree(source) != before:
            raise ValueError('generated sources changed during build')
        stage = slot/'probe'
        stage.mkdir()
        boot = stage/native.XBE
        boot.write_bytes(image)
        disc = package.preview(boot, stage)
        info = package.verify(disc, boot)
        info.update(memoryType='cpu', virtualAddress=va, bytes=192, marker=MARKER.decode(),
                    sampleOrdinals=[1,5,9,13], videoSha256=native.sha(native.ROOT/'src/platform/xbox/XboxVideo.cpp'),
                    probeSha256=native.sha(HERE/'probe.cpp'), mapSha256=native.sha(slot/native.MAP),
                    kitSha256=native.sha(native.PRESET/'manifest.json'))
        if early:
            info.update(entrySha256=native.sha(HERE/'entry.cpp'), delayMs=16)
        dest.mkdir(exist_ok=True, parents=True)
        for file in (disc, boot, slot/native.MAP, slot/native.PE):
            shutil.copyfile(file, dest/file.name)
            if native.sha(dest/file.name) != native.sha(file):
                raise ValueError(f'copy failed for {file.name}')
        manifest = dest/'manifest.json'
        manifest.write_text(json.dumps(info, indent=2)+'\n', encoding='utf8')
        print(hex(va), info['imageSha256'], native.sha(manifest))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--entry', action='store_true')
    build(parser.parse_args().entry)
