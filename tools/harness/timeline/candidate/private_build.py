"""Docker entry point. Operate only on an extracted, disposable archive."""

import difflib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from build import ARCHIVE
from gate import approve, file_sha, require, sha

COMMIT = 'd1d301c50dc96e7478019b0605a7b956d0dd5779'
STACK = '4fd788f0e593fe9d0cd8af86ef7a59fcd1b2bf4fd58f7ab6a612675cd6ce6389'
HOME = Path('/home/helena')
REPO = HOME/'dev/helworks-emu/emucap'
OUTPUT = Path('/out')


def patch(repo):
    """Check exact bytes, then reproduce the two changes in the PSP precedent."""
    require(repo == REPO and repo.resolve() == REPO and Path('/.dockerenv').is_file(),
            'private Docker extraction only')
    require(subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo).decode().strip()
            == COMMIT, 'server base')
    adapter = repo/'adapters/xemu'
    patches = sorted((adapter/'patches').glob('*.patch'))
    require(len(patches) == 27 and all(p.name.startswith(f'{i:04d}-')
            for i, p in enumerate(patches, 1)) and sha(b''.join(p.read_bytes() for p in patches))
            == STACK and (adapter/'upstream.lock').read_text().count(STACK) == 1, 'wrong adapter')
    contract = repo/'contracts/exceptions.json'
    tests = repo/'src/contracts_tests.rs'
    require(file_sha(contract) == 'e8632c5c4f6ceedc304b3297e45453f6e880f8b83c13ee5c875dad458afa8304'
            and file_sha(tests) == '20b432d9338a9e36437b6d8fbb96c6b6652272f3a9f67e1d4fed14b1053c10a7',
            'wrong contracts')
    source = contract.read_text()
    key = 'xemu.timeline.replay-blocked'
    start = source.index('    {\n      "id": "' + key + '"')
    end = source.index('    },\n', start) + len('    },\n')
    updated = source[:start] + source[end:]
    expected = json.loads(source)
    expected['exceptions'] = [e for e in expected['exceptions'] if e['id'] != key]
    require(json.loads(updated) == expected and 'xemu.state-load.same-generation-only' in updated
            and 'rpcs3.timeline.blocked' in updated, 'unexpected exception changes')
    original = tests.read_text()
    anchor = '        ("ppsspp-rust-ws", "psp"),\n'
    row = '        ("xemu-rust-qmp-gdb", "xbox", "xemu.timeline.replay-blocked"),\n'
    offset = original.index('fn timeline_blocked_adapters()')
    block = original[offset:original.index('\n}', offset)]
    require(block.count(row) == block.count(anchor) == 1, 'test drift')
    changed = block.replace(row, '').replace(anchor, anchor+'        ("xemu-rust-qmp-gdb", "xbox"),\n')
    diff = []
    for path, before, after in ((contract, source, updated),
                                (tests, original, original.replace(block, changed, 1))):
        name = str(path.relative_to(repo))
        diff.extend(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                         'a/'+name, 'b/'+name))
        path.write_text(after)
    (OUTPUT/'candidate.diff').write_text(''.join(diff))


def main():
    pins = approve(Path('/proofs'), *sys.argv[1:])
    require(Path('/.dockerenv').is_file() and os.getuid() == 1000
            and file_sha('/rust.tgz') == ARCHIVE, 'private Docker build only')
    unpack = HOME/'unpack'
    unpack.mkdir()
    subprocess.run(['tar', '-xzf', '/rust.tgz', '-C', unpack], check=True)
    REPO.parent.mkdir(parents=True)
    (unpack/'mcp').rename(REPO)
    (unpack/'target').rename(REPO/'target')
    (unpack/'cargo').rename(HOME/'.cargo')
    tools = HOME/'.rustup/toolchains/stable-x86_64-unknown-linux-gnu'
    tools.mkdir(parents=True)
    for name in ('bin', 'lib'):
        (unpack/name).rename(tools/name)
    os.environ.update(PATH=str(tools/'bin')+':'+os.environ['PATH'], TMPDIR=str(unpack),
                      CARGO_HOME=str(HOME/'.cargo'), CARGO_TARGET_DIR=str(REPO/'target'),
                      GIT_OPTIONAL_LOCKS='0')
    patch(REPO)
    for label, args in [('test', ['test', 'timeline']), ('build', ['build', '--bin', 'emucap-mcp'])]:
        with (OUTPUT/(label+'.log')).open('xb') as log:
            subprocess.run(['cargo', *args, '--release', '--frozen', '-j', '3'], cwd=REPO,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
    require('timeline_blocked_adapters ... ok' in (OUTPUT/'test.log').read_text(), 'missing test')
    binary = OUTPUT/'emucap-mcp'
    shutil.copyfile(REPO/'target/release/emucap-mcp', binary)
    receipt = dict(proofs=pins, base=COMMIT, stack=STACK, archive=ARCHIVE,
                   server=file_sha(binary), diff=file_sha(OUTPUT/'candidate.diff'),
                   tests=file_sha(OUTPUT/'test.log'), build=file_sha(OUTPUT/'build.log'))
    (OUTPUT/'build.json').write_text(json.dumps(receipt, sort_keys=True)+'\n')


if __name__ == '__main__':
    main()
