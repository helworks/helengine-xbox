"""Reconcile the live proof log with the retained MCP journal and XBE pair."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re

import sys

from events import LABELS, PHASES, REJECTIONS, Log, encode, require
from media import digest

HERE = Path(__file__).resolve().parent
PAIR = HERE.parents[3]/'builds/helengine-xbox/xbox/harness/pair'
MENU_ELAPSED = 352
SCENE_TICK = 8
BUILDS = PAIR.parent/'iteration/native'
sys.path.insert(0, str(HERE.parent/'runtime'))
sys.path.insert(0, str(HERE.parent/'disc'))
import package as disc_package
import xboxsession
import witness
import code_server


def rows(path):
    """Read the ordered entries without discarding duplicate or failed exchanges."""
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def replay(folder, start):
    """Rebuild expected live records and compare the complete observations document."""
    label = folder.name
    recorded = rows(folder/'events.jsonl')
    log = Log(None, start, label)
    for row in recorded[1:]:
        raw = row['raw']
        op = raw['operation'].split('.')[-1]
        if op == 'input':
            continue  # emitted together with result
        method = log.reject if op in REJECTIONS else {
            'step': log.step, 'pc': log.pc, 'code': log.code, 'before': log.counter,
            'counter': log.counter, 'result': log.finish, 'replay':log.rerun}[op]
        args = list(raw['args'])
        if op in ('before','counter','result'):
            args[-1] = bytes.fromhex(args[-1])
        method(*args)
    require(encode(log.rows) == encode(recorded) and
            encode(log.data) == encode(json.loads((folder/'observations.json').read_bytes())),
            f'{label} events or observations changed')
    tail = ['reject.'+k for k in REJECTIONS] if label == 'A1' else [label+'.replay']
    require([row['event']['checkId'] for row in recorded[-len(tail)-1:]] == [label+'.result',*tail],
            'missing final result or Code acknowledgements')
    return log


def wsl(file):
    """Recover the original absolute WSL path for journal request comparisons."""
    path = file.resolve().as_posix()
    if path[1:3] == ':/':
        path = '/mnt/'+path[0].lower()+path[2:]
    return PurePosixPath(path)


def verify_code(root, start, logs, generations):
    """Check all Code requests, rejected calls, stable guest replies and replay differences."""
    recording = code_server.recording(start, logs['A1'].data)
    require(recording == (root/'recording.json').read_bytes(), 'recording mismatch')
    rid = sha256(recording).hexdigest()
    target = len(start['inputs'])
    requests = code_server.requests(wsl(root), wsl(BUILDS), rid, target)
    for req, pair in zip(requests, rows(root/'code.jsonl'), strict=True):
        i = req['id']
        if i == 1:
            result = dict(protocolVersion=code_server.PROTOCOL, capabilities=dict(tools={}),
                          serverInfo=dict(name='helworks-xbox-code',version='1'))
        elif i == 2:
            result = dict(tools=code_server.TOOLS)
        elif i in (5,7,9,11):
            kind = code_server.REASONS[(i-5)//2]
            result = dict(isError=True,content=[dict(type='text',text=kind)])
            require(logs['A1'].rows[-4+(i-5)//2]['raw']['args'][-2:] == [req,pair['response']],
                    'wrong logged rejection')
        else:
            label = 'A1' if i <= 12 else LABELS[(i-11)//2]
            log = logs[label]
            value = dict(recording_id=rid,generation=generations[label],frame=target,state='frozen',
                         label=label,image=log.frames[-1]['pngSha256'],result=log.data['result']['value'],
                         content=start['contentSha256' if label[0]=='A' else 'contentBSha256'],qualification=False)
            if i in (13,15,17):
                value['firstImage'] = next((a['frame'] for a,b in zip(logs['A1'].frames,log.frames,strict=True)
                                            if a!=b),None)
                require(log.rows[-1]['raw']['args'][-2:] == [req,pair['response']], 'wrong logged replay')
            result = code_server.success(value)
        expected = dict(request=req,response=dict(jsonrpc='2.0',id=i,result=result))
        require(encode(pair) == encode(expected), f'Code RPC mismatch at {i}')


def journal(entries, start, disc, log):
    """Verify the complete private boot, then each exposed step from the first menu stop."""
    route, initial = start['inputs'], start['firstFrame']
    arm_menu, arm_scene = start['armMenu'], start['armScene']
    require([r['method'] for r in entries[:4]] == ['bootstrap','launch','status','debug']
            and entries[-1]['method'] == 'stop', 'expected one cold boot')
    launch = entries[1]['response']
    gen = launch['launch_id']
    boot = entries[2]['response']
    boundary = boot['launch_start']
    path = str(wsl(disc))
    require(entries[1]['params'] == dict(system='xbox',content_path=path,start_frozen=True,
                                         sound=False,display=True,name='xbox_session'), 'wrong disc or launch')
    require(gen and launch['adapter']=='xemu' and launch['connected'] is True
            and boot['runtime_instance']['start_frozen'] is True and boundary['controlled'] is True
            and boundary['boundary']=='pre_first_instruction' and boundary['requested_frozen'] is True
            and launch['launch_start']==boundary and boundary['reset_linear_address']==0xfffffff0
            and boundary['real_time_clock']['fixed'] is True and boundary['eeprom']['pinned'] is True
            and boot['clock_profile']['scheduler']=='precise-icount'
            and boot['frame_step']['boundary']=='nv2a_vblank_guest_time', 'launch boundary')
    runtime_path = launch['runtime_content']
    require(runtime_path.endswith(f'/{gen}/emulators/xemu/media/boot.iso'), 'wrong isolated mount')
    revision = entries[3]['response']['capability_revision']
    reads, hits = {}, []
    buttons = armed = event = None
    interrupted = False
    frame = -initial
    end = 0
    shots = []
    for i, row in enumerate(entries, 2):
        method, p, r = row['method'], row['params'], row['response']
        require(row['index'] == i and end <= row['startNs'] <= row['endNs'], 'MCP order')
        end = row['endNs']
        require(r.get('ok', True) and 'error' not in r, 'MCP rejected request')
        if i <= 3:
            continue
        if method == 'status':
            require(r['runtime_instance']['launch_id']==gen and r['runtime_instance']['content']==runtime_path
                    and r['state']=='frozen' and r['frame']==initial+frame, 'status mismatch')
        elif method == 'debug':
            if i == 5:
                require(p==dict(operation='describe') and revision, 'missing capability description')
                continue
            require(p['known_capability_revision']==revision, 'wrong capability revision')
            if p['operation']=='execution_speed':
                require(i==6 and p['arguments']==dict(mode='unlimited') and r['frame']==0
                        and r['state']=='frozen' and r['execution_speed']['mode']=='unlimited',
                        'unexpected execution speed')
                continue
            require(frame<len(route) and (frame==-initial or frame>=0), 'input outside window')
            expected = [] if frame<0 else route[frame]
            require(buttons!=expected and p['operation']=='set_input'
                    and p['arguments']==dict(buttons=expected)
                    and r==dict(axes={},buttons=expected,port=0,override_engaged=bool(expected),
                                ownership='emucap' if expected else 'native'), 'input mismatch')
            buttons = expected
        elif method == 'step':
            # Private startup calls may be chunked. Once the breakpoint is armed every step is unitary.
            warmup = arm_menu-1-(initial+frame)
            count = min(warmup,300) if warmup>0 else 1
            require(frame<len(route) and p==dict(unit='frames',count=count,cpu='main')
                    and buttons==([] if frame<0 else route[frame]) and not interrupted
                    and r['state']=='frozen' and r['start_frame']==initial+frame, 'step mismatch')
            require(len(shots)==max(0,frame), 'missing preceding screenshot')
            if r['status']=='completed':
                require(r['count']==count and r['clock']=='nv2a_vblank_guest_time', 'VBlank step mismatch')
                require(frame<0 or hits, 'advanced past unobserved menu hit')
                frame += count
            else:
                require(armed and r['status']=='interrupted' and r['reason']=='debugger_stop'
                        and r['count']==0, 'wrong stop')
                interrupted = True
            require(r['end_frame']==initial+frame, 'skipped frame')
        elif method == 'screenshot':
            require(p=={} and frame>0 and not interrupted and r['frame']==initial+frame
                    and r['width']==640 and r['height']==480 and r['format']=='png'
                    and r['sha256']==log.frames[frame-1]['pngSha256'], 'unbound guest screenshot')
            if frame==len(route)==len(shots):
                require(r==shots[-1], 'unstable final screenshot')
            else:
                require(len(shots)==frame-1, 'out-of-sequence screenshot')
            shots.append(r)
        elif method == 'set_breakpoint':
            expected = arm_menu-1-initial if not hits else arm_scene-1
            require(frame==expected and len(hits)<2 and not armed and p['kind']=='exec'
                    and p['pause_on_hit'] and p['memory_type']=='cpu' and p['start']==p['end']
                    and r['id']>0 and all(r[k]==v for k,v in p.items()), 'wrong breakpoint')
            armed = (r['id'], p['start'])
        elif method == 'poll_events':
            require(not event and not r['dropped'], 'lost events')
            if r['events']:
                event, = r['events']
                require(interrupted and armed==(event['breakpoint_id'],event['pc'])
                        and event['type']=='breakpoint_hit' and event['kind']=='exec'
                        and event['memory_type']=='cpu' and event['address']==event['pc'], 'unbound breakpoint')
        elif method == 'get_state':
            require(event and p==dict(cpu='main'), 'unbound register state')
            regs = r['state']
            require(event['pc']==event['regs']['cpu.eip']==regs['cpu.eip']
                    and event['regs']['cpu.ecx']==regs['cpu.ecx']
                    and all(regs[k]==v for k,v in event['regs'].items()), 'wrong registers')
            hits.append((frame,regs))
            interrupted = False
            event = None
        elif method == 'clear_breakpoint':
            require(not interrupted and not event and armed and p['id']==armed[0]
                    and r['cleared']==armed[0], 'breakpoint cleanup')
            armed = None
        elif method == 'read_memory':
            data = bytes.fromhex(r['hex'])
            require(p==dict(memory_type='cpu',address=r['address'],length=len(data))
                    and r==dict(p,hex=data.hex()), 'read range')
            key = (frame,p['address'],len(data))
            require(reads.setdefault(key,data)==data, 'conflicting frozen reads')
        elif method == 'stop':
            require(i==len(entries)+1 and p['launch_id']==r['launch_id']==gen and r['stopped'],
                    'wrong stop')
        else:
            raise ValueError('unexpected MCP tool '+method)
    require(frame==len(route) and not armed and len(hits)==2, 'incomplete launch')
    require(hits[0][0]==0 and hits[1][0]>=arm_scene-1 and len(shots)==len(route)+1, 'wrong menu or scene window')
    return gen, hits, reads, shots[:-1]


def confirm(reads, frame, address, data):
    """Match the exact bytes read from a frozen virtual address."""
    require(reads.get((frame,witness.virtual(address,len(data)),len(data)))==data,
            f'no matching RAM read at frame {frame}, {address:#x}')


class FrozenReads:
    """Expose only exact virtual reads from a single stop to the Xbox HUD decoder."""

    def __init__(self, reads, frame):
        self.reads = reads
        self.frame = frame

    def read(self, address, size):
        """An unrelated matching string cannot substitute for a live pointer chain."""
        raw = self.reads.get((self.frame,address,size))
        require(raw is not None, 'missing Xbox HUD memory read')
        return raw


def check_memory(log, hits, reads, functions):
    """Follow the menu and scene objects from the adjusted ECX pointer and verify the displayed arithmetic."""
    for phase, (frame, regs) in zip(PHASES, hits, strict=True):
        data = log.phases[phase]
        start, code = functions[phase]
        require(data['pc'] == dict(frame=frame, value=start, codeStart=start, codeEnd=start+len(code)) and
                start == regs['cpu.eip'] and data['code']['frame'] == frame and
                data['code']['bytesCompared'] == len(code) and data['code']['expectedSha256'] ==
                sha256(code).hexdigest(), 'wrong code witness')
        confirm(reads, frame, start, code)
        counter = data['counter']
        field, delta = (8,MENU_ELAPSED) if phase == 'menu' else (68,SCENE_TICK)
        pointer = counter['address'] - delta
        for key in ('before','after'):
            confirm(reads, counter[key+'Frame'], (regs['cpu.ecx'] - witness.UPDATE_INTERFACE)+field, pointer.to_bytes(4, 'little'))
            if phase == 'scene':
                confirm(reads, counter[key+'Frame'], (regs['cpu.ecx'] - witness.UPDATE_INTERFACE)+40, (6).to_bytes(4,'little'))
            confirm(reads, counter[key+'Frame'], counter['address'], bytes.fromhex(counter[key+'Raw']))
    result = log.data['result']
    gain = 3 if log.label[0] == 'A' else 5
    require(witness.gain(functions['present'][1]) == gain and counter['afterFrame'] == result['frame']
            and result['value'] == counter['after']*gain+1,
            'wrong arithmetic')
    confirm(reads, result['frame'], *functions['present'])
    state = witness.Witness(FrozenReads(reads,result['frame']), None)
    scene = regs['cpu.ecx'] - witness.UPDATE_INTERFACE
    require(state.hud(scene) == (f'REV 1  GAIN {gain}', f'RESULT {result["value"]}')
            and state.result(scene)==(result['address'], bytes.fromhex(result['raw'])),
            'wrong Xbox HUD or result pointer')


def identical_replays(logs):
    """Compare every guest screenshot from the first menu stop through the result."""
    for version in 'AB':
        first, second = logs[version+'1'].frames, logs[version+'2'].frames
        for a,b in zip(first,second,strict=True):
            require(a == b, f"{version} replay image mismatch at frame {a['frame']}")
    require(logs['A1'].frames != logs['B1'].frames, 'no visual change between discs')


def audit(root, policy):
    """Apply the external build and input policy to four complete cold boots."""
    start = json.loads((root/'manifest.json').read_bytes())
    require(re.fullmatch('[a-z0-9._-]{1,80}',start['runId']) and
            re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z',start['recordedUtc']), 'run identity')
    require(all(type(start[k]) is int and start[k] == policy[k] for k in ('firstFrame','armMenu','armScene'))
            and start['firstFrame'] >= start['armMenu']-1 > 0 and 1 < start['armScene'] < len(start['inputs']), 'wrong initial frame')
    require(start['fps'] == 60 and start['serverSha256'] == xboxsession.MCP
            and start['emulatorSha256'] == xboxsession.HOST, 'unexpected host or timing')
    require(start['contentSha256'] != start['contentBSha256'] and
            all(start[k] == policy[k] for k in ('contentSha256','contentBSha256')) and
            policy['pairSha256'] == digest(PAIR/'pair.json') and
            policy['routeSha256'] == sha256(encode(start['inputs'])).hexdigest(), 'wrong disc pair or input route')
    route = start['inputs']
    require(any(route) and route[0]==[] and all(isinstance(keys,list) and set(keys) <= {'a','b','start','down','up','left','right'}
                               for keys in route), 'unexpected route')
    frames, events, values, generations, logs = [], [], {}, {}, {}
    evidence = {'manifest.json':digest(root/'manifest.json'), 'pairSha256':digest(PAIR/'pair.json')}
    for label in LABELS:
        folder = root/label
        version = label[0]
        output = BUILDS/('00' if version == 'A' else '01')
        disc = code_server.media(BUILDS)[version]
        full = output/'default.xbe'
        require(digest(disc) == start['contentSha256' if version=='A' else 'contentBSha256'], 'changed disc')
        for filename in ('default.xbe','main.exe','main.map'):
            file_hash = digest(output/filename)
            require(policy['products'][version][filename] == file_hash, 'changed native product')
            evidence[f'{version}/{filename}'] = file_hash
        for name in ('journal.jsonl','observations.json'):
            evidence[f'{label}/{name}'] = digest(folder/name)
        log = replay(folder, start)
        entries = rows(folder/'journal.jsonl')
        gen, hits, reads, shots = journal(entries, start, disc, log)
        result = log.data['result']
        raw = bytes.fromhex(result['raw'])
        count = 6 if label == 'A1' else 2
        for i in range(count):
            status, read = entries[-3-2*i], entries[-2-2*i]
            require(status['method'] == 'status' and read['method'] == 'read_memory'
                    and status['response']['frame'] == start['firstFrame'] + result['frame']
                    and read['params'] == dict(memory_type='cpu',address=result['address'],length=len(raw))
                    and read['response']['hex'] == raw.hex(),
                    'live Code endpoint drift')
        generations[label] = gen
        logs[label] = log
        functions = {key:witness.function(full,symbol) for key,symbol in
                     [('menu',witness.MENU), ('scene',witness.SCENE), ('present',witness.PRESENT)]}
        disc_package.verify(disc, full, content=PAIR/version/'staged-content')
        evidence[version+'PresentSha256'] = sha256(functions['present'][1]).hexdigest()
        check_memory(log, hits, reads, functions)
        values[label] = log.data['result']['value']
        events.extend(row['event'] for row in log.rows)
        for file, data, shot in zip(sorted((folder/'frames').iterdir()),log.frames,shots,strict=True):
            require(file.name == f"{data['frame']:04}.png" and not file.is_symlink(), 'wrong PNG sequence')
            require(shot['byte_len']==file.stat().st_size, 'wrong screenshot byte count')
            frames.append((file, data['pngSha256'], shot['rgb']))
    identical_replays(logs)
    require(len(set(generations.values()))==4 and values['A1']==values['A2']!=values['B1']==values['B2']
            and evidence['APresentSha256'] != evidence['BPresentSha256'], 'rerun mismatch')
    verify_code(root, start, logs, generations)
    for name in ('recording.json','code.jsonl'):
        evidence[name] = digest(root/name)
    checks = [e['checkId'] for e in events if e['type']=='check']
    require(sorted(checks) == sorted(policy['requiredChecks']), 'incomplete or duplicate checks')
    return start, frames, sorted(events,key=lambda e:e['t']), values, evidence
