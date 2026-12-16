"""Offline only. No transport, runtime, private media or emulator needed."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import saveload as sl
from model import expected


class Guest:
    generation = 'B'
    frame = 0
    error = sl.ERROR

    def step(self, count):
        self.frame += count

    def input(self, buttons):
        return sl.n.controls(buttons)[0]

    def registers(self):
        return dict(state=dict.fromkeys(sl.REGS, 0))

    def call(self, method, args):
        assert method == 'load_state' and args['path'].endswith('/A/origin.state')
        text = json.dumps(dict(error=dict(code='bad_state', message=self.error)))
        return dict(isError=True, content=[dict(type='text', text=text)])


def identity(name):
    machine = {device: dict(sha256='disc', template_sha256='hdd', initial_sha256='eeprom')
               for device in ('hdd','eeprom','flash','mcpx')}
    return dict(launch=name, content=name, pid=ord(name), host='host', bridge='bridge',
                build='build', iso='disc', size=100, machine=machine)


class Pilot(unittest.TestCase):
    def exercise(self, corrupt=None):
        g = Guest()
        g.frame = 100
        calls = []
        samples = []
        first = dict(node='hdd', tag='A')
        middle = dict(node='hdd', tag='B')

        def checkpoint(point, saved):
            calls.append((g.frame, saved))
            g.frame = point['scene']['tick']
            return first if g.frame == 100 else middle

        def inspect(keys):
            samples.append((g.frame, keys))
            return dict(scene=dict(tick=g.frame), ram=str(g.frame), apu=len(samples)==corrupt)

        self.assertEqual(sl.repeat(g, checkpoint, inspect), (first,middle))
        self.assertEqual(calls, [(100,None), (124,None), (148,first), (148,first),
                                 (148,middle), (124,first)])
        self.assertEqual(len(samples), 23)
        self.assertEqual(samples[3], samples[17])
        for at in (7,12,18):
            self.assertEqual(samples[1:4]+samples[5:7], samples[at:at+5])

    def test_two_returns(self):
        self.exercise()

    def test_every_observation_matters(self):
        for index in range(1,24):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.exercise(index)

    def fresh(self, ram='same', error=sl.ERROR, changed=False, epoch='f1#s2'):
        guest = Guest()
        guest.error = error
        reads = [('same','f1#s1'), (ram,epoch), ('next','f2#s3')]

        def status(g, _):
            return dict(apu_continuation={}, input_override={}, state='frozen', frame=g.frame,
                        runtime_instance=dict(launch_id='B'), clock_profile=dict(scheduler='precise-icount'),
                        scheduler_diagnostics=dict(virtual_ns=expected(g.frame)[1],
                                                   instructions=expected(g.frame)[2]))

        with patch.object(sl,'boot',return_value=identity('B')), patch.object(sl,'boundary',status), \
                patch.object(sl,'physical',side_effect=reads), \
                patch.object(sl,'validate_pair',side_effect=['pair','changed' if changed else 'pair']):
            return sl.record_b(guest, Path('B'), {}, dict(identity=identity('A'), pair='pair'), True)

    def test_refusal(self):
        result = self.fresh()
        self.assertEqual(result['before'],result['after'])
        self.assertEqual(result['serviceable']['clock'][0],2)

    def test_failed_refusal(self):
        for change in (dict(ram='changed'),dict(error='invalid binding'),dict(changed=True),
                       dict(epoch='f1#s1')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.fresh(**change)

    def test_generation_and_media(self):
        for field in ('launch','pid','content','iso','host'):
            a,b = identity('A'),identity('B')
            b[field] = a[field] if field in ('launch','pid','content') else 'different'
            with self.subTest(field=field), self.assertRaises(ValueError):
                sl.distinct(a,b)


if __name__ == '__main__':
    unittest.main()
