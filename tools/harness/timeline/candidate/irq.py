"""Verification for private Xbox IRQ regression trials against the original Replay."""

import json
import os
from pathlib import Path
import re
import shutil

from gate import file_sha, require, sha


HOST = '48aaad6dba79ea657323ad0328ec583e39e8bd674cd7f84fdb1f0eb2ac0d7bcc'
STACK = '738a5222ff0b995b244dd1b9b205a75d5f2396c4e5892efe2041fd0890481eb1'
MCP = '60f256b752f2f0843bb04326ca7d27d28eefbd1671c0b90f53d958e3ecd67066'
BUILD = '2ff611e5c689f68beb63ad5f78c7b05038bdeeefb2a8743d3fa1b60e7475c62f'
BRIDGE = 'e6ed7608a6d59450f15dd010cf00be0fe4b7523b7cd22ae14ef71efab7767a8c'
SAVE_COMPAT = 'cb6d7ec678e993be2fd2bd759e660d08fa7e71735afcd00f0683a5a84fe07203'
REPLAY_COMPAT = '4d78dfbc1c9919be9b3fdb3030403fa646510958361e310ab6c12d21aed0ab7b'


def compatibility(args, cfg, baseline, digest):
    """Require separately reviewed local compatibility artifacts before the full trial."""
    from snapshot import fields

    require((args.host_pin, args.stack_pin, args.server_pin, args.build_pin) == (HOST, STACK, MCP, BUILD)
            and file_sha(args.irq_host/'emucap-xemu-bridge') == BRIDGE, 'unexpected 0028 binaries')
    require((args.save_compat_pin, args.replay_compat_pin) == (SAVE_COMPAT, REPLAY_COMPAT)
            and args.save_compat.parent.name == 'compat-saveload-r2-b', 'unapproved compatibility reports')

    def checked(path, pin):
        data = path.read_bytes()
        require(sha(data) == pin, 'compatibility pin')
        return json.loads(data)

    save = checked(args.save_compat, args.save_compat_pin)
    replay = checked(args.replay_compat, args.replay_compat_pin)
    fields(save, compatibilityOnly=True, publicationEligible=False)
    fields(save['candidate'], **{name:cfg[name] for name in
                                 ('irq','build','arm','origin','firstFrame','iso','size','xbe')})
    a, b = save['A'], save['B']
    for session in (a,b):
        fields(session['identity'], host=HOST, iso=cfg['iso'], bridge='925b8b4-dirty', build='d1d301c-dirty')
    require(a['identity']['launch'] != b['identity']['launch'] and b['before'] == b['after']
            and b['rejection']['isError'] is True, 'generation rejection')
    error = json.loads(b['rejection']['content'][0]['text'])
    fields(error.get('error', error), code='bad_state')
    rows = a['observations']
    require([row['frame'] for row in rows if row.get('method') == 'load'] ==
            [cfg['origin']+n for n in (0,0,24,0)], 'consecutive state loads')
    samples = [row['point'] for row in rows if 'point' in row]
    for point in samples:
        fields(point, **baseline[point['frame']-cfg['origin']])
    require(sum(point['frame'] == cfg['origin']+48 for point in samples) == 4, 'continuations')
    fields(replay, compatible=True, qualification=False, mediaSha256=cfg['iso'], xbeSha256=cfg['xbe'],
           original=cfg['build']['proofs']['restartReplay'], frames=415, ramBytesPerPoint=67108864,
           candidate=dict(host=cfg['irq'], serverSha256=MCP, buildSha256=BUILD))
    require(len(replay['points']) == 33, 'Replay length')
    for row, point in zip(replay['points'], baseline.values(), strict=True):
        hashes = digest(point)
        fields(row, frame=point['frame'], ramSha256=point['ram'],
               cpuSha256=hashes['registers_sha256'], combinedSha256=hashes['sha256'])
    return dict(saveLoad=dict(runId=args.save_compat.parent.name, sha256=args.save_compat_pin),
                restartReplay=dict(runId=replay['runId'], sha256=args.replay_compat_pin))


def reference(proofs, replay, origin, pins, duration=72):
    """Use both approved logs. Every 12-frame stop includes raw registers and RAM SHA."""
    raw = (proofs/'restartReplay'/'receipt-full.json').read_bytes()
    require(sha(raw) == pins['restartReplay']['fullReceiptSha256'], 'Replay receipt')
    logs = json.loads(raw)['logs']
    baseline = {}
    for name in ('record', 'replay'):
        data = (replay/name/'events.jsonl').read_bytes()
        require(dict(path=f'../{name}/events.jsonl', sha256=sha(data)) in logs, 'Replay events')
        samples = {}
        for line in data.splitlines():
            event = json.loads(line)
            key = event['event'].get('checkId', '')
            if key == name+'.origin':
                sample = event['raw']
            elif key.startswith((name+'.press.', name+'.release.')):
                sample = event['raw']['sample']
            else:
                continue
            frame = sample['frame']-origin
            require(frame not in samples, 'duplicate Replay sample')
            samples[frame] = sample
            if frame == duration:
                break
        require(list(samples) == list(range(0, duration+1, 12)), 'Replay coverage')
        require(not baseline or baseline == samples, 'Replay mismatch')
        baseline = samples
    return baseline


def verify(folder, host, stack):
    require(all(re.fullmatch('[a-f0-9]{64}', x) for x in (host, stack)), 'IRQ pins')
    metadata = json.loads((folder/'emucap-xemu-build.json').read_bytes())
    require(metadata == dict(binary_sha256=host, patchset_sha256=stack, host_api=4,
                             commit='fc24584ce88f0915ad7f04775bb7712c2e3f49ee',
                             tag='v0.8.136', upstream='https://github.com/xemu-project/xemu.git')
            and file_sha(folder/'xemu') == host, 'IRQ host')
    return metadata


def install(runtime, folder, host, stack):
    """Place candidate and metadata next to each other inside run.sh's private tmpfs."""
    target = Path(os.environ['HOME'])/'timeline-bin'/'dist'
    target.mkdir(mode=0o700)
    for name in ('xemu', 'emucap-xemu-build.json'):
        shutil.copyfile(folder/name, target/name)
    verify(target, host, stack)
    (target/'xemu').chmod(0o700)
    runtime.HOST = host
    os.environ['EMUCAP_XEMU_BIN'] = str(target/'xemu')
