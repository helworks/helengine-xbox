"""Gated Xbox Timeline trial. One private candidate process, or journal review only."""

import argparse
import importlib.util
import json
import os
import re
from datetime import datetime, timezone
from functools import partial
from pathlib import Path, PurePosixPath
import shutil
import sys
import time

from gate import approve, arguments, file_sha, require, sha
import irq
from private_build import COMMIT, STACK, ARCHIVE

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from experiment import JournalGuest, Trace, fields, frozen, observe, sample, supported, witness, write
from model import RAM, Scene, controls, encode, schedule
from snapshot import validate_pair
import xboxsession

INTERVAL = 36
OPS = ['timeline_start', 'timeline_advance', 'timeline_seek', 'timeline_end']


class SeekClient(xboxsession.Client):
    """Allow multiple full memory digests on a seek without retrying the operation."""

    def rpc(self, method, params):
        if not (method == 'tools/call' and params.get('name') == 'debug' and
                params['arguments'].get('operation') == 'timeline_seek'):
            return super().rpc(method, params)
        self.count += 1
        self.send(dict(jsonrpc='2.0', id=self.count, method=method, params=params))
        deadline = time.monotonic() + 600
        while True:
            reply = self.inbox.get(timeout=max(0, deadline-time.monotonic()))
            require(reply is not None, 'MCP disconnected')
            if 'id' in reply:
                break
        require(reply.get('id') == self.count and reply.get('jsonrpc') == '2.0', 'MCP response mismatch')
        require('result' in reply, str(reply.get('error'))[:500])
        if reply['result'].get('isError'):
            self.log.write(encode(dict(index=self.count, method='debug', params=params['arguments'],
                                       rejectedSeek=reply['result'])))
            self.last_seek_error = json.loads(reply['result']['content'][0]['text'])
        return reply['result']


def digest(point):
    """Reproduce both canonical hashes from live/timeline.rs using independent RAM reads."""
    registers = sha(encode(dict(main=point['regs'])).rstrip(b'\n'))
    memory = sha(f'main:0:{RAM}:'.encode()+bytes.fromhex(point['ram']))
    combined = sha(f'registers:{registers}\nmemory:{memory}\n'.encode())
    return dict(sha256=combined, registers_sha256=registers, memory_sha256=memory, memory_bytes=RAM)


def validate_digest(value):
    """Check the server's canonical composition even between independent RAM samples."""
    require(value['memory_bytes'] == RAM and all(
        re.fullmatch('[0-9a-f]{64}', value[key])
        for key in ('sha256', 'registers_sha256', 'memory_sha256')), 'invalid digest fields')
    raw = f"registers:{value['registers_sha256']}\nmemory:{value['memory_sha256']}\n"
    require(sha(raw.encode()) == value['sha256'], 'invalid combined digest')


def server(folder, pin, proofs, stack=STACK, build_pin=None):
    receipt = json.loads((folder/'build.json').read_bytes())
    fields(receipt, proofs=proofs, base=COMMIT, stack=stack, server=pin)
    if build_pin:
        require(file_sha(folder/'build.json') == build_pin, 'IRQ build pin')
    else:
        fields(receipt, archive=ARCHIVE)
    for name, key in [('emucap-mcp', 'server'), ('candidate.diff', 'diff'),
                      ('test.log', 'tests'), ('build.log', 'build')]:
        require(file_sha(folder/name) == receipt[key], 'candidate artifact changed')
    return receipt


def qualification(folder, approvals, disc, xbe, expected):
    """Bind the route to the exact approved Replay media and scene entry."""
    raw = (folder/'restartReplay'/'receipt-full.json').read_bytes()
    require(sha(raw) == approvals['restartReplay']['fullReceiptSha256'], 'changed Replay receipt')
    subject = json.loads(raw)['subject']
    fields(subject, emulatorSha256=xboxsession.HOST, contentSha256=expected,
           xbeSha256=file_sha(xbe), adapter='xemu')
    require(file_sha(disc) == expected, 'unapproved Replay ISO')
    return subject['firstFrame']


