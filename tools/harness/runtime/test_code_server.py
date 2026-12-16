"""Exercise the actual stdio loop with an in-memory guest and private fixture files."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import code_server as code
from events import Log, encode

ORIGIN = 780


class Guest:
    """Represent a frozen xemu endpoint for the stdio test without launching a guest."""
    def __init__(self,label,value):
        """Assign a distinct generation and initialize the memory read count."""
        self.generation = 'generation-'+label
        self.value = value
        self.reads = 0

    def status(self):
        """Return the raw xemu clock after two completed steps."""
        return dict(frame=ORIGIN+2,state='frozen',runtime_instance=dict(launch_id=self.generation))

    def read(self,address,length):
        """Check the absolute result address and return its little-endian guest's HUD bytes."""
        raw = f'RESULT {self.value}\0'.encode()
        code.require((address,length)==(0x10,len(raw)),'wrong result read')
        self.reads += 1
        return raw


def run(root,manifest,label,probe,live):
    """Complete a two-step in-memory launch and answer live endpoint requests."""
    log = Log(root,manifest,label)
    log.step(1,[], 'a'*64)
    log.step(2,['a'], label[0].lower()*64)
    value = 4 if label[0]=='A' else 6
    log.finish(2,value,value,0x10,f'RESULT {value}\0'.encode())
    guest = Guest(label,value)
    guest.reads = 0
    live.finish(guest,label,log)
    code.require(guest.reads==(6 if label=='A1' else 2),'missing live read')


