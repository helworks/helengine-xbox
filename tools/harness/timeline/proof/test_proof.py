"""Controlled offline checks. Synthetic video and journals exist only in the test lease."""
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

import timeline_audit as audit
import timeline_proof as proof


def candidate(root, data):
    """Supply two distinct compatibility bindings only to the synthetic native reviewer."""
    pins = json.loads(proof.POLICY.read_bytes())['pins']
    cfg = data['candidate']
    args = SimpleNamespace(mode='review', full=True, root=root, irq_host=root, replay_root=root,
                           **{key+'_pin':value for key,value in pins.items() if key!='bridge'})
    cfg.update(irq=dict(binary_sha256=pins['host'],patchset_sha256=pins['stack']),
               bridgeSha256=pins['bridge'], buildSha256=pins['build'], compatibility={},
               build=dict(stack=pins['stack'], server=pins['server'], proofs={}))
    data['identity'] = dict(host=pins['host'])
    for key,feature in [('save','saveLoad'),('replay','restartReplay')]:
        path = root/(key+'.json')
        path.write_bytes(audit.encode(dict(synthetic=feature)))
        pin = audit.digest(path)
        setattr(args,key+'_compat',path)
        setattr(args,key+'_compat_pin',pin)
        cfg['compatibility'][feature] = dict(runId='test-'+key,sha256=pin)
        cfg['build']['proofs'][feature] = dict(publicSha256=pins[key])
    return args


def fixture(root=None):
    cfg = dict(full=True, runId='synthetic', firstFrame=9, origin=80, iso='a'*64, xbe='b'*64)
    data = dict(full=True, singleRun=True, recordedUtc='2026-12-16T00:00:00Z', candidate=cfg,
                recordedDigests=[dict(frame=n,sha256=f'{n:064x}') for n in range(73)],
                runId=cfg['runId'], journalSha256='1'*64, checkpoints=[dict(frame=n) for n in (0,24,48,72)],
                operations=[dict(pc=['scene',9,10,10,14]),dict(code=['scene',9,'d'*64,'d'*64,4])], frames=[])
    for i,(op,n,buttons) in enumerate(audit.route()):
        branch = op == 'substitute'
        rgb = f'{n:064x}'
        png = rgb
        name = f'point-{i:03d}'
        if root:
            image = Image.new('RGB', (640,480), (n*3,int(branch)*200,15))
            path = root/(name+'.png')
            image.save(path)
            rgb, png = sha256(image.tobytes()).hexdigest(), audit.digest(path)
        frame = dict(name=name, frame=80+n, relative=n, operation=op, buttons=buttons, png=png, rgb=rgb)
        data['frames'].append(frame)
        if op == 'advance' and n not in audit.ANCHORS or branch and n < 24:
            continue
        reply = dict(checkpoint_interval=24,checkpoint_used=n//24*24,frames_rerun=n%24,
                     rejected=True,removed=True,checkpoints_removed=4,digest=dict(sha256=f'{n:064x}'))
        scene = dict(tick=n+1, released=2 if branch else (7 if n==72 else 1), digest=n+int(branch))
        point = dict(frame=n+80,scene=scene,ram=scene['digest'])
        data['operations'].append(dict(frame,point=point,response=reply))
    return data


