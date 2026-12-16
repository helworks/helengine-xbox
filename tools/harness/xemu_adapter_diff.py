"""Emit a patch for an isolated emucap tree. Does not write to that tree."""
import difflib
import hashlib
from pathlib import Path
import re
import sys

XEMU = b'XEMU_COMMIT=fc24584ce88f0915ad7f04775bb7712c2e3f49ee'
EXTRA = 'helworks-io.patch'


def diff(adapter):
    patch = Path(__file__).with_name('xemu-io.patch').read_bytes()
    build = (adapter / 'build.sh').read_bytes()
    lock = (adapter / 'upstream.lock').read_bytes()
    if XEMU not in lock.splitlines() or any(b'\r' in b or not b.endswith(b'\n')
                                           for b in (patch, build, lock)):
        raise ValueError('expected the pinned xemu commit and LF files')
    section, = re.findall(rb'^PATCHES=\(\n(.*?)^\)\n', build, re.M | re.S)
    stack = hashlib.sha256()
    for line in section.splitlines():
        entry = re.fullmatch(rb'  "\$HERE/patches/([a-zA-Z0-9._-]+\.patch)"', line)
        if not entry:
            raise ValueError('unexpected patch list')
        stack.update((adapter / 'patches' / entry[1].decode('ascii')).read_bytes())
    if b'0026-drain-ide-block-io-under-icount.patch' not in section or EXTRA.encode() in section:
        raise ValueError('missing icount drain or already installed')
    old = b'XEMU_PATCHSET_SHA256=' + stack.hexdigest().encode()
    if lock.splitlines().count(old) != 1 or (adapter / 'patches' / EXTRA).exists():
        raise ValueError('unexpected stack digest or existing harness patch')
    stack.update(patch)
    new = b'XEMU_PATCHSET_SHA256=' + stack.hexdigest().encode()
    changed = build.replace(section, section + b'  "$HERE/patches/helworks-io.patch"\n', 1)
    for name, before, after in [('build.sh', build, changed), ('upstream.lock', lock, lock.replace(old, new)),
                                ('patches/' + EXTRA, b'', patch)]:
        path = 'adapters/xemu/' + name
        yield 'diff --git a/' + path + ' b/' + path + '\n'
        if not before:
            yield 'new file mode 100644\n'
        yield from difflib.unified_diff(before.decode().splitlines(True), after.decode().splitlines(True),
                                        'a/' + path if before else '/dev/null', 'b/' + path)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: xemu_adapter_diff.py /path/to/emucap')
    sys.stdout.buffer.write(''.join(diff(Path(sys.argv[1]) / 'adapters/xemu')).encode())
