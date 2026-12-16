"""Private, same-generation Xbox seek rehearsal. Never produces a public receipt."""

import argparse
from functools import partial
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/'replay'), str(HERE.parent/'runtime')]
import witness
import xboxsession
from audit import JournalGuest, wsl
from model import BITS, Scene, controls, encode, frozen, require, schedule, supported
from record import observe, sample, write
from snapshot import fields, transfer


class Trace:
    """Preserve independent breakpoint evidence alongside the seek history."""

    def __init__(self):
        self.rows = []

    def pc(self, *args):
        self.rows.append(dict(pc=args))

    def code(self, *args):
        self.rows.append(dict(code=args))


class Timeline:
    """Append neutral endpoints. Seek by replaying the recorded button intervals."""

    def __init__(self, guest, observe_point, checkpoint):
        self.guest = guest
        self.observe_point = observe_point
        self.checkpoint = checkpoint
        self.origin = guest.frame
        self.points = {}
        self.saves = {}
        self.movie = {}
        self.closed = False

    def inspect(self):
        frame = self.guest.frame
        point = self.observe_point()
        require(point['frame'] == frame, 'observation frame')
        if frame in self.points:
            require(encode(point) == encode(self.points[frame]), f'divergence at {frame}')
        return point

    def save(self):
        frame = self.guest.frame
        require(frame not in self.saves, 'duplicate save')
        pair = self.checkpoint(frame, self.points[frame], None)
        for old in self.saves.values():
            require(pair['node'] == old['node'] and pair['tag'] != old['tag'], 'snapshot alias')
        self.saves[frame] = pair
        self.inspect()

    def start(self):
        require(not self.closed and not self.points, 'already started')
        first = self.inspect()
        initial = Scene(**first['scene'])
        require(0 < initial.tick <= 100000 and initial == Scene().advance(0, initial.tick),
                'scene not neutral')
        self.points[self.origin] = first
        self.save()

    def play(self, pair):
        for command in pair:
            keys = command['buttons']
            require(command['at'] == self.guest.frame, 'unexpected playback position')
            require(self.guest.input(keys) == controls(keys)[0], 'input acknowledgement')
            require(self.guest.status()['input_override'] == controls(keys)[1], 'input ownership')
            self.guest.step(command['until'] - command['at'])

    def append(self, pair):
        require(not self.closed and self.points and self.guest.frame == max(self.points),
                'append away from tail')
        before = self.guest.frame
        prior = Scene(**self.points[before]['scene'])
        expected = schedule(self.origin, 'record')[2*len(self.movie):2*len(self.movie)+2]
        require(len(pair) == 2 and pair == expected, 'unexpected movie interval')
        self.play(pair)
        point = self.inspect()
        current = Scene(**point['scene'])
        require(current.tick > prior.tick and current.held == 0 and
                current.released == current.seen and
                current.seen == prior.seen | (1 << BITS.index(pair[0]['buttons'][0])),
                'unobserved button transition')
        self.points[self.guest.frame] = point
        self.movie[before] = pair

    def seek(self, frame):
        require(not self.closed and type(frame) is int and frame in self.points,
                'unknown or closed target')
        base = max(key for key in self.saves if key <= frame)
        self.guest.status()
        self.checkpoint(base, self.points[base], self.saves[base])
        self.inspect()
        while self.guest.frame < frame:
            self.play(self.movie[self.guest.frame])
            self.inspect()
        require(self.guest.frame == frame, 'seek overshoot')

    def resume(self):
        require(not self.closed and self.guest.frame in self.movie, 'no continuation')
        self.play(self.movie[self.guest.frame])
        self.inspect()


