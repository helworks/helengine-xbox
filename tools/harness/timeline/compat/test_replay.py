"""Offline compatibility tests, using only the immutable R4 evidence."""
from copy import deepcopy
from unittest import TestCase, main
from unittest.mock import patch

import replay


class CompatibilityTests(TestCase):
    """Check public proof links, every boundary and the complete candidate review path."""

    @classmethod
    def setUpClass(cls):
        """Read the known-good binding once. No emulator or process is created."""
        cls.ref = replay.reference()

    def test_subject(self):
        """Reject changed public pins and substituted media before inspecting a candidate."""
        self.assertEqual(len(self.ref['movie']),32)
        self.assertEqual([m['buttons'][0] for m in self.ref['movie'][::2]],replay.BUTTONS)
        with patch.object(replay,'REPLAY_PIN','0'*64):
            with self.assertRaisesRegex(ValueError,'public receipt'):
                replay.reference()
        with patch.object(replay,'DISC',replay.XBE):
            with self.assertRaisesRegex(ValueError,'media'):
                replay.reference()

    def test_all_boundaries(self):
        """A single altered CPU, RAM hash, clock or game state invalidates the replay."""
        original = self.ref['baseline']
        altered = deepcopy(original)
        rows = altered['samples']
        for n in range(len(rows)):
            rows[n]['ram'] = 'a'*64
            with self.assertRaisesRegex(ValueError,'ram'):
                replay.match(original,altered)
            rows[n] = deepcopy(original['samples'][n])
        for name in ('regs','clock','scene'):
            rows[-1][name] = None
            with self.assertRaisesRegex(ValueError,name):
                replay.match(original,altered)
            rows[-1] = deepcopy(original['samples'][-1])
        altered['frames'][170] = '0'*64
        with self.assertRaisesRegex(ValueError,'PNG'):
            replay.match(original,altered)
        rows.pop()
        with self.assertRaisesRegex(ValueError,'checkpoint'):
            replay.match(original,altered)

    def test_host_pin(self):
        """The old host cannot serve as evidence for a separately pinned binary."""
        pins = dict(host=dict(binary_sha256='a'*64))
        with self.assertRaisesRegex(ValueError,'host pin'):
            replay.verify_launch(dict(host_build=dict(binary_sha256=replay.xboxsession.HOST)),pins)

    def test_journal(self):
        """Recompute RAM and compare every PNG against original calls, without relaunching xemu."""
        folder = replay.ORIGINAL/'replay'
        with (folder/'journal.jsonl').open('rb') as stream:
            guest = replay.JournalGuest(stream,replay.DISC)
            guest.verify_boot(self.ref['manifest']['contentSha256'])
            code = replay.witness.function(replay.XBE,replay.witness.SCENE)
            result = replay.record.play(guest,folder,self.ref['manifest'],'replay',code,self.ref['movie'],
                                        self.ref['baseline']['samples'],review=True)
            guest.close()
        self.assertEqual(replay.point_hashes(self.ref['baseline']['samples']),replay.point_hashes(result['samples']))
        self.assertEqual(len([e for e in result['events'] if e['type']=='step']),415)


if __name__ == '__main__':
    main()
