"""Private SaveLoad compatibility pilot. Use native.py IRQ arguments, without --full.

Record only through runtime/run.sh into a fresh private directory. Review uses the
same arguments except for mode and never installs or runs either binary. Keep both
journals, compressed memory and state files private. No publication or receipt.
"""
from functools import partial
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'candidate'))
import native as n
from audit import BASE, wsl
from gate import require
from model import REGS, encode
from record import physical
from snapshot import fields, transfer, validate_pair

ERROR = 'emulator error [bad_state]: Xbox state belongs to a different managed generation'


def boot(g, cfg):
    s = g.status()
    n.supported(s)
    n.frozen(s, g.generation, 0)
    r = s['runtime_instance']
    start = s['launch_start']
    require(r['start_frozen'] and start['controlled'] and start['boundary']=='pre_first_instruction'
            and start['real_time_clock']['fixed'] and start['eeprom']['pinned'], 'cold boot')
    fields(r, emulator_pid=g.pid)
    fields(s['emulator_identity'], build=s['emulator_build'])
    fields(s['emulator_identity']['host_build'], binary_sha256=cfg['irq']['binary_sha256'],
           patchset_sha256=cfg['build']['stack'])
    require('xemu.state-load.same-generation-only' in s['contracts']['active_exceptions'],
            'missing generation restriction')
    # DVD is bound by Guest's mounted hash and JournalGuest.verify_boot on launch.
    # The status machine_inputs only lists the four non-DVD devices.
    return dict(launch=g.generation, pid=g.pid, build=r['build'], content=r['content'],
                bridge=s['emulator_build'], machine=s['machine_inputs'],
                host=cfg['irq']['binary_sha256'], iso=cfg['iso'], size=cfg['size'])


def boundary(g, identity):
    s = g.status()
    fields(s['runtime_instance'], emulator_pid=identity['pid'], content=identity['content'],
           launch_id=identity['launch'], build=identity['build'])
    fields(s, machine_inputs=identity['machine'], emulator_build=identity['bridge'])
    fields(s['emulator_identity'], build=identity['bridge'])
    n.frozen(s, g.generation, g.frame)
    return s


def repeat(g, checkpoint, inspect):
    """Two ordinary returns, then exact checkpoint loads back to back without a step."""
    origin = g.frame
    start = inspect([])
    saved = checkpoint(start, None)
    require(encode(inspect([])) == encode(start), 'save mutated source')
    baseline = []
    middle = None
    for attempt in range(4):
        if attempt == 3:
            require(checkpoint(baseline[1], middle) == middle, 'changed second pair')
            require(g.frame == origin+24 and encode(inspect([])) == encode(baseline[1]),
                    'intermediate restore mismatch')
            # No input or step between these two loads. Frozen reads only.
        if attempt:
            require(checkpoint(start, saved) == saved, 'changed pair')
            require(g.frame == origin and encode(inspect([])) == encode(start), 'restore mismatch')
        for i, command in enumerate(n.schedule(origin, 'record')[:4]):
            keys = command['buttons']
            require(g.frame == command['at'] and g.input(keys) == n.controls(keys)[0], 'input')
            g.step(command['until'] - g.frame)
            point = inspect(keys)
            if attempt:
                require(encode(point) == encode(baseline[i]), 'continuation mismatch')
            else:
                baseline.append(point)
                if i == 1:
                    require(g.frame == origin+24 and keys == [], 'second checkpoint boundary')
                    middle = checkpoint(point, None)
                    require(middle['node']==saved['node'] and middle['tag']!=saved['tag'],
                            'snapshot alias')
                    require(encode(inspect([])) == encode(point), 'second save mutated source')
        require(point['ram'] != start['ram'] and point['scene']['tick'] > start['scene']['tick'],
                'no guest progress')
    return saved, middle


def record_a(g, folder, cfg, code, reference, review):
    identity = boot(g, cfg)
    trace, hits = n.Trace(), []
    w = n.witness.Witness(g, trace, partial(n.observe, hits))
    g.step(cfg['arm'])
    w.arm('scene', *code)
    while g.frame < cfg['origin']:
        hit = w.step()
        require(hit == (g.frame == cfg['firstFrame']+1), 'scene entry')
    w.close()
    component, = hits

    def inspect(keys):
        s = boundary(g, identity)
        name = f'sample-{len(trace.rows):03d}'
        point, epoch = n.sample(g, w, component, folder, name, keys, review, False)
        require(encode(point) == encode(reference[g.frame-cfg['origin']]), 'Replay mismatch '+name)
        point['apu'] = s['apu_continuation']
        trace.rows.append(dict(name=name, point=point, epoch=epoch))
        return point

    def checkpoint(point, saved):
        path = folder/('origin.state' if point['frame']==cfg['origin'] else 'middle.state')
        pair = transfer(g, point['frame'], path, wsl(path), identity, point, saved)
        trace.rows.append(dict(method='save' if saved is None else 'load', frame=g.frame, pair=pair))
        return pair

    pair, middle = repeat(g, checkpoint, inspect)
    for name, saved in [('origin.state',pair), ('middle.state',middle)]:
        path = folder/name
        require(validate_pair(path, wsl(path), identity) == saved, 'state changed after continuation')
    return dict(identity=identity, pair=pair, middle=middle, observations=trace.rows)


