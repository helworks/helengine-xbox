"""Derive the Xbox Timeline controls and checks only from native review observations."""
from hashlib import sha256
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'candidate'))
import native
from model import encode, require
from media import digest

FPS = 10
INTERVAL = 24
CHECKPOINTS = (0, 24, 48, 72)
SEEK = (12, 36, 12, 48, 23, 24, 25, 24, 60, 72, 0)
ANCHORS = {12, 23, 24, 25, 36, 48, 60, 72}


def route():
    """Independently enumerate the complete public presentation, including refused operations."""
    keys = [['a'], [], ['b'], [], ['x'], []]
    yield 'start', 0, []
    for n in range(1, 49):
        yield 'advance', n, keys[(n-1)//12]
    yield 'out-of-range', 48, []
    yield 'seek', 12, []
    yield 'away-from-tail', 12, []
    for n in SEEK[1:4]:
        yield 'seek', n, []
    for n in range(49, 73):
        yield 'advance', n, keys[(n-1)//12]
    for n in SEEK[4:]:
        yield 'seek', n, []
    yield 'end', 0, []
    for n in range(1, 25):
        yield 'substitute', n, ['b'] if n <= 12 else []


class Events:
    """One display interval per native image, with time measured in presentation seconds."""
    def __init__(self):
        self.rows = []
        self.i = self.n = 0

    def emit(self, kind, **fields):
        event = dict(id=f'x{len(self.rows)+1}', t=self.i/FPS, frame=self.n, type=kind, **fields)
        self.rows.append(event)
        return event['id']

    def check(self, key, pt, en, es, requirement=None, **evidence):
        fields = dict(what=pt, whatEn=en, whatEs=es, ok=True, checkId=key, evidence=evidence)
        if requirement:
            fields['requirement'] = requirement
        return self.emit('check', **fields)


def identity(log, rows, config):
    """The code observation occurs on entry, before the first displayed scene frame."""
    phase, frame, pc, start, end = rows[0]['pc']
    phase2, frame2, expected, actual, size = rows[1]['code']
    require(phase == phase2 == 'scene' and frame == frame2 == config['firstFrame'] < config['origin']
            and 0 < pc == start < end and end-start == size and expected == actual
            and re.fullmatch('[a-f0-9]{64}', expected), 'invalid scene entry')
    log.check('pc', 'Entrada na cena confirmada', 'Scene entry verified', 'Entrada en la escena verificada',
              kind='pc', value=pc, codeStart=start, codeEnd=end, observedAt=frame)
    log.check('code', 'Código da cena confere com o XBE', 'Scene code matches the XBE',
              'El código de la escena coincide con el XBE', kind='code',
              expectedSha256=expected, actualSha256=actual, bytesCompared=size, observedAt=frame)


def controls(data, policy):
    """Require the exact direction, state, guest pixels and button sequence for every sample."""
    cfg = data['candidate']
    require(data['full'] is True and cfg['full'] is True and 'admissionOnly' not in data
            and data['singleRun'] is True and data['runId'] == cfg['runId']
            and re.fullmatch('[a-z0-9][a-z0-9-]{0,95}', data['runId']), 'expected full Timeline')
    require(policy['profile'] == dict(stack='0028', candidate='irq-host-r2', checkpointInterval=INTERVAL,
            checkpoints=list(CHECKPOINTS), seeks=list(SEEK)), 'unexpected Timeline profile')
    require([c['frame'] for c in data['checkpoints']] == list(CHECKPOINTS), 'checkpoint set')
    records = data['recordedDigests']
    require([d['frame'] for d in records] == list(range(73)), 'incomplete recorded digests')
    log = Events()
    ops = data['operations']
    identity(log, ops, cfg)
    anchors = iter(ops[2:])
    baseline = {}
    seek = 0
    last = 0
    for i, (image, (op, n, buttons)) in enumerate(zip(data['frames'], route(), strict=True)):
        log.i, log.n = i, n
        require(image['name'] == f'point-{i:03d}' and image['operation'] == op and
                image['buttons'] == buttons and image['frame'] == cfg['origin']+n
                and image['relative'] == n, 'wrong sample or input')
        if op in ('advance','substitute'):
            require(last+1 == n, 'missing frame')
            log.n = last
            log.emit('step', tEnd=(i+1)/FPS, frameAfter=n, frames=1, buttons=buttons)
            log.n = n
        last = n
        if (op == 'advance' and n not in ANCHORS) or (op == 'substitute' and n != 24):
            continue
        row = next(anchors, None)
        require(row and all(row[k] == v for k,v in image.items()), 'unbound anchor')
        point, reply = row['point'], row['response']
        require(point['frame'] == image['frame'], 'incorrect guest frame')
        evidence = dict(sample=i, relative=n, state=sha256(encode(point)).hexdigest(), rgb=image['rgb'])
        if op in ('start','advance','seek'):
            require(dict(frame=n, **reply['digest']) == records[n], 'wrong recorded digest')
            evidence.update(recordedDigest=records[n]['sha256'])
        tick = point['scene']['tick']
        if op in ('start','advance'):
            baseline[n] = (point, image['rgb'])
        elif op != 'substitute':
            require((point, image['rgb']) == baseline[n], 'target state or display mismatch')
        if op == 'start':
            require(reply['checkpoint_interval'] == INTERVAL, 'wrong checkpoint interval')
            initial = tick
            before = log.check('record', 'Gravação com checkpoints a cada 24 quadros',
                               'Recording with checkpoints every 24 frames',
                               'Grabación con puntos de control cada 24 cuadros',
                               'record', tick=tick, checkpointInterval=INTERVAL, **evidence)
        elif op == 'advance':
            if n == 12:
                require(tick > initial, 'stalled game counter')
                after = log.emit('note', what=f'Contador {tick}', whatEn=f'Counter {tick}', whatEs=f'Contador {tick}')
                log.check('counter', 'Contador do jogo avançou', 'Game counter advanced',
                          'El contador del juego avanzó', kind='counter', before=initial, after=tick,
                          beforeEventId=before, afterEventId=after, **evidence)
            if n == 72:
                require(point['scene']['released'] == 7, 'missing A, B or X release')
                log.check('resume','Mais 24 quadros após o retorno','24 more frames after returning',
                          '24 cuadros más tras el regreso', 'resume', **evidence)
        elif op == 'seek':
            seek += 1
            base = n//INTERVAL*INTERVAL
            require(reply['checkpoint_used'] == base and reply['frames_rerun'] == n-base, 'incorrect replay')
            log.n = data['frames'][i-1]['relative']
            log.emit('seek', tEnd=(i+1)/FPS, frameAfter=n, target=n, checkpoint=base, framesRerun=n-base)
            log.n = n
            log.check(f'seek{seek}', f'Estado e imagem conferem no quadro {n}',
                      f'State and image match at frame {n}', f'Estado e imagen coinciden en el cuadro {n}',
                      'seekBoth' if seek == 2 else 'stateMatch', **evidence)
        elif op in ('out-of-range', 'away-from-tail'):
            require(reply['rejected'] is True, 'missing refusal')
            what = (('Busca fora do intervalo recusada', 'Out-of-range seek rejected', 'Salto fuera de rango rechazado')
                    if op == 'out-of-range' else
                    ('Avanço fora do fim recusado','Advance away from the end rejected','Avance fuera del final rechazado'))
            log.check(op, *what, **evidence)
        elif op == 'end':
            require(reply['removed'] is True and reply['checkpoints_removed'] == len(CHECKPOINTS),
                    'checkpoint cleanup')
            log.check('end','Gravação encerrada','Recording ended','Grabación finalizada', **evidence)
        else:
            original = baseline[24][0]
            require(point['scene']['released'] == 2 and original['scene']['released'] == 1
                    and point['ram'] != original['ram'] and point['scene']['digest'] != original['scene']['digest'],
                    'invalid button substitution')
            log.check('control', 'Trocar A por B mudou o jogo', 'Replacing A with B changed game state',
                      'Cambiar A por B alteró el juego', **evidence)
    require(next(anchors, None) is None and len(ops) == 26 and len(data['frames']) == 111, 'unexpected observations')
    require([e['checkId'] for e in log.rows if 'checkId' in e] == policy['requiredChecks'], 'policy mismatch')
    return log.rows


def candidate_pins(args, policy):
    """Require the approved 0027 receipts and the exact, separate 0028 build before review."""
    pins = policy['pins']
    expected = {k:getattr(args, k+'_pin') for k in ('host','stack','server','build','save','replay')}
    require(pins == dict(expected, bridge=native.irq.BRIDGE),
            'unexpected prerequisites or candidate')
    require(args.irq_host and args.replay_root and args.host_pin != native.xboxsession.HOST,
            'expected the isolated IRQ r2 candidate')
    for key in ('save_compat','replay_compat'):
        pin = getattr(args, key+'_pin')
        path = getattr(args, key)
        require(path and pin and re.fullmatch('[a-f0-9]{64}', pin) and digest(path)==pin,
                'missing or changed compatibility receipt')


def verify_candidate(data, args):
    """Bind native review to the same candidate and compatibility checks as the public receipt."""
    cfg = data['candidate']
    require(data['identity']['host'] == cfg['irq']['binary_sha256'] == args.host_pin and
            cfg['irq']['patchset_sha256'] == cfg['build']['stack'] == args.stack_pin and
            cfg['build']['server'] == args.server_pin and cfg['buildSha256'] == args.build_pin
            and cfg['bridgeSha256'] == native.irq.BRIDGE, 'unapproved candidate identity')
    compatibility = cfg['compatibility']
    require(set(compatibility) == {'saveLoad','restartReplay'}, 'incomplete compatibility evidence')
    for feature, previous, receipt in [('saveLoad', args.save_pin, args.save_compat_pin),
                                       ('restartReplay', args.replay_pin, args.replay_compat_pin)]:
        item = compatibility[feature]
        require(cfg['build']['proofs'][feature]['publicSha256'] == previous and
                set(item) == {'runId','sha256'} and item['sha256'] == receipt and
                re.fullmatch('[a-zA-Z0-9_.-]+',item['runId']), 'incompatible prerequisite')


def audit(args, policy):
    """Run native review without a launch. No recorded claim substitutes for journal replay."""
    require(args.full and args.mode == 'review', 'offline full review required')
    candidate_pins(args, policy)
    data = native.run(args)
    verify_candidate(data, args)
    rows = controls(data, policy)
    root = args.root.resolve(strict=True)
    frames = [(root/(f['name']+'.png'), f['png']) for f in data['frames']]
    require({p for p in root.glob('*.png')} == {p for p,_ in frames}
            and all(not p.is_symlink() and digest(p)==h for p,h in frames), 'changed screenshot set')
    require(len({row['rgb'] for row in data['frames'] if row['operation']=='advance'}) > 1,
            'no visible movement in recorded frames')
    sources = [HERE/'project.mjs', HERE/'timeline_proof.py', HERE/'timeline_audit.py',
               HERE.parent/'candidate/native.py', HERE.parent/'candidate/gate.py', HERE.parent/'candidate/irq.py',
               HERE.parent/'experiment.py', HERE.parent/'snapshot.py',
               HERE.parent/'compat/replay.py', HERE.parent/'compat/saveload.py',
               *(HERE.parents[1]/'replay'/name for name in ('media.py','model.py','record.py','audit.py')),
               HERE.parents[1]/'runtime/witness.py', HERE.parents[1]/'runtime/xboxsession.py']
    evidence = dict(journal=data['journalSha256'], observations=digest(root/'native-full.json'),
                    sources={p.relative_to(HERE.parents[1]).as_posix():digest(p) for p in sources},
                    saveLoad=args.save_pin, restartReplay=args.replay_pin,
                    compatibility=data['candidate']['compatibility'], build=args.build_pin,
                    host=args.host_pin, stack=args.stack_pin, bridge=native.irq.BRIDGE,
                    candidate=args.server_pin, checkpoints=sha256(encode(data['checkpoints'])).hexdigest())
    return data, frames, rows, evidence
