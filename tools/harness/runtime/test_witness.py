"""Xbox code identity tests using in-memory images and xemu replies."""
import struct
import unittest
from unittest.mock import Mock

import witness


PC = 0x11000
CODE = b'\x8b\x41\x08\xc3'
MAP = """ 0001:00000000 ?Update@MenuComponent@@UAEXXZ 0000000000011000 generated.obj
 0001:00000004 ?Other@@QAEXXZ 0000000000011004 generated.obj
"""


def images():
    xbe = bytearray(0x200)
    xbe[:4] = b'XBEH'
    struct.pack_into('<II', xbe, 0x104, 65536, 512)
    struct.pack_into('<II', xbe, 0x11c, 1, 0x10180)
    struct.pack_into('<6I', xbe, 0x180, 4, PC, 8, 512, 8, 0x101c0)
    xbe[0x1c0:0x1c6] = b'.text\0'
    pe = bytearray(512)
    pe[:2] = b'MZ'
    struct.pack_into('<I', pe, 60, 64)
    struct.pack_into('<4sHH', pe, 64, b'PE\0\0', 332, 1)
    struct.pack_into('<H2xH', pe, 84, 96, 0x10b)
    struct.pack_into('<I', pe, 116, 65536)
    struct.pack_into('<8s4I', pe, 184, b'.text', 8, 4096, 8, 512)
    return bytes(xbe) + CODE * 2, bytes(pe) + CODE * 2


