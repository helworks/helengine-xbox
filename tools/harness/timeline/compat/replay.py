"""Private candidate compatibility check against the published Xbox Replay R4.

Run reference or review offline. Only capture starts xemu, through runtime/run.sh.
No proof files or website artifacts are produced by this module.
"""
import argparse
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'candidate'))
import native
from gate import approve, file_sha, require, sha
from audit import BASE, BUILD, JournalGuest, input_proof
from model import BUTTONS, RAM, REGS, compare, encode, expected, schedule
import package
import record
import witness
import xboxsession

SAVE_PIN = '9fab3bf6ec106e4061b4ddbef3b4d2353fd535f644da986e3c9d4d84f35b0b17'
REPLAY_PIN = 'c1df54bc067f3c70e75afe4d865eafa17cf949822717703bb10e8ac7e47ef405'
PROOFS = BASE/'timeline/prerequisites-20261216'
ORIGINAL = BASE/'xbox-replay-20261216-r4'
DISC = BUILD/'game.iso'
XBE = BUILD/'default.xbe'


def checked(path, pin):
    """Hash the exact bytes subsequently parsed, including the terminal newline."""
    raw = path.read_bytes()
    require(sha(raw) == pin, 'changed '+path.name)
    return raw


def trace(path, phase, manifest, pin):
    """Read the origin, all 32 controller boundaries and every guest PNG in order."""
    events, samples, frames = [], [], []
    for line in checked(path, pin).splitlines():
        row = json.loads(line)
        require(row['runId'] == manifest['runId'], 'foreign run in '+phase)
        raw, event = row['raw'], row['event']
        events.append(event)
        if event['type'] == 'step':
            frame = manifest['firstFrame'] + len(frames)
            require(row['sourceFrame'] == frame and event['frames'] == 1 and
                    event['frameAfter'] == len(frames)+1, 'guest frame sequence')
            frames.append(raw['pngSha256'])
        elif event['checkId'] == phase+'.origin':
            samples.append(raw)
        elif event['checkId'].startswith((phase+'.press.', phase+'.release.')):
            samples.append(raw['sample'])
    require(len(frames) == 415 and len(samples) == 33, 'incomplete Replay coverage')
    for index, point in enumerate(samples):
        frame = manifest['origin'] + index*12
        require(point['frame'] == frame and point['clock'] == expected(frame)
                and set(point['regs']) == REGS and re.fullmatch('[a-f0-9]{64}', point['ram']),
                f'incomplete point at {frame}')
    return dict(events=events, samples=samples, frames=frames)


def match(reference, trial):
    """Pin full RAM hashes, CPU fields, scene, clocks and video independently of launch IDs."""
    require(len(reference['samples']) == len(trial['samples']) == 33, 'missing checkpoint')
    for before, after in zip(reference['samples'], trial['samples'], strict=True):
        keys = sorted(k for k in set(before) | set(after) if encode(before.get(k)) != encode(after.get(k)))
        require(not keys and before.keys() == after.keys(), f"F{before['frame']} differs in {keys}")
    require(len(reference['frames']) == len(trial['frames']) == 415, 'missing image')
    for index, (before, after) in enumerate(zip(reference['frames'], trial['frames'], strict=True)):
        require(before == after, f'different PNG at game frame {index+1}')


def reference():
    """Authenticate R4 via its public digest, both recorded branches and the full input movie."""
    proofs = approve(PROOFS, SAVE_PIN, REPLAY_PIN)
    approval = proofs['restartReplay']
    require(approval['runId'] == ORIGINAL.name, 'wrong Replay run')
    receipt = json.loads(checked(ORIGINAL/'bundle/receipt-full.json', approval['fullReceiptSha256']))
    evidence, subject = receipt['evidence'], receipt['subject']
    manifest = json.loads(checked(ORIGINAL/'manifest.json', evidence['manifest.json']))
    require(manifest['runId'] == ORIGINAL.name and manifest['probe'] is False and
            manifest['emulatorSha256'] == subject['emulatorSha256'] == xboxsession.HOST and
            manifest['serverSha256'] == subject['serverSha256'] == xboxsession.MCP and
            manifest['contentSha256'] == subject['contentSha256'] == file_sha(DISC) and
            manifest['xbeSha256'] == subject['xbeSha256'] == file_sha(XBE) and
            subject['inputSha256'] == evidence['movie.json'] and
            subject['firstFrame'] == manifest['firstFrame'] == 679 and manifest['origin'] == 710,
            'Replay identity or media')
    for name in ('main.map', 'main.exe'):
        require(file_sha(BUILD/name) == evidence[name], 'changed '+name)
    package.verify(DISC, XBE, content=BASE/'pair/Replay/staged-content')
    commands = record.commands_for(ORIGINAL, manifest, 'replay', subject['inputSha256'])
    require(commands == schedule(710,'record'), 'wrong movie')
    logs = {entry['path']:entry['sha256'] for entry in receipt['logs']}
    first, second = [trace(ORIGINAL/phase/'events.jsonl', phase, manifest,
                           logs[f'../{phase}/events.jsonl']) for phase in ('record','replay')]
    compare('record', first['samples'], None)
    match(first, second)
    coverage = input_proof(manifest, subject['inputSha256'], first['samples'], second['samples'],
                           first['events'] + second['events'])
    require(coverage == evidence['digitalInput'] and coverage['requiredKeys'] == BUTTONS,
            'button coverage differs from receipt')
    return dict(proofs=proofs, manifest=manifest, movie=commands, baseline=first,
                inputSha256=subject['inputSha256'])


