"""Run the real capture logic and reviewer against a simulated guest, without starting xemu."""
from contextlib import ExitStack, contextmanager, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import audit
from events import criteria
from fixture import Simulation, PC, CODE
from model import BITS, BUTTONS, CHUNK, PHASES, Scene, digest, encode, movie, schedule
import record
import package as disc_package
import witness
import xbox_proof
import xboxsession


@contextmanager
def simulated_session(disc,expected,folder,preview):
    folder.mkdir()
    with (folder/'journal.jsonl').open('xb') as stream:
        sim = Simulation(folder.name,stream)
        guest = xboxsession.Guest.__new__(xboxsession.Guest)
        guest.call,guest.frame,guest.first_frame,guest.cpu = sim.call,0,0,'main'
        guest.generation,guest.view = folder.name,sim
        sim.call('bootstrap')
        sim.call('launch',dict(system='xbox',content_path=audit.wsl(disc),start_frozen=True,
                               sound=False,display=True,name='xbox_session'))
        guest.status()
        guest.revision = sim.call('debug',dict(operation='describe'))['capability_revision']
        yield guest
        sim.call('stop',dict(launch_id=folder.name))


class Oracle(unittest.TestCase):
    def test_button_links(self):
        manifest = dict(origin=710,firstFrame=679)
        commands = schedule(710,'record')
        recording = digest(movie(manifest,commands))
        points,events = [{}],[]
        for n,command in enumerate(commands):
            key = BUTTONS[n//2]
            held = bool(command['buttons'])
            mask = 1<<BITS.index(key) if held else 0
            points.append(dict(frame=command['until'],scene=dict(held=mask),ram='private'))
            action = 'press' if held else 'release'
            for phase in ('record','replay'):
                events.append(dict(type='check',id=f'{phase}.{n}',checkId=f'{phase}.{action}.{key}',
                                   ok=True,frame=command['until']-679,
                                   evidence=dict(kind='digital-button',button=key,observedInGame=True,pressed=held)))
        result = audit.input_proof(manifest,recording,points,points,events)
        self.assertEqual(list(result['checks']),BUTTONS)
        self.assertEqual(result['checks']['r']['held']['gameMask'],512)
        self.assertNotIn(b'private',encode(result))
        with self.assertRaisesRegex(ValueError,'incomplete recorded input'):
            audit.input_proof(manifest,'0'*64,points,points,events)
        events[-1]['frame'] += 1
        with self.assertRaisesRegex(ValueError,'incomplete button proof'):
            audit.input_proof(manifest,recording,points,points,events)

    def test_rejection_epochs(self):
        record.refusal_epoch(710,'f710#s38','f710#s39')
        record.refusal_epoch(710,'f710#s39','f710#s40')
        for epoch in ('f710#s38','f710#s40','f711#s39','f710#s039'):
            with self.assertRaisesRegex(ValueError,'rejection epoch'):
                record.refusal_epoch(710,'f710#s38',epoch)

    def test_poll_delay(self):
        prior = Scene().advance(0,30)
        self.assertEqual(prior.delay(prior.advance(0,3).advance(1,9),['a']),3)
        with self.assertRaises(ValueError):
            prior.delay(prior.advance(0,12),['a'])
        with self.assertRaises(ValueError):
            prior.delay(prior.advance(2,12),['a'])

    def test_policy(self):
        spec = criteria()
        self.assertEqual(spec['digitalButtons'],BUTTONS)
        self.assertEqual(len(spec['requiredChecks']),100)
        self.assertEqual(len(set(spec['requiredChecks'])),100)


class Bundle(unittest.TestCase):
    def setUp(self):
        lease = Path(os.environ['HELWORKS_SWEET_TEMP'])
        self.assertEqual(lease.parent,Path('C:/sweet-temp'))
        self.assertEqual(lease.resolve(strict=True),lease)
        stack = ExitStack()
        self.addCleanup(stack.close)
        parent = Path(stack.enter_context(TemporaryDirectory(dir=lease)))
        self.root = parent/'simulated'
        build = parent/'media'
        build.mkdir()
        for name in ('default.xbe','game.iso','main.map','main.exe'):
            (build/name).write_bytes(name.encode())
        stack.enter_context(patch.object(record,'RAM',CHUNK))
        stack.enter_context(patch.object(audit,'BUILD',build))
        stack.enter_context(patch.object(record,'BUILD',build))
        stack.enter_context(patch.object(disc_package,'verify',return_value={}))
        stack.enter_context(patch.object(witness,'function',return_value=(PC,CODE)))
        stack.enter_context(patch.object(xboxsession,'cold',simulated_session))
        spec = record.policy_for(dict(origin=3,arm=1,firstFrame=1,emulatorSha256=xboxsession.HOST,
                                      serverSha256=xboxsession.MCP,contentSha256=xboxsession.digest(build/'game.iso'),
                                      xbeSha256=xboxsession.digest(build/'default.xbe')))
        with redirect_stdout(StringIO()):
            record.run(self.root,3,1,False,first_frame=1,policy=spec)
        self.policy = record.policy_for(json.loads((self.root/'manifest.json').read_bytes()))
        policy_file = parent/'test-policy.json'
        policy_file.write_bytes(encode(self.policy))
        stack.enter_context(patch.object(xbox_proof,'POLICY',policy_file))

    def test_full_replay(self):
        public = self.root.parent/'public'
        result = xbox_proof.package(self.root,public,False)
        self.assertEqual(result['checks'],100)
        self.assertEqual(result['frames'],824)
        self.assertEqual(xbox_proof.package(self.root,public,True),result)
        keys = json.loads((public/'receipt.json').read_bytes())['digitalInput']
        self.assertEqual(keys['requiredKeys'],BUTTONS)
        self.assertEqual(keys['inputSha256'],digest((self.root/'movie.json').read_bytes()))
        for path in public.glob('*.json'):
            self.assertNotIn(b'sweet-temp',path.read_bytes())
            self.assertNotIn(b'cpu.eip',path.read_bytes())

    def test_corrupted_ram(self):
        with self.assertRaisesRegex(ValueError,'changed criteria'):
            audit.audit(self.root,dict(self.policy,pins={}))
        journal = self.root/'record/journal.jsonl'
        original = journal.read_bytes()
        journal.write_bytes(original.replace(b'"operation":"set_input"',b'"operation":"other"',1))
        with self.assertRaisesRegex(ValueError,'unmatched MCP call'):
            audit.audit(self.root,self.policy)
        journal.write_bytes(original)
        image = self.root/'record/frames/000002.png'
        png = image.read_bytes()
        image.write_bytes(png+b'\0')
        with self.assertRaisesRegex(ValueError,'screenshot receipt'):
            audit.audit(self.root,self.policy)
        image.write_bytes(png)
        (self.root/'record/origin.ramz').write_bytes(bytes(4))
        with self.assertRaisesRegex(ValueError,'compressed block'):
            audit.audit(self.root,self.policy)

    def test_edited_movie(self):
        path = self.root/'movie.json'
        data = json.loads(path.read_bytes())
        data['events'][0]['buttons'] = ['b']
        path.write_bytes(encode(data))
        with self.assertRaisesRegex(ValueError,'movie'):
            audit.audit(self.root,self.policy)

    def test_probes_are_not_proof(self):
        for name,option in [('locate',dict(locate=True)),('shift',dict(probe_shift=True))]:
            output = self.root.parent/name
            with redirect_stdout(StringIO()):
                record.run(output,32,1,False,**option)
            self.assertFalse((output/'movie.json').exists())
            self.assertFalse(list((output/'record/frames').iterdir()))
            with self.assertRaisesRegex(ValueError,'probe'):
                audit.audit(output,self.policy)


if __name__=='__main__':
    unittest.main()