def private_runtime(folder, pin):
    """Use a separate module instance and executable, retaining the stock host and bridge."""
    spec = importlib.util.spec_from_file_location('timeline_session', xboxsession.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.private_display()
    module.Client = SeekClient
    directory = Path(os.environ['HOME'])/'timeline-bin'
    directory.mkdir(mode=0o700)
    binary = directory/'emucap-mcp'
    shutil.copyfile(folder/'emucap-mcp', binary)
    require(file_sha(binary) == pin, 'changed MCP')
    binary.chmod(0o700)
    os.environ['EMUCAP_MCP_BIN'] = str(binary)
    module.MCP = pin
    return module


def refused(g, params, review):
    """Journal the two expected debug errors without weakening the shared client."""
    if review:
        if params['operation'] == 'timeline_seek':
            # The seek transport preserves the entire error before the timed summary.
            wire = json.loads(g.stream.readline())
            fields(wire, index=g.index+1, method='debug', params=params)
            fields(wire['rejectedSeek'], isError=True)
            raw = json.loads(wire['rejectedSeek']['content'][0]['text'])
            summary = g.call('debug', params)
            fields(summary, rejected=True, detail=raw)
            return summary
        return g.call('debug', params)
    client = g.call.__self__
    start = time.monotonic_ns()
    result = client.rpc('tools/call', dict(name='debug', arguments=params))
    end = time.monotonic_ns()
    require(result.get('isError') is True, 'unexpected Timeline success')
    reply = json.loads(result['content'][0]['text'])
    row = dict(index=client.count, method='debug', params=params,
               startNs=start, endNs=end, response=dict(rejected=True, detail=reply))
    client.log.write(encode(row))
    return row['response']


def image(g, path, review):
    if review:
        from media import screenshot
        reply = g.call('screenshot')
        return screenshot(path, reply, g.frame), reply['rgb']
    from presentation import image
    receipt = image(*g.view.rgb(), path)
    return receipt['png'], receipt['rgb']


def collect(g, root, cfg, code, review, reference=None):
    diagnostic = reference is not None
    interval = 24 if diagnostic else INTERVAL
    host = cfg['irq']['binary_sha256'] if diagnostic else xboxsession.HOST
    status = g.status()
    supported(status)
    frozen(status, g.generation, 0)
    runtime = status['runtime_instance']
    boot = status['launch_start']
    require(runtime['start_frozen'] and boot['controlled'] and boot['boundary']=='pre_first_instruction'
            and boot['real_time_clock']['fixed'] and boot['eeprom']['pinned'], 'boot')
    fields(status['emulator_identity'], build=status['emulator_build'])
    if cfg['full']:
        fields(status, emulator_build='925b8b4-dirty')
        fields(runtime, build='d1d301c-dirty')
    fields(status['emulator_identity']['host_build'], binary_sha256=host,
           patchset_sha256=cfg['build']['stack'])
    identity = dict(launch=g.generation, pid=g.pid, build=runtime['build'], content=runtime['content'],
                    bridge=status['emulator_build'],
                    machine=status['machine_inputs'], host=host, iso=cfg['iso'], size=cfg['size'])
    describe = g.call('debug', dict(operation='describe'))
    contracts = status['contracts']
    require(contracts['catalog'] == 'emucap-feature-contracts/v3' and contracts['state'] == 'validated'
            and describe['capability_revision'] == g.revision
            and all(op in status['methods'] and op in describe['operations'] for op in OPS)
            and 'execution.timeline-seek.unavailable_reason' not in contracts['constraints']
            and 'xemu.timeline.replay-blocked' not in contracts['active_exceptions']
            and 'xemu.state-load.same-generation-only' in contracts['active_exceptions'],
            'Timeline not qualified by this server')
    fields(status['memory_batch_capability'], windows=[dict(memory_type='main', address=0, length=RAM)])
    trace = Trace()
    hits = []
    w = witness.Witness(g, trace, partial(observe, hits))
    g.step(cfg['arm'])
    w.arm('scene', *code)
    origin = cfg['origin']
    while g.frame < origin:
        hit = w.step()
        require(hit == (g.frame == cfg['firstFrame']+1), 'scene entry moved since approved Replay')
    w.close()
    component, = hits
    points = {}
    server_hashes = {}
    saved = {}
    captures = []
    full = cfg['full']
    end = 0

    def debug(op, arguments, rejection=None):
        params = dict(operation='timeline_'+op, arguments=arguments, known_capability_revision=g.revision)
        if rejection:
            result = refused(g, params, review)
            detail = result['detail']
            error = detail.get('error', detail)
            require(result['rejected'] is True and error['code'] == rejection and
                    'ended_timeline' not in detail and 'ended_timeline' not in error,
                    'unexpected refusal')
            return result
        reply = g.call('debug', params)
        fields(reply, status='completed')
        return reply

    def capture(op, relative, buttons):
        name = f'point-{len(captures):03d}'
        require(g.frame == origin+relative, 'capture position')
        png, rgb = image(g, root/(name+'.png'), review)
        frame = dict(operation=op, relative=relative, buttons=buttons, frame=g.frame,
                     name=name, png=png, rgb=rgb)
        captures.append(frame)
        return frame

    def inspect(op, relative, reply, *, alternate=False, buttons=None):
        name = f'point-{len(captures):03d}'
        s = g.status()
        fields(s['runtime_instance'], emulator_pid=g.pid, content=identity['content'],
               launch_id=g.generation, build=identity['build'])
        fields(s, machine_inputs=identity['machine'], emulator_build=identity['bridge'])
        fields(s['emulator_identity'], build=identity['bridge'])
        point, epoch = sample(g, w, component, root, name, [], review, False)
        if diagnostic and not alternate and relative in reference:
            fields(point, **reference[relative])
        point['apu'] = s['apu_continuation']
        require(point['frame'] == origin+relative, 'vblank mismatch')
        if op in ('start','advance','seek'):
            fields(reply, state='frozen', frame=relative, emulator_frame=origin+relative,
                   recorded_frames=end, digest=digest(point))
        if relative in points and not alternate:
            require(encode(points[relative]) == encode(point), f'divergent seek {relative}')
        elif not alternate:
            points[relative] = point
        frame = capture(op, relative, buttons or [])
        trace.rows.append(dict(frame, point=point, epoch=epoch, response=reply))
        print(op, 'relative', relative, 'vblank', g.frame, 'tick', point['scene']['tick'],
              'ram', point['ram'][:12], flush=True)
        return point

    started = debug('start', dict(checkpoint_interval=interval))
    fields(started, checkpoint_interval=interval)
    directory = (PurePosixPath if review else Path)(started['session_dir'])
    require(directory.is_absolute() and directory.parts[-3:] == ('generations', g.generation, 'timeline'),
            'checkpoint directory')
    if not review:
        require(directory.resolve().is_relative_to(Path('/tmp').resolve()), 'foreign runtime')
    g.frame = origin
    first = inspect('start', 0, started)
    server_hashes[0] = started['digest']
    initial = Scene(**first['scene'])
    require(0 < initial.tick <= 100000 and initial == Scene().advance(0, initial.tick), 'neutral origin')

    def retain(frame):
        name = f'checkpoint-{frame:09}.state'
        for suffix in ('', '.emucap-binding.json'):
            if not review:
                source = directory/(name+suffix)
                require(source.is_file() and not source.is_symlink() and source.stat().st_size <= 65536,
                        'unexpected checkpoint file')
                with (root/(name+suffix)).open('xb') as out:
                    out.write(source.read_bytes())
        pair = validate_pair(root/name, str(directory/name), identity)
        for old in saved.values():
            require(old['node'] == pair['node'] and old['tag'] != pair['tag'], 'wrong HDD')
        saved[frame] = pair

    retain(0)
    fields(started['checkpoint'], frame=0, bytes=saved[0]['binding']['state']['bytes'])
    route = schedule(origin, 'record')[:6]

    def advance(command):
        nonlocal end
        require(command['at'] == g.frame == origin+end, 'advance position')
        n = command['until'] - command['at']
        before = points[end]
        if full:
            units = [1]*n
        elif end in (interval, 48):
            units = [1, n-1]
        elif end == interval-12:
            units = [n-1, 1]
        else:
            units = [n]
        for unit in units:
            reply = debug('advance', dict(frames=unit, buttons=command['buttons']))
            end += unit
            fields(reply, advanced=unit, checkpoints_created=[end] if end % interval == 0 else [],
                   state='frozen', frame=end, recorded_frames=end, emulator_frame=origin+end)
            validate_digest(reply['digest'])
            server_hashes[end] = reply['digest']
            g.frame = origin+end
            if (not full and end == 49) or end in (interval-1, interval+1):
                inspect('advance', end, reply, buttons=command['buttons'])
            elif g.frame < command['until']:
                capture('advance', end, command['buttons'])
        point = inspect('advance', end, reply, buttons=command['buttons'])
        Scene(**before['scene']).delay(Scene(**point['scene']), command['buttons'])
        if end % interval == 0:
            retain(end)

    def seek(target):
        base = max(f for f in saved if f <= target)
        pair = saved[base]
        name = f'checkpoint-{base:09}.state'
        live = root/name if review else directory/name
        require(validate_pair(live, str(directory/name), identity) == pair, 'changed checkpoint')
        try:
            reply = debug('seek', dict(frame=target))
        except ValueError:
            if not review:
                failure = getattr(g.call.__self__, 'last_seek_error', {})
                write(root/'seek-error.json', failure, False)
                if failure.get('error') == 'timeline_divergence':
                    relative = failure['diverged_at_frame']
                    g.frame = origin+relative
                    status = g.status()
                    point, epoch = sample(g, w, component, root, 'diverged', [], False, False)
                    point['apu'] = status['apu_continuation']
                    write(root/'divergence.json', dict(actual=point, expected=points.get(relative),
                                                       epoch=epoch, recorded=server_hashes.get(relative)), False)
            raise
        fields(reply, checkpoint_used=base, frames_rerun=target-base, digest=server_hashes[target])
        fields(reply['load'], status='completed', state='frozen', scope='same_generation',
               launch_id=g.generation, path=str(directory/name), frame=origin+base,
               sha256=pair['binding']['state']['sha256'], cpu=points[base]['regs'],
               media_boundary='exact_current_disc_preserved', backend_round_trip_verified=True,
               control_serviceable=True, cleanup=dict(rollback_snapshot='deleted'))
        frames = list(range(base, target+1)) if full else sorted(f for f in points if base <= f <= target)
        fields(reply['verified'], full_digest_frames=frames, target_has_recorded_full_digest=True,
               register_witness_frames=target-base+1-len(frames))
        g.frame = origin+target
        inspect('seek', target, reply)

    for row in route[:4]:
        advance(row)
    inspect('out-of-range', end, debug('seek', dict(frame=end+1), 'bad_params'))
    seek(12)
    inspect('away-from-tail', 12, debug('advance', dict(frames=1), 'bad_state'))
    seek(36 if diagnostic else 24)
    seek(12)
    seek(48)
    for row in route[4:]:
        advance(row)
    if diagnostic:
        seek(23)
        seek(24)
        seek(25)
        seek(24)
    else:
        seek(35)
        seek(37)
        seek(36)
    seek(60)
    seek(72)
    seek(0)
    ended = debug('end', {})
    fields(ended, ended=True, removed=True, session_dir=str(directory), recorded_frames=end,
           checkpoints_removed=len(saved), bytes_removed=sum(x['binding']['state']['bytes'] for x in saved.values()))
    require(review or not directory.exists(), 'checkpoint directory still exists')
    inspect('end', 0, ended)
    for command in schedule(origin, 'substitute'):
        require(g.input(command['buttons']) == controls(command['buttons'])[0], 'substitution')
        while g.frame < command['until']:
            g.step(1 if full else command['until'] - g.frame)
            if full and g.frame != origin+24:
                capture('substitute', g.frame-origin, command['buttons'])
    branch = inspect('substitute', 24, {}, alternate=True)
    require(branch['scene']['released'] == 2 and branch['ram'] != points[24]['ram']
            and branch['scene']['digest'] != points[24]['scene']['digest'], 'ineffective control')
    result = dict(candidate=cfg, identity=identity, operations=trace.rows, frames=captures,
                  recordedDigests=[dict(frame=k, **v) for k, v in server_hashes.items()],
                  checkpoints=[dict(frame=k, **v) for k,v in saved.items()])
    if full:
        require(len(captures) == 111 and len(trace.rows) == 26, 'incomplete frame sequence')
        result.update(full=True, singleRun=True, runId=cfg['runId'], recordedUtc=cfg['recordedUtc'])
    else:
        result['admissionOnly'] = True
    return result


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    parser.add_argument('mode', choices=['record','review'])
    for key in ('server','root','disc','xbe'):
        parser.add_argument('--'+key, type=Path, required=True)
    for key in ('arm','origin'):
        parser.add_argument('--'+key, type=int, required=True)
    for key in ('server-pin','sha256'):
        parser.add_argument('--'+key, required=True)
    parser.add_argument('--full', action='store_true')
    parser.add_argument('--run-id')
    parser.add_argument('--irq-host', type=Path)
    parser.add_argument('--host-pin')
    parser.add_argument('--stack-pin')
    parser.add_argument('--build-pin')
    parser.add_argument('--replay-root', type=Path)
    for key in ('save', 'replay'):
        parser.add_argument('--'+key+'-compat', type=Path)
        parser.add_argument('--'+key+'-compat-pin')
    return parser.parse_args(argv)


def run(args):
    pins = approve(args.proofs, args.save_pin, args.replay_pin)
    diagnostic = (args.irq_host, args.host_pin, args.stack_pin, args.build_pin, args.replay_root)
    require(not any(diagnostic) or (all(diagnostic) and args.host_pin != xboxsession.HOST),
            'IRQ requires all pins and Replay logs')
    compat = (args.save_compat, args.save_compat_pin, args.replay_compat, args.replay_compat_pin)
    require((args.full and all(diagnostic) and all(compat)) or (not args.full and not any(compat)),
            'full requires 0028 and both compatibility pins')
    build = server(args.server, args.server_pin, pins, args.stack_pin or STACK, args.build_pin)
    root, disc = args.root.resolve(), args.disc.resolve()
    first = qualification(args.proofs, pins, disc, args.xbe, args.sha256)
    require(0 < args.arm <= first < args.origin, 'invalid route')
    cfg = dict(iso=args.sha256, size=disc.stat().st_size, arm=args.arm, origin=args.origin,
               xbe=file_sha(args.xbe), firstFrame=first, build=build, full=args.full)
    reference = None
    if args.irq_host:
        cfg['irq'] = irq.verify(args.irq_host, args.host_pin, args.stack_pin)
        reference = irq.reference(args.proofs, args.replay_root, args.origin, pins,
                                  duration=384 if args.full else 72)
    code = witness.function(args.xbe, witness.SCENE)
    journal = root/'journal.jsonl'
    review = args.mode == 'review'
    require(args.mode in ('review', 'record'), 'unsupported mode')
    output = root/('native-full.json' if args.full else 'native-trial.json')
    if args.full:
        require(args.run_id and args.run_id == root.name, 'run id must equal the fresh directory name')
        cfg.update(compatibility=irq.compatibility(args, cfg, reference, digest), bridgeSha256=irq.BRIDGE,
                   buildSha256=args.build_pin)
        stamp = (json.loads(output.read_bytes())['recordedUtc'] if review else
                 datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'))
        require(stamp.endswith('Z') and datetime.fromisoformat(stamp).tzinfo, 'invalid UTC stamp')
        cfg.update(runId=args.run_id, recordedUtc=stamp)
    if review:
        with journal.open('rb') as stream:
            guest = JournalGuest(stream, disc)
            guest.verify_boot(args.sha256)
            result = collect(guest, root, cfg, code, True, reference)
            guest.close()
    else:
        runtime = private_runtime(args.server, args.server_pin)
        if args.irq_host:
            irq.install(runtime, args.irq_host, args.host_pin, args.stack_pin)
        with runtime.cold(disc, args.sha256, root) as guest:
            try:
                result = collect(guest, root, cfg, code, False, reference)
            finally:
                if args.irq_host:
                    for i, path in enumerate(Path('/tmp').glob('emu-*/**/xemu.log')):
                        with (root/f'xemu-{i}.log').open('xb') as out:
                            out.write(path.read_bytes())
    result['journalSha256'] = file_sha(journal)
    write(output, result, review)
    return result


if __name__ == '__main__':
    run(parse())