def point_hashes(points):
    """Expose only digests. Each RAM hash covers all physical bytes at a single stop."""
    result = []
    for point in points:
        hashes = native.digest(point)
        result.append(dict(frame=point['frame'], ramSha256=point['ram'],
                           cpuSha256=hashes['registers_sha256'], combinedSha256=hashes['sha256']))
    return result


def candidate(args, proofs):
    """Require independent pins for the host, patch stack and Timeline MCP build."""
    require(args.host_pin != xboxsession.HOST and args.stack_pin != native.STACK
            and args.server_pin != xboxsession.MCP and re.fullmatch('[0-9a-f]{64}',args.build_pin),
            'expected a separately pinned candidate')
    host = native.irq.verify(args.irq_host, args.host_pin, args.stack_pin)
    native.server(args.server, args.server_pin, proofs, args.stack_pin, args.build_pin)
    return dict(host=host, serverSha256=args.server_pin, buildSha256=args.build_pin)


def verify_launch(launch, pins):
    """Do not accept a reference launch as evidence for another host."""
    require(launch['host_build'] == pins['host'], 'candidate launch differs from host pin')


def check(args):
    """Reapply R4 to a new cold session, or decode the preserved journal and 35 RAM reads."""
    ref = reference()
    if args.mode == 'reference':
        return dict(run=ORIGINAL.name, inputSha256=ref['inputSha256'],
                    points=len(ref['baseline']['samples']), frames=len(ref['baseline']['frames']))
    pins = candidate(args, ref['proofs'])
    root = args.root.resolve()
    require(root.name != ORIGINAL.name and not root.is_relative_to(ORIGINAL)
            and not root.is_relative_to(HERE.parents[4]/'helworks.github.io'), 'use a private output folder')
    manifest = dict(ref['manifest'], runId=root.name, emulatorSha256=args.host_pin,
                    serverSha256=args.server_pin)
    folder = root/'replay'
    code = witness.function(XBE, witness.SCENE)
    journal = folder/'journal.jsonl'
    reviewing = args.mode == 'review'
    cfg = dict(candidate=pins, original=ref['proofs']['restartReplay'], mediaSha256=manifest['contentSha256'],
               originalHostSha256=ref['manifest']['emulatorSha256'], machineSha256=manifest['machineSha256'],
               xbeSha256=manifest['xbeSha256'], inputSha256=ref['inputSha256'], runId=root.name)
    if not reviewing:
        root.mkdir()
    record.write(root/'binding.json',cfg,reviewing)
    params = [folder, manifest, 'replay', code, ref['movie'], ref['baseline']['samples']]
    if reviewing:
        with journal.open('rb') as stream:
            guest = JournalGuest(stream,DISC)
            verify_launch(guest.launch, pins)
            guest.verify_boot(cfg['mediaSha256'])
            result = record.play(guest,*params,review=True)
            guest.close()
    else:
        runtime = native.private_runtime(args.server, args.server_pin)
        native.irq.install(runtime, args.irq_host, args.host_pin, args.stack_pin)
        with runtime.cold(DISC, cfg['mediaSha256'], folder) as guest:
            result = record.play(guest,*params)
        with journal.open('rb') as stream:
            captured = JournalGuest(stream,DISC)
            verify_launch(captured.launch,pins)
            captured.verify_boot(cfg['mediaSha256'])
    log = folder/'events.jsonl'
    event_hash = file_sha(log)
    replayed = trace(log, 'replay', manifest, event_hash)
    match(ref['baseline'], replayed)
    require(replayed['samples'] == result['samples'], 'unexpected logged sample')
    require(len(list((folder/'frames').iterdir())) == 415, 'unexpected capture count')
    summary = dict(cfg, qualification=False, compatible=True, buttons=BUTTONS,
                   points=point_hashes(replayed['samples']), ramBytesPerPoint=RAM, frames=415,
                   pngListSha256=sha(encode(replayed['frames'])), eventsSha256=event_hash,
                   journalSha256=file_sha(journal))
    record.write(root/'comparison.json',summary,reviewing)
    return dict(run=root.name, compatible=True, qualification=False,
                points=len(summary['points']), frames=summary['frames'],
                comparisonSha256=file_sha(root/'comparison.json'))


def parse():
    """Require candidate arguments for both acquisition and independent review."""
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode',required=True)
    modes.add_parser('reference')
    for mode in ('capture','review'):
        child = modes.add_parser(mode)
        for name in ('root','server','irq-host'):
            child.add_argument('--'+name,required=True,type=Path)
        for name in ('server-pin','host-pin','stack-pin','build-pin'):
            child.add_argument('--'+name,required=True)
    return parser.parse_args()


if __name__ == '__main__':
    print(json.dumps(check(parse()),indent=2))
