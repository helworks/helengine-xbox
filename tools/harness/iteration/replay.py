"""Build, package and replay an edited C# module in the local Xbox harness."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter

import xbox_native as native
sys.path.insert(0,str(native.HERE.parent/'prepare'))
import gameplay

spec = spec_from_file_location('xbox_disc',native.HERE.parent/'disc/package.py')
disc = module_from_spec(spec)
spec.loader.exec_module(disc)


def output(run):
    """Restrict a run to a fresh named child of the verified private lease."""
    if not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}',run):
        raise ValueError('invalid name')
    return Path(os.environ['HELWORKS_SWEET_TEMP'])/run


@contextmanager
def emulator():
    """Share the private WSL display server across requests and tear it down on EOF."""
    root = native.ROOT.resolve()
    lease = Path(os.environ['HELWORKS_SWEET_TEMP']).resolve(strict=True)
    if root.drive.upper()!='C:' or lease.parent!=Path('C:/sweet-temp'):
        raise ValueError('expected local checkout and lease')
    cmd = ['wsl.exe','-d','Ubuntu-24.04','--cd','/mnt/c'+root.as_posix()[2:],
           '--exec','env','HELWORKS_SWEET_TEMP=/mnt/c/sweet-temp/'+lease.name,
           'bash','tools/harness/runtime/run.sh','--','tools/harness/iteration/preview.py']
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        try:
            if proc.stdout.readline().strip()!=b'ready':
                raise RuntimeError('WSL preview unavailable')
            yield proc
        finally:
            proc.stdin.close()
            if proc.wait(timeout=45) and sys.exc_info()[0] is None:
                raise RuntimeError('WSL preview exited with error')


def request(proc,run,index,sha,fresh=False):
    """Match the observation to the exact ISO that was just delivered."""
    proc.stdin.write(json.dumps([run,index,sha,fresh]).encode()+b'\n')
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError('preview failed')
    reply = json.loads(line)
    if reply['iso']!=sha or (fresh and reply['mode']!='cold'):
        raise ValueError('wrong replay')
    return reply


def edit(version,edited):
    """Materialize control edits in C# before invoking the real platform converter."""
    if version not in ('A','B','double','minus','position') and not re.fullmatch('gain-[1-9][0-9]?',version):
        return Path(version)
    base = native.PAIR/'A'/native.MODULE
    source = (base/'HarnessSceneComponent.cs').read_bytes()
    state = (base/'HarnessState.cs').read_bytes()
    if version=='double':
        state = state.replace(b'Tick++;',b'Tick += 2u;')
    if version=='position':
        source = source.replace(b'8 + (int)(result % 288u)',b'24 + (int)(result % 288u)')
    if version=='minus':
        source = source.replace(b'Tick * CodeGain + CodeRevision',b'Tick * CodeGain - CodeRevision')
    gain = int(version[5:]) if version.startswith('gain-') else (5 if version=='B' else 3)
    (edited/'HarnessSceneComponent.cs').write_bytes(source.replace(b'CodeGain = 3u;',f'CodeGain = {gain}u;'.encode()))
    (edited/'HarnessState.cs').write_bytes(state)
    return edited


def measure(run,variants,rapid):
    """Time all delivery steps, including XBE verification, XISO rebuilding and frame readback."""
    dest = output(run)
    dest.mkdir()
    if rapid and not isinstance(variants,list):
        # Streaming arbitrary edits needs symbols for a possible cold fallback.
        rapid = False
    if rapid and any(v not in ('A','B') for v in variants):
        rapid = False
    start = perf_counter()
    seen = {}
    with ExitStack() as resources:
        with ThreadPoolExecutor(max_workers=3) as pool:
            launch = [pool.submit(resources.enter_context(ExitStack()).enter_context,context)
                      for context in (emulator(),gameplay.Compiler(),native.Compiler(rom_only=rapid,incremental=rapid))]
            proc,worker,compiler = [job.result() for job in launch]
        edited = Path(tempfile.mkdtemp(dir=os.environ['HELWORKS_SWEET_TEMP'],prefix='xbox-edit-'))
        setup = perf_counter()-start
        print('setup',round(setup,3),flush=True)
        for index,version in enumerate(variants):
            folder = dest/f'{index:02d}'
            folder.mkdir()
            t0 = perf_counter()
            src = edit(version,edited)
            tree = native.tree(src)
            gain, = gameplay.GAIN.findall((src/'HarnessSceneComponent.cs').read_bytes())
            emitted = worker.build(index,src)
            generated = perf_counter()
            slot = compiler.build(index,emitted)
            executable = folder/native.XBE
            for product in compiler.products:
                shutil.copyfile(slot/product,folder/product)
            linked = perf_counter()
            image = disc.preview(executable,folder)
            sha = native.sha(image)
            ready = perf_counter()
            data = request(proc,run,index,sha,fresh=False)
            done = perf_counter()
            state = data['state']
            if tree!=native.tree(src) or int(gain)!=state['gain']:
                raise ValueError('source changed or wrong gain')
            if src==edited and state['result']!=int(gain)*state['tick']+(-1 if version=='minus' else 1):
                raise ValueError('wrong result')
            if seen.setdefault(tuple(tree.items()),(sha,state))!=(sha,state):
                raise ValueError('unstable replay')
            data.update(version=version if src==edited else src.name,sources=tree,setup_s=setup,
                        codegen_s=generated-t0,edit_to_xbe_s=linked-t0,edit_to_iso_s=ready-t0,
                        edit_to_result_s=done-t0,**compiler.timing)
            (folder/'preview.json').write_text(json.dumps(data,indent=2)+'\n')
            print(index,data['version'],data['mode'],state['result'],state['rgb'][:10],
                  round(ready-t0,3),round(done-t0,3),flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True)
    parser.add_argument('--stdin',action='store_true')
    parser.add_argument('--full-symbols',action='store_true')
    parser.add_argument('variants',nargs='*')
    args = parser.parse_args()
    if args.stdin==bool(args.variants):
        parser.error('provide variants or --stdin')
    measure(args.run,(s.strip() for s in sys.stdin if s.strip()) if args.stdin else args.variants,not args.full_symbols)
