"""Review the captured media settings, loaded XBE bytes and synthetic pacing independently."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from review import audit, receipts
from run import IDENTITY, ISO, xb

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent/'ptimer')]
import ptimer
import test_xemu_io as model
from iteration.xbe import sections

HDD = '01e785a038fc1534c6aea77495cf153624f05617b7997f0b55e5e28e3d1be3b5'
CAPTURES = '271d85a7caeea9e9e07bb64142f8fd1da7fa7f1148f5c98d7a4898ffec3958ab'
ENTRY = 'measurements-96cb3ce0e0099890'
PROFILES = ('stock', 'model', 'dvd', 'hdd')


def read(path):
    return json.loads(path.read_bytes())


def check(condition, why):
    if not condition:
        raise ValueError(why)


def clock(exe, profile, captured):
    """Recreate each recorded IO profile with the patch's own C functions on a test clock."""
    settings = {key:profile[key] for key in (*model.KEYS, 'IO_MODE', 'IO_RUN_ID')}
    env = {k:v for k,v in os.environ.items() if not k.startswith('HELWORKS_')}
    env.update({'HELWORKS_'+key:value for key,value in settings.items()})
    result = subprocess.run([exe], text=True, capture_output=True, env=env, check=True)
    check(result.stderr.startswith(model.PREFIX) and
          json.loads(result.stderr[len(model.PREFIX):]) == captured, 'IO defaults differ from host')
    dvd, sequential, random, seek, after, hdd, write = map(int, result.stdout.split())
    factors = captured['io']

    def ns(key, amount):
        if captured['mode'] == 'host':
            return 0
        rate = factors[key]
        if key != 'dvd_seek':
            rate *= captured[key+'_bps']
        return (amount + rate - 1) // rate

    check(dvd == sequential == after == ns('dvd_read', 2048*10**9), 'DVD sequential')
    check(seek == ns('dvd_seek', captured['dvd_seek_us']*1000) and random == dvd+seek, 'DVD seek')
    check(hdd == ns('hdd_read', 65536*10**9) and write == ns('hdd_write', 65536*10**9), 'HDD')
    return dict(dvd_read_2KiB=dvd, dvd_seek=seek, hdd_read_64KiB=hdd, hdd_write_64KiB=write)


def loaded(folder):
    """Bind the 192 bytes observed before sampling to the mapped .data section on disc."""
    digest = ptimer.media(folder, entry=True)
    image = (folder/'game.iso').read_bytes()
    boot = (folder/'default.xbe').read_bytes()
    start = read(folder/'manifest.json')['xbeOffset']
    check(image[start:start+len(boot)] == boot, 'wrong embedded XBE')
    sec = sections(boot)['.data']
    relative = ptimer.ADDRESS - sec['address']
    check(0 <= relative <= sec['size']-ptimer.SIZE, 'wrong VA')
    offset = start + sec['offset'] + relative
    data = image[offset:offset+ptimer.SIZE]
    check(data.startswith(ptimer.MARKER) and boot.count(ptimer.MARKER) == 1, 'ambiguous marker')
    return digest, data, offset