class CodeTest(unittest.TestCase):
    """Exercise actual Code stdio with a simulated original Xbox guest."""
    def setUp(self):
        """Keep all fixture discs and logs under the assigned private lease."""
        lease = Path(os.environ['HELWORKS_SWEET_TEMP'])
        self.assertEqual(lease.parent,Path('C:/sweet-temp'))
        self.assertEqual(lease.resolve(strict=True),lease)
        tmp = tempfile.TemporaryDirectory(dir=lease)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for v,p in code.media(self.root).items():
            p.parent.mkdir(parents=True)
            p.write_bytes(v.encode())
        for label in code.LABELS:
            (self.root/label).mkdir()
        self.manifest = dict(inputs=[[],['a']],fps=60,firstFrame=ORIGIN,runId='test',contentSha256=code.digest(b'A'),
                             contentBSha256=code.digest(b'B'))
        (self.root/'manifest.json').write_bytes(encode(self.manifest))

    def test_stdio(self):
        """Verify the journal sequence, image differences and all rejection events."""
        with subprocess.Popen([sys.executable,'-B',__file__,'--fixture',str(self.root)],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
            try:
                code.drive(self.root,self.manifest,self.root,proc.stdout,proc.stdin)
            finally:
                proc.stdin.close()
            self.assertEqual(proc.wait(timeout=10),0)
        journal = [json.loads(line) for line in (self.root/'code.jsonl').read_bytes().splitlines()]
        rid = code.digest((self.root/'recording.json').read_bytes())
        self.assertEqual([r['request'] for r in journal],list(code.requests(self.root,self.root,rid,2)))
        self.assertEqual([journal[i-1]['response']['result']['structuredContent']['firstImage']
                          for i in (13,15,17)], [None,2,2])
        for label in code.LABELS:
            rows = [json.loads(line)['raw'] for line in (self.root/label/'events.jsonl').read_bytes().splitlines()]
            expected = ['reject.'+r for r in code.REASONS] if label=='A1' else ['replay']
            self.assertEqual([row['operation'] for row in rows[-len(expected):]],expected)

    def test_route(self):
        """The first public step completes the neutral menu hit before the first press."""
        from record import route
        buttons = route((25,90), ['a:5:9','a:20:24'])
        self.assertEqual([i for i,v in enumerate(buttons,1) if v],
                         [5,6,7,8,9,20,21,22,23,24])
        for invalid in (['a:1:5'], ['a:3:91'], ['a:5:8','a:8:9']):
            with self.assertRaises(ValueError):
                route((25,90), invalid)

    def test_public_window(self):
        """Exercise the recorder with simulated stops before the first and 25th public steps."""
        from contextlib import nullcontext
        from unittest.mock import Mock, patch, call
        import record

        guest = Mock(frame=0)
        guest.status.side_effect = lambda: {'frame':guest.frame}
        guest.step.side_effect = lambda count: setattr(guest, 'frame', guest.frame+count)
        guest.view.rgb.return_value = (1, 1, b'abc')
        guest.registers.return_value = {'state': {'cpu.eip':0x10000, 'cpu.ecx':0x23020}}
        guest.call.side_effect = self.reply
        guest.read.return_value = b'1234'
        self.next_poll = []
        route = record.route((25,40), ['a:5:9','a:20:24'])
        manifest = dict(self.manifest, firstFrame=559, armMenu=560, armScene=25, inputs=route)
        linked = dict.fromkeys(('menu','scene','present'), (0x10000, b'1234'))
        with patch.object(record,'cold',return_value=nullcontext(guest)), \
                patch.object(record,'read_code',return_value=linked), \
                patch.object(record,'observe',return_value=4), \
                patch.object(record,'finish',return_value=(13,0x100,b'RESULT 13\0')):
            record.run(self.root, manifest, 'A1', False)
        self.assertEqual(guest.input.call_args_list, [call([]),call(['a']),call([]),call(['a']),call([])])
        self.assertEqual(guest.frame,599)
        self.assertEqual(guest.view.rgb.call_count,41)
        data = json.loads((self.root/'A1/observations.json').read_bytes())
        self.assertEqual([data['phases'][k]['pc']['frame'] for k in ('menu','scene')], [0,24])
        self.assertEqual(len(data['frames']),40)

    def reply(self, method, args=None):
        """Return one matching event for each simulated debugger stop."""
        if method == 'poll_events':
            events, self.next_poll = self.next_poll, []
            return dict(events=events, dropped=0)
        if method == 'set_breakpoint':
            return dict(args,id=3)
        if method == 'clear_breakpoint':
            return dict(cleared=3)
        self.assertEqual(method, 'step')
        self.next_poll = [dict(pc=0x10000, address=0x10000, kind='exec', memory_type='cpu',
                               type='breakpoint_hit', breakpoint_id=3,
                               regs={'cpu.eip':0x10000,'cpu.ecx':0x23020})]
        frame = getattr(self, 'next_frame', 559)
        self.next_frame = 583
        return dict(status='interrupted',reason='debugger_stop',count=0,state='frozen',
                    start_frame=frame,end_frame=frame)

    def test_probe_retry(self):
        """A missed scene can restore the menu only in the retained generation."""
        from unittest.mock import Mock, patch, call
        import record

        folder = self.root/'A1/frames'
        folder.mkdir()
        guest = Mock(frame=560, generation='fixture')
        guest.view.rgb.return_value = (1,1,b'abc')
        snapshot = dict(status='completed',state='frozen',frame=560,launch_id='fixture',
                        path=str(folder.parent/'menu.state'),sha256='a'*64)
        guest.call.side_effect = [snapshot,snapshot]
        objects = {'menu':0x23000}
        w = Mock(g=guest)
        w.read.return_value = bytes(8)
        w.u32.return_value = 6
        w.state_address.return_value = 0x40000
        def advance():
            guest.frame += 1
            if w.arm.call_count == 2 and guest.frame == 564:
                objects.update(scene=0x30000)
        w.step.side_effect = advance
        inputs = record.route((5,7), ['a:2:4'])
        with patch.object(record,'finish',return_value=(19,0x100,b'RESULT 19\0')):
            record.measure(w, objects, {'scene':(0x21000,b'code')}, folder, inputs, 5, [1], [inputs])
        self.assertEqual(guest.call.call_args_list,
                         [call(name,dict(path=snapshot['path'])) for name in ('save_state','load_state')])
        self.assertEqual(guest.frame,566)
        self.assertEqual(w.arm.call_count,2)
        self.assertEqual(w._clear.call_count,1)

    def test_changed_media_record_and_drift(self):
        """Reject an invalid target, changed input bytes or a stale memory observation."""
        s = code.Service(self.root,self.manifest,self.root,None,None)
        s.rid = code.digest(b'{}')
        s.file.write_bytes(b'{}')
        s.generations.add('first')
        s.counts['A'] = 1
        disc = s.paths['A']
        args = dict(recording_id=s.rid,build_b=str(disc),target=2)
        for wrong in (True,1,0,2.0):
            with self.assertRaisesRegex(ValueError,'invalid_target'):
                s.authorize('code_rerun',dict(args,target=wrong))
        s.file.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'recording changed'):
            s.authorize('code_rerun',args)
        s.file.write_bytes(encode(dict(inputs=self.manifest['inputs'])))
        args['recording_id'] = s.rid = code.digest(s.file.read_bytes())
        disc.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'ISO changed'):
            s.authorize('code_rerun',args)
        s.guest = Guest('A1',5)
        s.log = Log(None,self.manifest,'A1')
        s.log.step(1,[], 'a'*64)
        s.log.step(2,['a'],'a'*64)
        s.log.finish(2,4,4,0x10,b'RESULT 4\0')
        with self.assertRaisesRegex(ValueError,'live guest drift'):
            s.status()


if __name__=='__main__':
    if sys.argv[1:2]==['--fixture']:
        root = Path(sys.argv[2])
        manifest = json.loads((root/'manifest.json').read_bytes())
        code.Service(root,manifest,root,sys.stdin.buffer,sys.stdout.buffer).serve(run)
    else:
        unittest.main()
