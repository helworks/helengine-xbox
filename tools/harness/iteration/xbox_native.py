"""Compile Xbox development XBEs from the staged Demo Disc gameplay module."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import xbe
import subprocess
import sys
import tarfile
import tempfile
from time import perf_counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUTPUT = ROOT.parent/'builds/helengine-xbox/xbox/harness/iteration'
PAIR = OUTPUT.parent/'pair'
PRESET = OUTPUT/'kit'
REPLAY_KIT = PRESET/'Replay'
XBE = 'default.xbe'
PE = 'main.exe'
MAP = 'main.map'
LOCK = ROOT/'toolchain-lock.txt'
RENDERER = 'platform/xbox/XboxRenderManager2D.cpp'
SDK = dict(line.split('=',1) for line in LOCK.read_text().splitlines() if '=' in line)
IMAGE = SDK['LocalImageId']
MODULE = Path('assets/codebase/Harness')
DESERIALIZER = 'GeneratedRuntimeHarnessSceneComponentDeserializer.cpp'
GENERATED = [name+ext for name in ('HarnessSceneComponent','HarnessState') for ext in ('.cpp','.hpp')]


def sha(path):
    """Fingerprint exact binary inputs and outputs without normalizing line endings."""
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tree(folder):
    """Collect source hashes for staging, rejecting links to other trees."""
    result = {}
    for f in sorted(folder.rglob('*')):
        if f.is_symlink():
            raise ValueError(f'linked input {f.name}')
        if f.is_file():
            result[f.relative_to(folder).as_posix()] = sha(f)
    if not result:
        raise ValueError(f'empty input {folder}')
    return result


def slot_dir():
    """Allocate a Docker mount inside the caller's private Sweet lease."""
    base = Path(os.environ['HELWORKS_SWEET_TEMP'])
    if base.parent != Path('C:/sweet-temp') or base.resolve(strict=True) != base:
        raise ValueError('expected a verified Sweet Storage lease')
    folder = Path(tempfile.mkdtemp(dir=base, prefix='nxdk-'))
    (folder/'ram').mkdir()
    (folder/'edit').mkdir()
    return folder


def inventory(core):
    """Read the CLI unity include order as a manifest for two harness-owned units."""
    fixed = []
    game = []
    for line in (core/'helengine_core_unity.cpp').read_text(encoding='utf-8-sig').splitlines():
        if not line.strip() or line.startswith('//'):
            continue
        found = re.fullmatch(r'#include "([a-zA-Z0-9_/-]+\.cpp)"', line)
        if not found or not (core/found[1]).is_file():
            raise ValueError(f'unexpected unity member {line[:100]}')
        file = found[1]
        if file in GENERATED or file == DESERIALIZER:
            game.append(file)
        else:
            fixed.append(file)
    if not fixed or len(set(fixed+game)) != len(fixed+game):
        raise ValueError('empty or duplicate unity entries')
    if set(game) != {DESERIALIZER, 'HarnessSceneComponent.cpp', 'HarnessState.cpp'}:
        raise ValueError('incomplete Harness module')
    return {'engine.cpp': fixed, 'gameplay.cpp': game}


def inputs(variant='A'):
    """Capture every platform and C++ input used to create the object kit."""
    core = PAIR/variant/'generated-core'
    return dict(core=tree(core), units=inventory(core), src=tree(ROOT/'src'),
                text_patch=sha(HERE.parent/'prepare/render_text.py'),
                content=tree(PAIR/variant/'staged-content'), image=IMAGE, sdk=sha(LOCK),
                decimal=sha(HERE/'decimal.hpp'), variant=variant,
                make=sha(ROOT/'Makefile'), rules=sha(HERE/'fixed.mk'))


def stage(folder, probe=None, variant="A", *, incremental=False):
    """Archive unmodified generated files alongside independent include-only units."""
    fixed = inputs(variant)
    core = PAIR/variant/'generated-core'
    with tarfile.open(folder/'source.tar', 'w') as archive:
        sys.path.insert(0,str(HERE.parent/'prepare'))
        from render_text import patch
        archive.add(ROOT/'Makefile', 'Makefile')
        for name in fixed['src']:
            if name != RENDERER:
                archive.add(ROOT/'src'/name, 'src/'+name)
        data = patch((ROOT/'src'/RENDERER).read_bytes())
        entry = tarfile.TarInfo('src/'+RENDERER)
        entry.size = len(data)
        archive.addfile(entry, io.BytesIO(data))
        for name in ['fixed.mk','prefix.hpp','xbe.py','decimal.hpp']:
            archive.add(HERE/name, name)
        archive.add(HERE/'session.mk', 'full.mk' if incremental else 'session.mk')
        if incremental:
            archive.add(HERE/'incremental.mk', 'session.mk')
        if probe:
            archive.add(probe, 'probe.cpp')
        archive.add(PAIR/variant/'staged-content','content')
        archive.add(core, 'generated')
        archive.add(core/DESERIALIZER, 'game/'+DESERIALIZER)
        for name, sources in fixed['units'].items():
            prefix = 'game/' if name == 'gameplay.cpp' else 'generated/'
            data = ''.join(f'#include "{prefix}{file}"\n' for file in sources).encode()
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    if fixed != inputs(variant):
        raise RuntimeError('source changed while staging')
    return fixed


