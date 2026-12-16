"""Validate the comparison source using synthetic, in-memory Replay journals."""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

import irq
import native


def encode(data):
    return json.dumps(data).encode()


def rows(name):
    for frame in range(0, 73, 12):
        state = dict(frame=710+frame, regs=dict(eip=frame), ram='f'*64)
        op = 'press.a' if frame else 'origin'
        yield dict(event=dict(checkId=f'{name}.{op}'), raw=dict(sample=state) if frame else state)


class Reference(unittest.TestCase):
    def setUp(self):
        self.events = {name:list(rows(name)) for name in ('record','replay')}

    def check(self, change=False):
        logs = {Path(name)/'events.jsonl': b'\n'.join(map(encode, data))
                for name,data in self.events.items()}
        receipt = encode(dict(logs=[dict(path='../'+p.as_posix(), sha256=irq.sha(d))
                                    for p,d in logs.items()]))
        logs[Path('restartReplay/receipt-full.json')] = receipt
        if change:
            logs[Path('record/events.jsonl')] += b'\n'
        pins = dict(restartReplay=dict(fullReceiptSha256=irq.sha(receipt)))
        with patch.object(Path, 'read_bytes', lambda path: logs[path]):
            return irq.reference(Path(), Path(), 710, pins)

    def test_reference(self):
        self.assertEqual(list(self.check()), list(range(0, 73, 12)))
        with self.assertRaises(ValueError):
            self.check(True)

    def test_missing(self):
        self.events['record'].pop(2)
        with self.assertRaises(ValueError):
            self.check()

    def test_differences(self):
        for item in [dict(regs=dict(eip=4)), dict(ram='0'*64)]:
            self.setUp()
            self.events['replay'][1]['raw']['sample'].update(item)
            with self.assertRaises(ValueError):
                self.check()


class Qualification(unittest.TestCase):
    def test_require_both_compatibility_pins(self):
        common = ['record','--full','--run-id','full']
        for name in ('proofs','save-pin','replay-pin','server','root','disc','xbe','arm','origin',
                     'server-pin','sha256','irq-host','host-pin','stack-pin','build-pin','replay-root'):
            common += ['--'+name,'1']
        keys = ('save-compat','save-compat-pin','replay-compat','replay-compat-pin')
        for missing in keys:
            args = common + [arg for k in keys if k != missing for arg in ('--'+k, '1')]
            with patch.object(native,'approve',return_value={}), self.assertRaisesRegex(ValueError, 'both'):
                native.run(native.parse(args))


if __name__ == '__main__':
    unittest.main()
