"""Offline integration tests with tiny synthetic frames and a stub XBE symbol table."""
from contextlib import ExitStack
from functools import partial
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from io import BytesIO

from PIL import Image

import audit
import xbox_proof
from xbox_proof import package, POLICY
from events import encode, LABELS, Log, PHASES, sha256
from media import digest


def append_call(records, method, params=None, **reply):
    """Append the response at the next private journal index."""
    i = len(records)+2
    records.append(dict(method=method,index=i,startNs=i,endNs=i,params=params or {},response=reply))


def append_read(records, label, frame, offset, raw):
    """Translate the fixture's relative offsets into absolute CPU virtual addresses."""
    area = dict(memory_type='cpu',address=BASE+offset,length=len(raw))
    append_call(records,'read_memory',area,**dict(area,hex=raw.hex()))


BASE = 0x10000


def fixture(root, label, start):
    """Create one deterministic launch and its two instruction stops."""
    folder = root/label
    (folder/'frames').mkdir(parents=True)
    log = Log(root, start, label)
    records = []

    call = partial(append_call,records)
    read = partial(append_read,records,label)

    variant = '00' if label.startswith('A') else '01'
    path = (root/variant/'game.iso').as_posix()
    if path[1:3] == ':/':
        path = '/mnt/'+path[0].lower()+path[2:]
    params = dict(system='xbox',content_path=path)
    call('bootstrap')
    boundary = dict(boundary='pre_first_instruction',controlled=True,requested_frozen=True,
                    reset_linear_address=0xfffffff0,real_time_clock=dict(fixed=True),eeprom=dict(pinned=True))
    mount = f'/isolated/{label}/emulators/xemu/media/boot.iso'
    call('launch',dict(params,start_frozen=True,sound=False,display=True,name='xbox_session'),
         launch_id=label,connected=True,runtime_content=mount,adapter='xemu',launch_start=boundary)
    status = dict(runtime_instance=dict(launch_id=label,content=mount,start_frozen=True))
    call('status',**status,frame=0,state='frozen',launch_start=boundary,
         clock_profile=dict(scheduler='precise-icount'),frame_step=dict(boundary='nv2a_vblank_guest_time'))
    call('debug',dict(operation='describe'),capability_revision='rev')
    initial = start['firstFrame']
    call('debug',dict(operation='set_input',known_capability_revision='rev',arguments=dict(buttons=[])),
         buttons=[],axes={},ownership='native',override_engaged=False,port=0)
    preload = start['armMenu'] - 1
    for start_frame in range(0,preload,300):
        count = min(preload-start_frame,300)
        call('step',dict(unit='frames',count=count,cpu='main'),state='frozen',status='completed',
             clock='nv2a_vblank_guest_time',start_frame=start_frame,end_frame=start_frame+count,count=count)
    for frame, buttons in enumerate(start['inputs'],1):
        if frame > 1 and start['inputs'][frame-2] != buttons:
            call('debug',dict(operation='set_input',known_capability_revision='rev',arguments=dict(buttons=buttons)),
             buttons=buttons,axes={},ownership='emucap' if buttons else 'native',override_engaged=bool(buttons),port=0)
        if frame in (1,3):
            phase = PHASES[(frame-1)//2]
            pc, code = symbols(None, audit.witness.MENU if frame == 1 else audit.witness.SCENE)
            request = dict(kind='exec',start=pc,end=pc,pause_on_hit=True,memory_type='cpu')
            call('poll_events',dropped=0,events=[])
            call('set_breakpoint',request,id=frame,**request)
            if frame == 1:
                for before in range(preload,initial):
                    call('step',dict(unit='frames',count=1,cpu='main'),state='frozen',status='completed',
                         clock='nv2a_vblank_guest_time',start_frame=before,end_frame=before+1,count=1)
                    call('status',**status,frame=before+1,state='frozen')
            call('step',dict(unit='frames',count=1,cpu='main'),state='frozen',status='interrupted',reason='debugger_stop',start_frame=initial+frame-1,end_frame=initial+frame-1,count=0)
            obj = BASE+100+audit.witness.UPDATE_INTERFACE
            call('poll_events',dropped=0,events=[dict(pc=pc,memory_type='cpu',type='breakpoint_hit',kind='exec',address=pc,regs={'cpu.eip':pc,'cpu.ecx':obj},breakpoint_id=frame)])
            call('get_state',dict(cpu='main'),state={'cpu.eip':pc,'cpu.ecx':obj})
            read(frame-1,pc-BASE,code)
            log.pc(phase,frame-1,pc,pc,pc+len(code))
            log.code(phase,frame-1,sha256(code).hexdigest(),sha256(code).hexdigest(),len(code))
            call('clear_breakpoint',dict(id=frame),cleared=frame)
        call('step',dict(unit='frames',count=1,cpu='main'),status='completed',clock='nv2a_vblank_guest_time',start_frame=initial+frame-1,end_frame=initial+frame,count=1,state='frozen')
        file = folder/'frames'/f'{frame:04}.png'
        image = Image.new('RGB',(640,480),(frame%16*12,0,int(variant)*10))
        image.putpixel((0,0),(255,255,255))
        image.save(file)
        shot = dict(frame=initial+frame,width=640,height=480,format='png',byte_len=file.stat().st_size,sha256=digest(file),
                    rgb=sha256(image.tobytes()).hexdigest())
        call('screenshot', **shot)
        log.step(frame,buttons,digest(file))
        if frame > 3 and frame != len(start['inputs']):
            continue
        phase = 'menu' if frame <= 2 else 'scene'
        raw = struct.pack('<d',frame) if phase=='menu' else struct.pack('<I',frame)
        value = frame*1000000 if phase=='menu' else frame
        address = 500 if phase=='menu' else 600
        field,delta = (8,audit.MENU_ELAPSED) if phase=='menu' else (68,audit.SCENE_TICK)
        read(frame,100+field,(BASE+address-delta).to_bytes(4,'little'))
        if phase=='scene':
            read(frame,140,(6).to_bytes(4,'little'))
        read(frame,address,raw)
        log.counter(phase,frame,value,BASE+address,raw)
    call('screenshot', **shot)
    value = frame*(3 if variant=='00' else 5)+1
    read(frame,16,symbols(root/variant/'default.xbe',audit.witness.PRESENT)[1])
    gain = 3 if variant=='00' else 5
    gain_text = f'REV 1  GAIN {gain}\0'.encode()
    raw = f'RESULT {value}\0'.encode()
    for field, obj, ptr, contents in [(0x50,700,200,gain_text), (0x54,800,50,raw)]:
        read(frame,100+field,(BASE+obj).to_bytes(4,'little'))
        read(frame,obj+audit.witness.TEXT_VALUE,struct.pack('<IIIB',33,len(contents)-1,BASE+ptr,0))
        read(frame,ptr,contents)
    log.finish(frame,value,value,BASE+50,raw)
    for _ in range(6 if label=='A1' else 2):
        call('status',**status,frame=initial+frame,state='frozen')
        read(frame,50,raw)
    call('stop',dict(launch_id=label),launch_id=label,stopped=True)
    (folder/'journal.jsonl').write_bytes(b''.join(map(encode,records)))
    return log


def symbols(path, symbol):
    """Identify the fixture XBE's menu, scene and version-specific result functions."""
    if symbol == audit.witness.PRESENT:
        factor = '49' if path.parent.name=='00' else '89'
        return BASE+16, bytes(24)+bytes.fromhex('8b48448b49088d4c'+factor+'01')
    return BASE+(4 if symbol==audit.witness.MENU else 8), b'abcd'


def exchanges(root, start, logs):
    """Bind the simulated launches to a complete Code request and response sequence."""
    code = audit.code_server
    recording = code.recording(start,logs['A1'].data)
    (root/'recording.json').write_bytes(recording)
    rid = sha256(recording).hexdigest()
    count = len(start['inputs'])
    reqs = list(code.requests(audit.wsl(root),audit.wsl(root),rid,count))
    output = BytesIO()
    service = code.Service(root,start,root,BytesIO(b''.join(map(encode,reqs[:2]))),output)
    service.receive()
    for req in reqs[2:]:
        i = req['id']
        if i in (5,7,9,11):
            kind = code.REASONS[(i-5)//2]
            response = service.reply(req,dict(isError=True,content=[dict(type='text',text=kind)]))
            logs['A1'].reject(kind,count,req,response)
        else:
            label = 'A1' if i<=12 else LABELS[(i-11)//2]
            log = logs[label]
            value = dict(recording_id=rid,generation=label,frame=count,state='frozen',label=label,
                         image=log.frames[-1]['pngSha256'],result=log.data['result']['value'],
                         content=digest(service.paths[label[0]]),qualification=False)
            if i in (13,15,17):
                value['firstImage'] = 1 if label.startswith('B') else None
            response = service.reply(req,code.success(value))
            if 'firstImage' in value:
                log.rerun(count,req,response)
    (root/'code.jsonl').write_bytes(b''.join(encode(dict(request=req,response=json.loads(line)))
                                            for req,line in zip(reqs,output.getvalue().splitlines(),strict=True)))


class TestProof(unittest.TestCase):
    """Check a full private-to-public projection and fail closed on modified evidence."""
    steps = 4

    def setUp(self):
        """Bind each isolated fixture to matching test media and policy hashes."""
        stack = ExitStack()
        self.addCleanup(stack.close)
        lease = Path(os.environ['HELWORKS_SWEET_TEMP'])
        self.assertEqual(lease.parent,Path('C:/sweet-temp'))
        self.assertEqual(lease.resolve(strict=True),lease)
        self.root = root = Path(stack.enter_context(TemporaryDirectory(dir=lease)))
        stack.enter_context(patch.object(audit,'PAIR',root))
        stack.enter_context(patch.object(audit,'BUILDS',root))
        stack.enter_context(patch.object(audit.witness,'function',symbols))
        stack.enter_context(patch.object(audit.disc_package,'verify',return_value={}))
        (root/'pair.json').write_bytes(b'{}')
        for name in ('00','01'):
            (root/name).mkdir()
            for filename in ('default.xbe','main.map','main.exe'):
                (root/name/filename).write_bytes(name.encode())
            (root/name/'game.iso').write_bytes(name.encode())
        start = dict(runId='test',firstFrame=1464,armMenu=1450,armScene=3,recordedUtc='2026-12-16T00:00:00Z',fps=60,
                     inputs=[['a'] if i in (2,4) else [] for i in range(1,self.steps+1)],
                     emulatorSha256=audit.xboxsession.HOST, serverSha256=audit.xboxsession.MCP,
                     contentSha256=digest(root/'00/game.iso'),
                     contentBSha256=digest(root/'01/game.iso'))
        (root/'manifest.json').write_bytes(encode(start))
        self.policy = json.loads(POLICY.read_bytes())
        self.policy['products'] = {v:{k:digest(root/d/k) for k in ('default.xbe','main.map','main.exe')}
                                   for v,d in zip('AB',['00','01'])}
        self.policy.update(firstFrame=1464,armMenu=1450,armScene=3,contentSha256=start['contentSha256'],contentBSha256=start['contentBSha256'],
                           pairSha256=digest(root/'pair.json'),routeSha256=sha256(encode(start['inputs'])).hexdigest())
        (root/'policy.json').write_bytes(encode(self.policy))
        stack.enter_context(patch.object(xbox_proof,'POLICY',root/'policy.json'))
        logs = {label:fixture(root,label,start) for label in LABELS}
        exchanges(root,start,logs)

    def test_projection_and_review(self):
        """Round-trip the presentation and reject a substituted receipt."""
        public = self.root/'public'
        notes = self.root/'notes.json'
        readings = {label:dict(pngSha256=digest(self.root/label/f'frames/{self.steps:04}.png'),
                               updates=2,result=7 if label[0]=='A' else 11) for label in LABELS}
        notes.write_bytes(encode(dict(runId='test',frame=self.steps,images=readings)))
        result = package(self.root, public, False, notes)
        self.assertEqual(result['checks'],43)
        self.assertIn('Each final image shows update 2',json.loads((public/'receipt.json').read_bytes())['summaryEn'])
        self.assertEqual(package(self.root, public, True, notes),result)
        hashes = {p.name:digest(p) for p in public.iterdir()}
        self.assertEqual(package(self.root, public, False, notes),result)
        self.assertEqual(hashes,{p.name:digest(p) for p in public.iterdir()})
        old = digest(self.root/'bundle/receipt-full.json')
        with patch.object(xbox_proof,'video',side_effect=ValueError('encoding interrupted')):
            with self.assertRaisesRegex(ValueError,'encoding interrupted'):
                package(self.root,public,False)
        self.assertEqual(digest(self.root/'bundle/receipt-full.json'),old)
        for path in public.glob('*.json'):
            self.assertNotIn(b'sweet-temp',path.read_bytes())
            self.assertNotIn(b'beforeRaw',path.read_bytes())
        (public/'receipt.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'unexpected document'):
            package(self.root, public, True, notes)
        readings['A1']['pngSha256']='0'*64
        notes.write_bytes(encode(dict(runId='test',frame=self.steps,images=readings)))
        with self.assertRaisesRegex(ValueError,'wrong reviewed screenshot'):
            package(self.root, public, True, notes)

    def test_restore_after_install_error(self):
        """A failure to move the second output rolls the previous private and public files back."""
        private, public = self.root/'bundle', self.root/'public'
        work = self.root/'stage'
        (work/'bundle').mkdir(parents=True)
        for target, names in [(private,xbox_proof.PRIVATE), (public,xbox_proof.PUBLIC)]:
            target.mkdir()
            for name in names:
                (target/name).write_bytes(encode(dict(platform='xbox',feature='codeRerun')))
        with self.assertRaises(FileNotFoundError):
            xbox_proof.install(work,private,public)
        xbox_proof.approved_target(private,xbox_proof.PRIVATE)
        xbox_proof.approved_target(public,xbox_proof.PUBLIC)
        self.assertTrue((private/'receipt-full.json').is_file())
        self.assertTrue((public/'receipt.json').is_file())

    def test_bad_input_or_memory(self):
        """Detect a different controller, RAM read, process, PC or guest VBlank clock."""
        path = self.root/'B2/journal.jsonl'
        original = path.read_bytes()
        for key in ('override_engaged','hex','launch_id','cpu.eip','frame'):
            entries = [json.loads(line) for line in original.splitlines()]
            for row in entries:
                target = row['response']
                if key == 'cpu.eip' and row['method']=='get_state':
                    target = target['state']
                if key in target:
                    target[key] = 'changed'
                    break
            path.write_bytes(b''.join(map(encode,entries)))
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit.audit(self.root,self.policy)

    def test_uncontrolled_boot(self):
        """The first instruction, fixed clock and active launch must describe the same stop."""
        path = self.root/'A1/journal.jsonl'
        entries = audit.rows(path)
        original = entries[2]['response']['launch_start']
        for changes in [dict(reset_linear_address=0),dict(controlled=False),dict(requested_frozen=False),
                        dict(real_time_clock=dict(fixed=False))]:
            for index in (1,2):
                entries[index]['response']['launch_start'] = dict(original,**changes)
            path.write_bytes(b''.join(map(encode,entries)))
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError,'launch boundary'):
                audit.audit(self.root,self.policy)

    def test_unrelated_stop(self):
        """An external pause with no matching execution event cannot identify a function."""
        path = self.root/'A2/journal.jsonl'
        entries = audit.rows(path)
        stop = next(r for r in entries if r['method']=='poll_events' and r['response']['events'])
        stop['response']['events'][0]['kind'] = 'read'
        path.write_bytes(b''.join(map(encode,entries)))
        with self.assertRaisesRegex(ValueError,'unbound breakpoint'):
            audit.audit(self.root,self.policy)

    def test_single_early_frame_difference(self):
        """A delayed menu transition must fail even when the endpoint and image count agree."""
        start = json.loads((self.root/'manifest.json').read_bytes())
        logs = {name:audit.replay(self.root/name,start) for name in LABELS}
        audit.identical_replays(logs)
        logs['A2'].frames[0]['pngSha256'] = logs['A2'].frames[1]['pngSha256']
        with self.assertRaisesRegex(ValueError,'A replay image mismatch at frame 1'):
            audit.identical_replays(logs)

    def test_screenshot_binding(self):
        """Frozen guest pixels must match the native screenshot receipt and the preserved PNG."""
        path = self.root/'B1/journal.jsonl'
        original = path.read_bytes()
        for key, value in [('frame',0), ('byte_len',1), ('sha256','0'*64), ('rgb','0'*64)]:
            entries = [json.loads(line) for line in original.splitlines()]
            shot = next(row for row in entries if row['method']=='screenshot')
            shot['response'][key] = value
            path.write_bytes(b''.join(map(encode,entries)))
            with self.subTest(field=key), self.assertRaises(ValueError):
                _, frames, *_ = audit.audit(self.root, self.policy)
                from media import rgb_stream
                rgb_stream(frames,(640,480),None)

    def test_uniform_origin(self):
        """A matching PNG hash alone must not approve a black launch window."""
        from media import rgb_stream
        path = self.root/'A1/frames/0001.png'
        black = Image.new('RGB',(640,480))
        black.save(path)
        with self.assertRaisesRegex(ValueError,'uniform initial'):
            rgb_stream([(path,digest(path),sha256(black.tobytes()).hexdigest())],black.size,None)

    def test_boot_prefix(self):
        """Reject an omitted private launch span even when all public pictures are intact."""
        path = self.root/'A1/journal.jsonl'
        entries = audit.rows(path)
        step = next(row for row in entries if row['method']=='step')
        step['params']['count'] -= 1
        path.write_bytes(b''.join(map(encode,entries)))
        with self.assertRaisesRegex(ValueError, 'step mismatch'):
            audit.audit(self.root,self.policy)

    def test_changed_log(self):
        """Prevent a failed observation from being presented as a pass."""
        path = self.root/'A1/events.jsonl'
        path.write_bytes(path.read_bytes().replace(b'"ok": true',b'"ok": false',1))
        with self.assertRaisesRegex(ValueError,'events or observations'):
            audit.audit(self.root,self.policy)

    def test_changed_rpc(self):
        """Detect replacement of a refusal, status, or replay acknowledgement."""
        path = self.root/'code.jsonl'
        original = path.read_bytes()
        for index, key in ((4,'content'),(5,'structuredContent'),(12,'structuredContent')):
            records = [json.loads(row) for row in original.splitlines()]
            records[index]['response']['result'][key] = None
            path.write_bytes(b''.join(map(encode,records)))
            with self.subTest(index=index), self.assertRaises(ValueError):
                audit.audit(self.root,self.policy)

    def test_missing_png(self):
        """Reject even one missing frame in a repeated launch."""
        path = self.root/'A2/frames/0001.png'
        path.rename(path.with_suffix('.other'))
        with self.assertRaisesRegex(ValueError,'PNG sequence'):
            audit.audit(self.root,self.policy)

    def test_changed_recording(self):
        """Bind the replay identifier to the original inputs and A1 frames."""
        (self.root/'recording.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'recording mismatch'):
            audit.audit(self.root,self.policy)

if __name__ == '__main__':
    unittest.main()