class TimelineTest(unittest.TestCase):
    def test_controls(self):
        policy = json.loads(proof.POLICY.read_bytes())
        rows = audit.controls(fixture(), policy)
        self.assertEqual([(e['target'],e['checkpoint'],e['framesRerun']) for e in rows if e['type']=='seek'],
                         [(12,0,12),(36,24,12),(12,0,12),(48,48,0),(23,0,23),
                          (24,24,0),(25,24,1),(24,24,0),(60,48,12),(72,72,0),(0,0,0)])
        self.assertEqual(len([e for e in rows if e['type']=='step']),96)
        self.assertEqual({e['requirement'] for e in rows if 'requirement' in e},
                         {'record','seekBoth','stateMatch','resume'})

    def test_checkpoint_profile(self):
        policy = json.loads(proof.POLICY.read_bytes())
        for key in ('interval','checkpoints','cleanup','wrong_base'):
            data = fixture()
            rows = data['operations']
            if key == 'interval':
                rows[2]['response']['checkpoint_interval'] = 36
            elif key == 'checkpoints':
                data['checkpoints'] = [dict(frame=n) for n in (0,36,72)]
            elif key == 'cleanup':
                rows[-2]['response']['checkpoints_removed'] = 3
            else:
                seek = next(r for r in rows if r.get('operation')=='seek' and r['relative']==24)
                seek['response'].update(checkpoint_used=0,frames_rerun=24)
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit.controls(data, policy)

    def test_tampering(self):
        policy = json.loads(proof.POLICY.read_bytes())
        for field in ('rgb','frame','buttons','relative','operation','point','name','response'):
            data = fixture()
            row = next(r for r in data['operations'] if r.get('operation')=='seek')
            if field == 'point':
                row[field]['ram'] += 1
            elif field == 'response':
                row[field]['frames_rerun'] = 0
            else:
                data['frames'][50][field] = row[field] = 'changed'
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit.controls(data, policy)
        data = fixture()
        data['admissionOnly'] = True
        with self.assertRaises(ValueError):
            audit.controls(data, policy)

    def test_compatibility_pins(self):
        """Reject swaps even when both the supplied run and the argument are internally consistent."""
        policy = json.loads(proof.POLICY.read_bytes())
        lease = Path(os.environ['HELWORKS_SWEET_TEMP'])
        self.assertEqual(lease.parent,Path('C:/sweet-temp'))
        self.assertEqual(lease.resolve(strict=True),lease)
        with tempfile.TemporaryDirectory(dir=lease) as temp:
            data = fixture()
            args = candidate(Path(temp), data)
            audit.candidate_pins(args,policy)
            audit.verify_candidate(data,args)
            for key in ('save','replay','host','server','stack','build','save_compat','replay_compat'):
                with self.subTest(pin=key), patch.object(args,key+'_pin','0'*64), self.assertRaises(ValueError):
                    audit.candidate_pins(args,policy)
            for key in ('save_compat','replay_compat'):
                path = getattr(args,key)
                original = path.read_bytes()
                path.write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    audit.candidate_pins(args,policy)
                path.write_bytes(original)
            cfg = data['candidate']
            for field in ('bridgeSha256','buildSha256'):
                with patch.dict(cfg,{field:'0'*64}), self.assertRaises(ValueError):
                    audit.verify_candidate(data,args)
            for item in cfg['compatibility'].values():
                with patch.dict(item,sha256='0'*64), self.assertRaises(ValueError):
                    audit.verify_candidate(data,args)
            with patch.dict(cfg['irq'],binary_sha256=audit.native.xboxsession.HOST), self.assertRaises(ValueError):
                audit.verify_candidate(data,args)

    def test_offline_projection(self):
        """Exercise actual codecs and site validators without any live launch."""
        lease = Path(os.environ['HELWORKS_SWEET_TEMP'])
        self.assertEqual(lease.parent,Path('C:/sweet-temp'))
        self.assertEqual(lease.resolve(strict=True),lease)
        with tempfile.TemporaryDirectory(dir=lease) as temp:
            root = Path(temp)
            data = fixture(root)
            (root/'native-full.json').write_bytes(audit.encode(data))
            args = candidate(root, data)
            public = root/'test-output'
            with patch.object(audit.native,'run',return_value=data):
                build = proof.package(args,public,False)
                self.assertEqual(build,proof.package(args,public,True))
                self.assertEqual(build['frames'],111)
                self.assertEqual(build['checks'],20)
                receipt = json.loads((public/'receipt.json').read_bytes())
                for key in ('summary','summaryEn','summaryEs'):
                    for term in ('0027','0028','r2','36','24','IRQ','11'):
                        self.assertIn(term, receipt[key])
                player = json.loads((public/'timeline.json').read_bytes())
                self.assertEqual(player['subject']['timelineProfile']['checkpoints'],[0,24,48,72])
                self.assertEqual(player['subject']['emulatorSha256'],args.host_pin)
                self.assertEqual(receipt['compatibility'],data['candidate']['compatibility'])
                self.assertEqual([e['target'] for e in player['events'] if e['type']=='seek'],
                                 [12,36,12,48,23,24,25,24,60,72,0])
                self.assertNotIn(b'journalSha256',(public/'timeline.json').read_bytes())


if __name__ == '__main__':
    unittest.main()