def refused(g, wire, review):
    params = dict(path=wire)
    if review:
        result = g.call('load_state', params)
    else:
        client = g.call.__self__
        require(client.checkpoint, 'state RPC disabled')
        begin = time.monotonic_ns()
        result = client.rpc('tools/call', dict(name='load_state', arguments=params))
        client.log.write(encode(dict(index=client.count, method='load_state', params=params,
                                     startNs=begin, endNs=time.monotonic_ns(), response=result)))
    fields(result, isError=True)
    content, = result['content']
    fields(content, type='text')
    raw = json.loads(content['text'])
    fields(raw.get('error', raw), code='bad_state', message=ERROR)
    return result


def distinct(a, b):
    require(all(a[k] != b[k] for k in ('launch','pid','content')), 'reused generation')
    for k in ('host','bridge','build','iso','size'):
        require(a[k] == b[k], 'changed '+k)
    for device, key in [('hdd','template_sha256'), ('eeprom','initial_sha256'),
                        ('flash','sha256'), ('mcpx','sha256')]:
        require(a['machine'][device][key] == b['machine'][device][key], 'changed '+device)


def record_b(g, folder, cfg, first, review):
    identity = boot(g, cfg)
    distinct(first['identity'], identity)
    path = folder.parent/'A'/'origin.state'

    def check_pair():
        require(validate_pair(path, wsl(path), first['identity']) == first['pair'], 'changed snapshot')

    def sample(name, expected):
        s = boundary(g, identity)
        clock = n.frozen(s, g.generation, g.frame)
        regs = g.registers()['state']
        require(set(regs)==REGS and all(type(v) is int and 0<=v<2**32 for v in regs.values()), 'CPU')
        ram, epoch = physical(g, folder, name, clock, review)
        require(epoch == expected and regs == g.registers()['state'], 'unstable CPU or epoch')
        point = dict(clock=clock, regs=regs, ram=ram, apu=s['apu_continuation'], input=s['input_override'])
        fields(boundary(g, identity), apu_continuation=point['apu'], input_override=point['input'])
        return point

    g.step(1)
    before = sample('before', 'f1#s1')
    check_pair()
    rejection = refused(g, wsl(path), review)
    check_pair()
    after = sample('after', 'f1#s2')
    require(encode(before) == encode(after), 'refusal mutated guest')
    g.step(1)
    return dict(identity=identity, before=before, rejection=rejection, after=after,
                serviceable=sample('next', 'f2#s3'))


def run(args):
    require(args.mode in ('record','review') and not args.full and not args.run_id and
            all((args.irq_host, args.host_pin, args.stack_pin, args.build_pin, args.replay_root))
            and args.host_pin != n.xboxsession.HOST, 'private IRQ pilot only')
    root, disc = args.root.resolve(), args.disc.resolve()
    review = args.mode == 'review'
    pins = n.approve(args.proofs, args.save_pin, args.replay_pin)
    build = n.server(args.server, args.server_pin, pins, args.stack_pin, args.build_pin)
    first = n.qualification(args.proofs, pins, disc, args.xbe, args.sha256)
    require(0 < args.arm <= first < args.origin, 'route')
    cfg = dict(irq=n.irq.verify(args.irq_host, args.host_pin, args.stack_pin), build=build,
               iso=args.sha256, size=disc.stat().st_size, xbe=n.file_sha(args.xbe),
               firstFrame=first, arm=args.arm, origin=args.origin)
    reference = n.irq.reference(args.proofs, args.replay_root, args.origin, pins)
    code = n.witness.function(args.xbe, n.witness.SCENE)
    if not review:
        durable = BASE/'timeline'
        require(Path(os.environ['HELWORKS_SWEET_TEMP']).resolve() in root.parents or
                (root.parent == durable and root.name in ('compat-saveload-r2','compat-saveload-r2-b')),
                'private lease or designated compatibility archive')
        runtime = n.private_runtime(args.server, args.server_pin)
        n.irq.install(runtime, args.irq_host, args.host_pin, args.stack_pin)
        root.mkdir(mode=0o700)
    result = dict(compatibilityOnly=True, publicationEligible=False, candidate=cfg)
    for name in ('A','B'):
        folder = root/name
        journal = folder/'journal.jsonl'
        collect = (partial(record_a, folder=folder, cfg=cfg, code=code, reference=reference)
                   if name=='A' else partial(record_b, folder=folder, cfg=cfg, first=result['A']))
        if review:
            with journal.open('rb') as stream:
                guest = n.JournalGuest(stream, disc)
                guest.verify_boot(args.sha256)
                result[name] = collect(guest, review=True)
                fields(result[name]['identity'], content=guest.launch['machine_inputs']['dvd']['path'])
                guest.close()
        else:
            with runtime.cold(disc, args.sha256, folder, checkpoint=True) as guest:
                result[name] = collect(guest, review=False)
        result[name]['journalSha256'] = n.file_sha(journal)
    n.write(root/'saveload-compat.json', result, review)
    return result


if __name__ == '__main__':
    run(n.parse())