def exercise(timeline):
    """Cross checkpoint boundaries in both directions, replay, extend and branch."""
    origin = timeline.origin
    commands = schedule(origin, 'record')[:8]
    pairs = [commands[i:i+2] for i in range(0, 8, 2)]
    a, b, c, end = [pair[-1]['until'] for pair in pairs]
    timeline.start()
    timeline.append(pairs[0])
    timeline.append(pairs[1])
    timeline.save()
    timeline.append(pairs[2])
    timeline.seek(a)
    timeline.seek(c)
    timeline.seek(b)
    timeline.resume()
    timeline.append(pairs[3])
    timeline.seek(a)
    timeline.resume()
    timeline.seek(end)
    timeline.seek(origin)
    timeline.closed = True
    timeline.play(schedule(origin, 'substitute'))
    alternate = timeline.observe_point()
    original = timeline.points[a]
    require(alternate['frame'] == a and alternate['ram'] != original['ram'] and
            alternate['scene']['digest'] != original['scene']['digest'] and
            alternate['scene']['released'] == 2, 'substitution indistinguishable')


def collect(guest, root, manifest, code, review):
    status = guest.status()
    supported(status)
    frozen(status, guest.generation, 0)
    runtime = status['runtime_instance']
    boot = status['launch_start']
    require(runtime['start_frozen'] and boot['controlled'] and boot['boundary']=='pre_first_instruction'
            and boot['real_time_clock']['fixed'] and boot['eeprom']['pinned'], 'uncontrolled boot')
    fields(status['emulator_identity'], build=status['emulator_build'])
    identity = dict(launch=guest.generation, content=runtime['content'], build=runtime['build'],
                    bridge=status['emulator_build'],
                    machine=status['machine_inputs'], pid=guest.pid, host=manifest['host'],
                    iso=manifest['iso'], size=manifest['size'])
    trace = Trace()
    hits = []
    detector = witness.Witness(guest, trace, partial(observe, hits))
    guest.step(manifest['arm'])
    detector.arm('scene', *code)
    while guest.frame < manifest['origin']:
        detector.step()
    detector.close()
    component, = hits

    def observe_point():
        status = guest.status()
        fields(status['runtime_instance'], emulator_pid=identity['pid'], content=identity['content'],
               launch_id=identity['launch'], build=identity['build'])
        fields(status, machine_inputs=identity['machine'], emulator_build=identity['bridge'])
        fields(status['emulator_identity'], build=identity['bridge'])
        name = f'point-{len(trace.rows):03d}'
        point, epoch = sample(guest, detector, component, root, name, [], review, False)
        point['apu'] = status['apu_continuation']
        trace.rows.append(dict(point=point, epoch=epoch, name=name))
        return point

    def checkpoint(frame, point, saved):
        path = root / f'frame-{frame}.state'
        pair = transfer(guest, frame, path, wsl(path), identity, point, saved)
        trace.rows.append(dict(method='save' if saved is None else 'load', frame=frame, pair=pair))
        return pair

    timeline = Timeline(guest, observe_point, checkpoint)
    exercise(timeline)
    return dict(admissionOnly=True, serverTimeline=False, identity=identity, evidence=trace.rows,
                movie=list(timeline.movie.values()), manifest=manifest)


def run(mode, root, disc, sha256, xbe, arm, origin):
    root, disc, xbe = root.resolve(), disc.resolve(), xbe.resolve()
    require(0 < arm < origin and xboxsession.digest(disc) == sha256, 'inputs')
    code = witness.function(xbe, witness.SCENE)
    manifest = dict(iso=sha256, size=disc.stat().st_size, xbe=xboxsession.digest(xbe),
                    host=xboxsession.HOST, server=xboxsession.MCP, arm=arm, origin=origin)
    journal = root/'journal.jsonl'
    review = mode == 'review'
    if review:
        with journal.open('rb') as stream:
            guest = JournalGuest(stream, disc)
            result = collect(guest, root, manifest, code, True)
            guest.close()
    else:
        require(mode == 'record', 'invalid mode')
        with xboxsession.cold(disc, sha256, root, checkpoint=True) as guest:
            result = collect(guest, root, manifest, code, False)
    result['journalSha256'] = xboxsession.digest(journal)
    write(root/'admission.json', result, review)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('record', 'review'))
    for name in ('root', 'disc', 'xbe'):
        parser.add_argument('--'+name, required=True, type=Path)
    for name in ('arm', 'origin'):
        parser.add_argument('--'+name, required=True, type=int)
    parser.add_argument('--sha256', required=True)
    run(**vars(parser.parse_args()))