class WitnessTests(unittest.TestCase):
    def setUp(self):
        self.event = dict(pc=PC, breakpoint_id=3, address=PC, memory_type='cpu', kind='exec', type='breakpoint_hit',
                          regs={'cpu.eip': PC, 'cpu.ecx': 123})
        self.stop = dict(status='interrupted', reason='debugger_stop', state='frozen', count=0, start_frame=7, end_frame=7)
        self.queue = dict(events=[], dropped=0)
        self.calls = []
        self.g = Mock(frame=7)
        self.g.step.side_effect = self.advance
        self.g.call.side_effect = self.call
        self.g.registers.return_value = {'state': {'cpu.eip': PC, 'cpu.ecx': 123}}
        self.g.read.return_value = CODE
        self.log, self.cb = Mock(), Mock()
        self.w = witness.Witness(self.g, self.log, self.cb)

    def call(self, method, args=None):
        self.calls.append((method, args))
        return dict(set_breakpoint=dict(id=3, kind='exec', memory_type='cpu', start=PC,
                                        end=PC, pause_on_hit=True), poll_events=self.queue,
                    step=self.stop, clear_breakpoint=dict(cleared=3))[method]

    def advance(self, n):
        self.g.frame += n

    def arm(self):
        self.w.arm('menu', PC, CODE)
        self.queue['events'].append(self.event)

    def test_step_across_hit(self):
        self.arm()
        self.assertEqual(self.calls[-1], ('set_breakpoint', dict(kind='exec', memory_type='cpu',
                                                                start=PC, end=PC, pause_on_hit=True)))
        interrupted = self.stop
        self.stop = dict(status='completed', count=1, start_frame=7, end_frame=8, state='frozen')
        self.assertFalse(self.w.step())
        self.assertEqual(self.calls[-1], ('step', dict(unit='frames', count=1, cpu='main')))
        self.stop = dict(interrupted, start_frame=8, end_frame=8)
        self.assertTrue(self.w.step())
        self.assertEqual(self.g.frame, 9)
        self.g.read.assert_called_once_with(PC, 4)
        self.cb.assert_called_once_with('menu', self.g.registers.return_value['state'])
        self.log.pc.assert_called_once_with('menu', 8, PC, PC, PC + 4)
        self.log.code.assert_called_once_with('menu', 8, witness.sha(CODE), witness.sha(CODE), 4)
        self.assertEqual(self.calls[-1], ('clear_breakpoint', {'id': 3}))
        self.w.close()

    def test_stale(self):
        self.queue['events'].append(self.event)
        with self.assertRaises(ValueError):
            self.arm()
        self.assertEqual(len(self.calls), 1)

    def test_relative_hit(self):
        self.w = witness.Witness(self.g, self.log, self.cb, relative_menu=True)
        self.arm()
        self.assertTrue(self.w.step())
        self.assertEqual(self.w.frame_base, 7)
        self.log.pc.assert_called_once_with('menu', 0, PC, PC, PC + 4)
        self.g.read.return_value = struct.pack('<d', 0.25)
        self.w.elapsed(PC)
        self.log.counter.assert_called_once_with('menu', 1, 250000, PC, self.g.read.return_value)

    def test_reject_and_clear(self):
        for change in (lambda: self.event.update(pc=PC+2), lambda: self.queue.update(dropped=1),
                       lambda: self.event['regs'].update({'cpu.ecx': 321}),
                       lambda: self.event.update(kind='read'), lambda: self.queue['events'].clear(),
                       lambda: self.stop.update(reason='host_deadline'),
                       lambda: self.event['regs'].update({'cpu.esp': 0x100040}),
                       lambda: self.event.update(breakpoint_id=4), lambda: self.stop.update(count=1),
                       lambda: self.g.read.configure_mock(return_value=b'xxxx')):
            with self.subTest(change=change):
                self.setUp()
                self.arm()
                change()
                with self.assertRaises(ValueError):
                    self.w.step()
                self.assertEqual(self.calls[-1], ('clear_breakpoint', {'id': 3}))
                self.assertFalse(self.log.mock_calls)
                self.g.step.assert_not_called()

    def test_callback_error(self):
        self.arm()
        self.cb.side_effect = ValueError('invalid component')
        with self.assertRaisesRegex(ValueError, 'invalid component'):
            self.w.step()
        self.assertEqual(self.calls[-1], ('clear_breakpoint', {'id': 3}))
        self.g.step.assert_not_called()

    def test_missing_hit(self):
        self.arm()
        with self.assertRaises(ValueError):
            self.w.close()
        self.assertIsNone(self.w.armed)

    def test_counter(self):
        self.g.read.return_value = b'\x02\x01\0\0'
        self.assertEqual(self.w.counter('scene', PC), 258)
        self.log.counter.assert_called_once_with('scene', 7, 258, PC, b'\x02\x01\0\0')
        with self.assertRaises(ValueError):
            self.w.counter('scene', -1)

    def test_elapsed(self):
        raw = struct.pack('<d', 1.5)
        self.g.read.return_value = raw
        self.assertEqual(self.w.elapsed(PC), 1500000)
        self.log.counter.assert_called_once_with('menu', 7, 1500000, PC, raw)
        self.g.read.return_value = struct.pack('<d', float('nan'))
        with self.assertRaises(ValueError):
            self.w.elapsed(PC)

    def test_link(self):
        xbe, pe = images()
        self.assertEqual(witness._extract(xbe, pe, MAP, witness.MENU), (PC, CODE))
        for invalid in (MAP * 2, MAP.replace('11000', '12000'), ''):
            with self.assertRaises(ValueError):
                witness._extract(xbe, pe, invalid, witness.MENU)
        with self.assertRaises(ValueError):
            witness._extract(xbe, pe[:-1] + b'X', MAP, witness.MENU)

    def test_gain(self):
        loads = bytes(24) + bytes.fromhex('8b48448b49088d4c')
        self.assertEqual(witness.gain(loads+b'\x49\x01'), 3)
        self.assertEqual(witness.gain(loads+b'\x89\x01'), 5)
        for bad in (loads+b'\x49\x02', loads+b'\x09\x01', loads):
            with self.assertRaises(ValueError):
                witness.gain(bad)

    def test_hud(self):
        held = b'REV 1  GAIN 3\0'
        seen = b'RESULT 19\0'
        long_string = struct.pack('<IIIx', 17, len(held)-1, PC+512)
        short_string = struct.pack('<B11sx', (len(seen)-1)*2, seen)
        self.g.read.side_effect = [struct.pack('<I', PC+64), long_string, held,
                                   struct.pack('<I', PC+128), short_string, seen]
        self.assertEqual(self.w.hud(PC), ('REV 1  GAIN 3', 'RESULT 19'))
        self.g.read.assert_called_with(PC+128+witness.TEXT_VALUE+1, len(seen))

    def test_replay(self):
        raw = struct.pack('<I4xQQQI', 19, 2**61, 2**61+3, 3, 0xfeeddead)
        self.g.read.side_effect = [struct.pack('<I', PC+128), raw]
        address, data, fields = self.w.replay(PC)
        self.g.read.assert_called_with(PC+136, 36)
        self.assertEqual(address, PC+136)
        self.assertEqual(data, raw)
        self.assertEqual(fields, dict(tick=19, held=2**61, seen=2**61+3,
                                      released=3, digest=0xfeeddead))


if __name__ == '__main__':
    unittest.main()