def command(folder, mode, full=False):
    """Run only the pinned local nxdk image with private tmpfs and no network."""
    (folder/'worker.sh').write_bytes((HERE/'worker.sh').read_bytes().replace(b'\r\n', b'\n'))
    return ['docker','run','-i','--rm','--read-only','--network=none','--pull=never','--cpus=4','--memory=4g',
            '-v', f'{folder}:/slot','--tmpfs','/slot/ram:rw,exec,size=1g',
            '-e', f'FULL={int(full)}','-e', f'EXPECTED_COMMIT={SDK["NxdkCommit"]}',
            '-e', f'NXDK_DIR={SDK["NxdkDirInImage"]}',
            '--entrypoint','/bin/sh', IMAGE, '/slot/worker.sh', mode]


def tail(file):
    """Limit native failure details emitted to the caller."""
    if not file.exists():
        return 'missing worker log'
    return file.read_bytes()[-1900:].decode(errors='replace')


def prepare(kit=PRESET):
    """Build the platform, shaders, catalog, startup manifest and engine."""
    variant = 'Replay' if kit == REPLAY_KIT else 'A'
    start = perf_counter()
    folder = slot_dir()
    snapshot = stage(folder, variant=variant)
    print('Building fixed objects in', folder, flush=True)
    result = subprocess.run(command(folder,'prepare'), stdin=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError(tail(folder/'fixed.log'))
    if inputs(variant) != snapshot:
        raise RuntimeError('Xbox inputs changed during compilation')
    with tarfile.open(folder/'fixed.tar') as archive:
        objects = archive.extractfile('build/objects.txt').read().decode().splitlines()
        if 'build/generated_core_unity.obj' not in objects or len(objects) != len(set(objects)):
            raise ValueError('expected unique objects including the generated engine')
        if any(not archive.getmember(obj).size for obj in objects):
            raise ValueError('empty object')
    kit.mkdir(parents=True,exist_ok=True)
    for name in ['fixed.log','fixed.tar']:
        shutil.copyfile(folder/name, kit/name)
    report = dict(inputs=snapshot, objects=objects, setup_s=perf_counter()-start,
                  sha256=sha(kit/'fixed.tar'))
    (kit/'manifest.json').write_text(json.dumps(report, indent=2)+'\n')
    print('Built', len(objects), 'objects in', round(report['setup_s'],3), 's', flush=True)


class Compiler:
    """Hold one isolated nxdk worker across gameplay builds."""

    def __init__(self, kit=PRESET, *, rom_only=True, probe=None, incremental=False):
        """Validate the pinned engine archive and optional separate instrumentation TU."""
        if incremental and not rom_only:
            raise ValueError('incremental link omits the symbol map and requires rom_only')
        self.slot = slot_dir()
        self.rom_only = rom_only
        self.products = [XBE] if rom_only else [XBE, PE, MAP]
        snapshot = stage(self.slot, probe, 'Replay' if kit == REPLAY_KIT else 'A',
                         incremental=incremental)
        meta = json.loads((kit/'manifest.json').read_bytes())
        if snapshot != meta['inputs']:
            raise ValueError('Xbox kit changed, rebuild it')
        shutil.copyfile(kit/'fixed.tar', self.slot/'fixed.tar')
        if sha(self.slot/'fixed.tar') != meta['sha256']:
            raise ValueError('corrupt Xbox kit')
        self.cmd = command(self.slot, 'session', not rom_only)

    def __enter__(self):
        """Start the container and wait until the invariant templates are ready."""
        self.worker = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        if self.worker.stdout.readline().strip() != b'ready':
            self.close()
            raise RuntimeError(tail(self.slot/'warm.log'))
        return self

    def close(self):
        """Signal end of input and wait for the automatic Docker teardown."""
        self.worker.stdin.close()
        self.worker.wait(timeout=30)
        self.worker.stdout.close()

    def __exit__(self, *exc):
        """Release the resident process on normal completion or failure."""
        self.close()

    def build(self,index,emitted):
        """Submit four immutable generated files and return the reusable result slot."""
        start = perf_counter()
        if type(index) is not int or index < 0:
            raise ValueError('invalid edit number')
        for name in GENERATED:
            shutil.copyfile(emitted/name,self.slot/'edit'/name)
        request = f'{index}\n'.encode()
        self.worker.stdin.write(request)
        self.worker.stdin.flush()
        if self.worker.stdout.readline() != request:
            raise RuntimeError(tail(self.slot/'log'))
        hashes = {'game/'+name:sha(emitted/name) for name in GENERATED}
        for name in self.products:
            hashes[name] = sha(self.slot/name)
        received = {}
        for line in (self.slot/'hashes').read_text().splitlines():
            digest, name = line.split()
            received[name] = digest
        if hashes != received:
            raise ValueError('Xbox transfer digest mismatch')
        self.layout = xbe.sections((self.slot/XBE).read_bytes())
        if not self.rom_only:
            xbe.verify_pe((self.slot/PE).read_bytes(),self.layout)
            symbols = (self.slot/MAP).read_bytes()
            if not all(name in symbols for name in (b'HarnessSceneComponent', b'HarnessState')):
                raise ValueError('missing gameplay symbols')
        before, compiled, linked, done = map(float,(self.slot/'phases').read_text().split())
        self.timing = dict(compile_s=compiled-before, link_s=linked-compiled,
                           pack_s=done-linked, native_s=perf_counter()-start)
        return self.slot


def require_pair():
    """Reject a B project with any native changes outside gameplay."""
    a,b = [tree(PAIR/v/'generated-core') for v in 'AB']
    if tree(PAIR/'A/staged-content') != tree(PAIR/'B/staged-content'):
        raise ValueError('staged Xbox content differs between variants')
    ignored = {*GENERATED, 'cpp-conversion-report.json','generated_windows_handoff.cmake'}
    changed = {name for name in a.keys() | b.keys() if a.get(name) != b.get(name)}
    if changed - ignored:
        raise ValueError('unexpected native difference '+str(sorted(changed-ignored))[:300])


def run(args):
    """Compile a sequence in one session and retain evidence outside the repository."""
    from contextlib import nullcontext
    replay = args.variants == ['Replay']
    if 'Replay' in args.variants and (not replay or args.managed):
        raise ValueError('Replay must run alone with its own manifest')
    kit = REPLAY_KIT if replay else PRESET
    start = perf_counter()
    dest = OUTPUT/('managed' if args.managed else 'native')
    dest.mkdir(parents=True, exist_ok=True)
    converter = nullcontext()
    if args.managed:
        sys.path.insert(0,str(HERE.parent/'prepare'))
        import gameplay
        converter = gameplay.Compiler()
    if 'B' in args.variants:
        require_pair()
    session = {name:sha(HERE/name) for name in ['prefix.hpp','xbe.py','session.mk','worker.sh']}
    if args.incremental:
        session['incremental.mk'] = sha(HERE/'incremental.mk')
    with Compiler(kit,rom_only=args.rom_only,incremental=args.incremental) as native, converter as worker:
        setup = perf_counter()-start
        seen = {}
        for index,variant in enumerate(args.variants):
            known = variant in ('A','B','Replay')
            if not known and not worker:
                raise ValueError('C# source directories require --managed')
            source = PAIR/variant/MODULE if known else Path(variant)
            before = tree(source)
            begin = perf_counter()
            emitted = worker.build(index,source) if worker else PAIR/variant/'generated-core'
            if worker and known:
                gameplay.check_reference(emitted,variant)
            generated = perf_counter()
            result = native.build(index,emitted)
            ready = perf_counter()
            digest = sha(result/XBE)
            signature = json.dumps(before, sort_keys=True)
            if before != tree(source) or seen.setdefault(signature,digest) != digest:
                raise RuntimeError('unstable input or XBE')
            folder = dest/('Replay' if replay else f'{index:02d}')
            folder.mkdir(exist_ok=True)
            for name in [*native.products,'log']:
                shutil.copyfile(result/name,folder/name)
            if not known:
                for name in ['HarnessSceneComponent.cs','HarnessState.cs']:
                    shutil.copyfile(source/name,folder/name)
                    if sha(folder/name) != before[name]:
                        raise ValueError('edit changed during retention')
            info = dict(variant=variant if known else source.name, xbe_sha256=digest,
                        setup_s=setup, codegen_s=generated-begin if worker else None,
                        edit_to_xbe_s=ready-begin, **native.timing)
            print(json.dumps(info),flush=True)
            info.update(inputs=before, generated={name:sha(emitted/name) for name in GENERATED},
                        session=session, kit=sha(kit/'manifest.json'), layout=native.layout,
                        managed=args.managed, products={name:sha(folder/name) for name in native.products})
            (folder/'receipt.json').write_text(json.dumps(info,indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare',action='store_true',help='build a new kit using CLI A')
    parser.add_argument('--rom-only',action='store_true',help='export only the XBE for each edit')
    parser.add_argument('--incremental',action='store_true',help='skip symbol map generation with --rom-only')
    parser.add_argument('--managed',action='store_true',help='start from C# in a resident converter')
    parser.add_argument('variants',nargs='*',help='A, B, Replay or an edited Harness directory')
    options = parser.parse_args()
    if options.prepare:
        prepare(REPLAY_KIT if options.variants == ['Replay'] else PRESET)
    if options.variants:
        run(options)
    elif not options.prepare:
        parser.error('provide --prepare or one or more variants')
