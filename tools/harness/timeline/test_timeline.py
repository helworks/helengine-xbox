"""Offline tests only. No emulation, transport, snapshots or disk writes."""

from dataclasses import asdict
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from experiment import Timeline, exercise
from model import Scene, BITS, controls, digest, encode, schedule
from snapshot import transfer, validate_pair


class Machine:
    def __init__(self):
        self.generation = 'launch-demo'
        self.frame = 2944
        self.scene = Scene().advance(0, 10)
        self.keys = []
        self.saves = {}
        self.loads = []
        self.corrupt = False
        self.observations = 0

    def input(self, keys):
        self.keys = keys
        return controls(keys)[0]

    def status(self):
        return dict(input_override=controls(self.keys)[1])

    def step(self, count):
        self.frame += count
        self.scene = self.scene.advance(sum(1 << BITS.index(k) for k in self.keys), count)

    def point(self):
        self.observations += 1
        scene = asdict(self.scene)
        return dict(frame=self.frame, scene=scene, ram='corrupt' if self.corrupt else digest(encode(scene)))

    def checkpoint(self, frame, point, saved):
        if saved:
            self.loads.append(frame)
            self.frame, self.scene = frame, self.saves[frame]
            return saved
        self.saves[frame] = self.scene
        return dict(node='#block1', tag=str(frame))


class Tests(unittest.TestCase):
    def setUp(self):
        self.g = Machine()
        self.t = Timeline(self.g, self.g.point, self.g.checkpoint)

    def test_route(self):
        exercise(self.t)
        self.assertEqual(self.g.loads, [2944, 2992, 2992, 2944, 2992, 2944])
        self.assertEqual(self.g.observations, 21)
        self.assertEqual(len(self.t.points), 5)
        with self.assertRaises(ValueError):
            self.t.seek(2944)

    def test_divergence(self):
        self.t.start()
        self.g.corrupt = True
        with self.assertRaisesRegex(ValueError, 'divergence'):
            self.t.seek(2944)

    def test_invalid_position(self):
        self.t.start()
        for invalid in (2943, 2945, 2944.0, False):
            with self.assertRaises(ValueError):
                self.t.seek(invalid)
        self.assertEqual(self.g.loads, [])
        self.t.append(schedule(2944, 'record')[:2])
        self.t.seek(2944)
        with self.assertRaisesRegex(ValueError, 'tail'):
            self.t.append(schedule(2944, 'record')[:2])

    def test_foreign_launch(self):
        with self.assertRaisesRegex(ValueError, 'wrong launch'):
            transfer(self.g, 2944, None, None, dict(launch='other'), {}, {'saved': True})

    def test_reject_0026_counter_regression(self):
        self.g.frame = 3124
        reply = dict(cpu={}, frame_counter_continuous=False, control_serviceable=True,
                     backend_round_trip_verified=True, cleanup=dict(rollback_snapshot='deleted'),
                     media_boundary='exact_current_disc_preserved', path='/test', status='completed',
                     state='frozen', format='emucap-xemu-state', launch_id=self.g.generation,
                     frame=3124, scope='same_generation', sha256='pin')
        pair = dict(binding=dict(state=dict(sha256='pin')))
        with patch('snapshot.validate_pair', return_value=pair), \
             patch.object(self.g, 'call', create=True, return_value=reply) as call:
            identity = dict(launch=self.g.generation)
            with self.assertRaisesRegex(ValueError, 'checkpoint changed'):
                transfer(self.g, 2944, None, '/test', identity, dict(regs={}), {'bad': True})
            call.assert_not_called()
            with self.assertRaisesRegex(ValueError, 'unexpected frame'):
                transfer(self.g, 2944, None, '/test', identity, dict(regs={}), pair)
            self.assertEqual(self.g.frame, 3124)
            reply['frame'] = 2944
            transfer(self.g, 2944, None, '/test', identity, dict(regs={}), pair)
            self.assertEqual(self.g.frame, 2944)

    def test_binding(self):
        root = '/private/generations/launch-demo/emulators/xemu'
        content = root+'/media/boot.iso'
        machine = dict(hdd=dict(role='mutable_generation_copy', template_sha256='h'),
                       flash=dict(sha256='f'), mcpx=dict(sha256='m'), eeprom=dict(initial_sha256='e'))
        identity = dict(machine=machine, launch=self.g.generation, content=content,
                        build='mcp', bridge='test', host='host', iso='iso', size=20)
        storage = dict(hdd_path=root+'/machine/hdd.qcow2', eeprom_path=root+'/machine/eeprom.bin',
                       eeprom_hex='00'*256, eeprom_sha256=digest(bytes(256)),
                       snapshot_tag='emucap-'+'x'*26, hdd_node='#block1')
        container = dict(format='emucap-xemu-state', launch_id=self.g.generation, server_build='test',
                         machine_inputs=dict(mcpx_sha256='m', flash_sha256='f',
                                             hdd_template_sha256='h', eeprom_initial_sha256='e'),
                         media=dict(path=content, size=20, sha256='iso'),
                         host_build=dict(binary_sha256='host'), storage=storage)
        data = encode(container)
        medium = dict(scope='file', algorithm='sha256', digest='iso', size=20)
        record = dict(format='emucap-state-binding', version=1,
                      binding=dict(adapter='xemu', system='xbox', content=medium),
                      state=dict(bytes=len(data), sha256=digest(data)), saved_launch_id=self.g.generation)
        side = encode(dict(record, digest=digest(b'emucap-state-binding/1\0' +
                                                 json.dumps(record, separators=(',', ':')).encode())))
        path = Path('unused')
        with patch.object(Path, 'is_symlink', return_value=False), \
             patch.object(Path, 'is_file', return_value=True), patch.object(Path, 'stat') as stat, \
             patch.object(Path, 'read_bytes') as read:
            stat.return_value.st_size = 3
            read.side_effect = [data, side]
            pair = validate_pair(path, 'unused', identity)
            self.assertEqual(pair['node'], '#block1')
            read.side_effect = [data, side]
            with self.assertRaisesRegex(ValueError, 'server_build'):
                validate_pair(path, 'unused', dict(identity, bridge=identity['build']))
            read.side_effect = [data, b'{}']
            with self.assertRaisesRegex(ValueError, 'binding'):
                validate_pair(path, 'unused', identity)
            storage['hdd_path'] = '/foreign'
            read.side_effect = [encode(container), side]
            with self.assertRaisesRegex(ValueError, 'hdd_path'):
                validate_pair(path, 'unused', identity)


if __name__ == '__main__':
    unittest.main()