def trial(folder, iso, seen, initial=None):
    record = read(folder/'trial.json')
    for name in ('host.log','journal.jsonl','mcp.log','nv2a.jsonl'):
        check(xb.digest(folder/name) == record['hashes'][name], 'changed '+name)
    journal = [json.loads(line) for line in (folder/'journal.jsonl').read_bytes().splitlines()]
    launch, = [row['response'] for row in journal if row['method'] == 'launch']
    stop = journal[-1]
    check(stop['method'] == 'stop' and stop['response']['processes']['completed'] and
          stop['response']['stopped'] and stop['response']['launch_id'] == launch['launch_id']
          == record['launch'], 'wrong generation')
    inputs = launch['machine_inputs']
    check(inputs['dvd']['sha256'] == iso == record['iso'] and
          inputs['hdd']['template_sha256'] == HDD, 'wrong media')
    log = folder/'host.log'
    profile = record['profile']
    for key in (record['launch'],profile['IO_RUN_ID'],inputs['hdd']['path']):
        check(key not in seen, 'reused identity or HDD path')
        seen.add(key)
    io, = [json.loads(s[len(model.PREFIX):]) for s in log.read_text().splitlines()
           if s.startswith(model.PREFIX)]
    if initial is not None:
        check(record['host'] == IDENTITY and record['manifest'] == ptimer.ENTRY_MANIFEST and
              receipts(log,profile) == record['clocks'] and io['mode'] == 'host', 'wrong entry profile')
        frame = 0
        memory = []
        for row in journal:
            reply = row['response']
            if row['method'] == 'step':
                check(reply['start_frame'] == frame and reply['count'] == reply['requested'] == 60 and
                      reply['end_frame'] == frame+60 and reply['state'] == 'frozen', 'step mismatch')
                frame += 60
            if row['method'] == 'read_memory':
                check(row['params'] == dict(address=ptimer.ADDRESS, length=ptimer.SIZE,
                                            memory_type='cpu'), 'wrong read')
                memory.append((frame, bytes.fromhex(reply['hex'])))
        raw = bytes.fromhex(record['raw'])
        check(memory == [(480, initial),(540, initial),(600,raw)], 'wrong loaded bytes')
        ptimer.decode(raw, entry=True)
    return profile, io


def verify(root, scratch):
    base = root/'ptimer/entry-r2'
    trials = [root/'trials'/(p+r) for p in PROFILES for r in 'AB']
    probes = [base/ENTRY/(p+r) for p in ('stock','scaled') for r in 'AB']
    hashes = b''.join(sha256((p/'trial.json').read_bytes()).digest() for p in trials+probes)
    check(sha256(hashes).hexdigest() == CAPTURES, 'not the reviewed 12 captures')
    identity = root/'host/identity.json'
    check(xb.digest(identity) == IDENTITY, 'wrong host')
    for name, digest in read(identity)['sha256'].items():
        check(xb.digest(root/'host'/name) == digest, 'changed host file '+name)
    check(xb.digest(model.PATCH) == xb.digest(root/'host/0028-helworks-io.patch'), 'wrong C model')
    scratch = scratch.resolve(strict=True)
    check(scratch.parent == Path('/mnt/c/sweet-temp'), 'expected private WSL Sweet Storage lease')
    exe = scratch/('io-clock-'+uuid.uuid4().hex)
    subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-x','c','-','-o',exe],
                   input=model.code_from_patch(), text=True, check=True, cwd=scratch,
                   env=dict(os.environ, TMPDIR=str(scratch)))
    seen, times, synthetic = set(), {}, {}
    for folder in trials:
        name = folder.name[:-1]
        row = audit(root,name,folder.name[-1])
        check(row['frames'] == 60 and row['virtual_ns'] == 10**9 and row['step_ns'] > 0,
              'incomparable time window')
        profile, io = trial(folder, ISO, seen)
        times.setdefault(name,[]).append(row['step_ns'])
        cost = clock(exe,profile,io)
        check(cost == synthetic.setdefault(name,cost), 'different IO settings across replicas')
    iso, initial, offset = loaded(base)
    for folder in probes:
        profile, io = trial(folder,iso,seen,initial)
        check(clock(exe,profile,io) == synthetic['stock'], 'unexpected host pacing')
    return dict(captures=CAPTURES, step_ns=times, simulated_ns=synthetic,
                xbe=dict(disc_offset=offset, matched_bytes=len(initial), frames=[480,540], runs=4),
                observed_media_throughput=None, observed_hdd_writes=None, ranking_eligible=False)


if __name__ == '__main__':
    print(json.dumps(verify(Path(sys.argv[1]),Path(os.environ['HELWORKS_SWEET_TEMP'])), indent=2))
