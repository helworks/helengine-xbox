"""Exercise only the receipt parser on in-memory fixtures, without applying any changes."""

import json
import unittest
from gate import check_pair, sha


def encode(value):
    return json.dumps(value).encode()


class Gate(unittest.TestCase):
    def setUp(self):
        identity = dict(feature='saveLoad', platform='xbox', runId='synthetic', singleRun=True)
        self.proof = dict(identity, format='helworks-proof-receipt/1', captureVerified=True,
                          checks=[dict(id='test', eventId='observation', ok=True, runId='synthetic')])
        self.receipt = dict(identity, passed=1, total=1)

    def check(self, **overrides):
        full = encode(self.proof)
        receipt = dict(self.receipt, fullReceiptSha256=sha(full))
        public = encode(dict(receipt, **overrides))
        return check_pair('saveLoad', public, full, sha(public))

    def test_shapes(self):
        self.assertEqual(self.check()['total'], 1)
        self.proof.update(mode='full', passed=1, total=1)
        self.assertEqual(self.check()['total'], 1)

    def test_public(self):
        for change in (dict(passed=0), dict(total=True), dict(runId='other'), dict(platform='x360'),
                       dict(feature='restartReplay'), dict(singleRun=False), dict(admissionOnly=False),
                       dict(fullReceiptSha256='a'*64)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(**change)
        with self.assertRaises(ValueError):
            check_pair('saveLoad', b'{}', b'{}', 'bad-pin')

    def test_private(self):
        for change in (dict(passed=0), dict(checks=[]), dict(mode='admission'),
                       dict(captureVerified=False), dict(singleRun=False),
                       dict(relabelledFromAdmission=True)):
            self.setUp()
            self.proof.update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check()

    def test_failed_or_foreign_check(self):
        for change in (dict(ok=False), dict(ok=1), dict(runId='other')):
            self.setUp()
            self.proof['checks'][0].update(change)
            with self.assertRaises(ValueError):
                self.check()


if __name__ == '__main__':
    unittest.main()
