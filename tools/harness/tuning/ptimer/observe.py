"""Run paired cold PTIMER probes only inside runtime/run.sh's private environment."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import sys

from ptimer import ADDRESS, MARKER, SIZE, MANIFEST, ENTRY_MANIFEST, check, compare, decode, media

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'trials'))
from run import IDENTITY, stage, xb
from review import receipts


def observe(folder, expected, out, name, gpu, limit):
    local = Path.home()/name
    config = dict(XBOX_CPU='100', XBOX_GPU=str(gpu), XBOX_RAM='64', IO_MODE='host',
                  IO_RUN_ID=secrets.token_hex(16), DVD_READ='1', DVD_SEEK='1',
                  HDD_READ='1', HDD_WRITE='1', XBOX_TRACE=str(local/'nv2a.jsonl'))
    env = {'HELWORKS_'+k:v for k,v in config.items()}
    old = set(Path('/tmp').glob('emu-*'))
    raw = b''
    with xb.cold(folder/'game.iso', expected, local, tuned=True, env_overrides=env) as guest:
        actual = Path(f'/proc/{guest.pid}/environ').read_bytes().split(b'\0')
        check(all(f'{k}={v}'.encode() in actual for k,v in env.items()), 'wrong xemu environment')
        guest.input([])
        while guest.frame < limit:
            guest.step(min(60, limit - guest.frame))
            guest.status()
            if guest.frame < 480:
                continue
            try:
                raw = guest.read(ADDRESS, SIZE)
            except ValueError as exc:
                if 'GDB memory read failed: E14' not in str(exc) or guest.frame == limit:
                    raise
                continue
            if raw.startswith(MARKER) and int.from_bytes(raw[8:12], 'little') >= 2:
                break
    workspace, = set(Path('/tmp').glob('emu-*')) - old
    check(workspace.resolve() == workspace and workspace.parent == Path('/tmp'), 'unsafe workspace')
    log, = workspace.rglob('xemu.log')
    shutil.copyfile(log, local/'host.log')
    journal = [json.loads(line) for line in (local/'journal.jsonl').read_bytes().splitlines()]
    last = journal[-1]
    check(last['method'] == 'stop' and last['response']['stopped'] and
          last['response']['processes']['completed'], 'shutdown missing')
    dest = out/name
    dest.mkdir()
    for filename in ('journal.jsonl','host.log','mcp.log','nv2a.jsonl'):
        shutil.copyfile(local/filename, dest/filename)
    shutil.rmtree(workspace)
    clocks = receipts(dest/'host.log', config)
    entry = folder.name == 'entry-r2'
    check(any(r['method'] == 'read_memory' and r['response'].get('hex') == raw.hex()
              and r['params'] == dict(memory_type='cpu', address=ADDRESS, length=SIZE)
              for r in journal), 'missing journal readback')
    result = dict(launch=guest.generation, frames=guest.frame, host=IDENTITY, iso=expected,
                  manifest=ENTRY_MANIFEST if entry else MANIFEST, profile=config, clocks=clocks, raw=raw.hex(),
                  hashes={p.name:xb.digest(p) for p in dest.iterdir()}, ranking_eligible=False)
    (dest/'trial.json').write_bytes(xb.encode(result)+b'\n')
    measured = decode(raw, entry)
    check(clocks['ptimer'] > 0, 'missing host PTIMER reads')
    print(name, guest.frame, measured['timerHz'], flush=True)
    return guest.generation, measured


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--entry', action='store_true')
    parser.add_argument('--gpu', type=int, default=8000)
    parser.add_argument('--limit', type=int, default=1200)
    parser.add_argument('--repeat', choices=('A','AB'), default='AB')
    args = parser.parse_args()
    check(100 < args.gpu <= 8000 and 480 <= args.limit <= 3000, 'bad PTIMER profile')
    root = Path(os.environ['HELWORKS_XBOX_BASE']).parent/'tuning'
    stage(root)
    folder = root/'ptimer'
    if args.entry:
        folder = folder/'entry-r2'
    expected = media(folder, args.entry)
    out = folder/('measurements-'+secrets.token_hex(8))
    out.mkdir()
    print(out, flush=True)
    pairs = {}
    launches = set()
    for rep in args.repeat:
        first, base = observe(folder, expected, out, 'stock'+rep, 100, args.limit)
        second, fast = observe(folder, expected, out, 'scaled'+rep, args.gpu, args.limit)
        launches.update((first, second))
        pairs[rep] = dict(stock=base, scaled=fast, ratio=compare(base, fast, args.gpu))
    check(len(launches) == 2*len(pairs), 'reused launch')
    (out/'summary.json').write_bytes(xb.encode(dict(gpu=args.gpu, pairs=pairs))+b'\n')


if __name__ == '__main__':
    main()
