"""Replay a preserved EmuCap journal in memory. No transport or emulator process."""
import json
from pathlib import Path
import re
import sys

from events import criteria
from model import BITS, BUTTONS, PHASES, digest as data_digest, encode, movie, require, schedule
from record import commands_for, play, policy_for, sources

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[3]/'builds/helengine-xbox/xbox/harness'
BUILD = BASE/'iteration/native/Replay'
sys.path.insert(0,str(HERE.parent/'disc'))


def wsl(path):
    name = path.resolve().as_posix()
    return '/mnt/'+name[0].lower()+name[2:] if name[1:3]==':/' else name


class JournalGuest:
    """Consume one exact request and response per guest operation while re-running the checker."""
    def __init__(self,stream,disc):
        self.stream = stream
        self.frame = self.end = 0
        self.index = 1
        args = dict(system='xbox',content_path=wsl(disc))
        self.call('bootstrap')
        response = self.call('launch',dict(args,start_frozen=True,sound=False,display=True,name='xbox_session'))
        self.generation = response['launch_id']
        status = self.status()
        self.pid = status['runtime_instance']['emulator_pid']
        require(self.generation and self.pid>0 and response['launched'] and response['start_frozen']
                and response['xemu_pid']==self.pid,
                'cold launch')
        self.revision = self.call('debug',dict(operation='describe'))['capability_revision']
        self.launch = response
        self.initial = status

    def verify_boot(self, expected):
        launch = self.launch
        require(launch['state']=='frozen' and launch['display'] is True and launch['sound'] is False and
                launch['launch_start']==self.initial['launch_start'],'wrong initial configuration')
        inputs = launch['machine_inputs']
        require(inputs['dvd']['sha256']==expected and
                inputs['dvd']['path']==self.initial['runtime_instance']['content'],'mounted disc mismatch')
        for device in ('dvd','eeprom','hdd'):
            require(self.generation in inputs[device]['path'].split('/'),'reused machine path')
        for device,key in [('hdd','template_sha256'),('eeprom','initial_sha256'),
                           ('mcpx','sha256'),('flash','sha256')]:
            require(inputs[device][key]==self.initial['machine_inputs'][device][key] and
                    re.fullmatch('[0-9a-f]{64}',inputs[device][key]),'machine input mismatch')

    def call(self,method,params=None):
        row = json.loads(self.stream.readline())
        self.index += 1
        require(row['index']==self.index and row['method']==method and
                encode(row['params'])==encode(params or {}) and self.end<=row['startNs']<=row['endNs'],
                f'unmatched MCP call {self.index} {method}')
        self.end = row['endNs']
        reply = row['response']
        if method=='step':
            require(reply['unit']=='frames' and reply['clock']=='nv2a_vblank_guest_time' and
                    reply['start_frame']==self.frame and reply['requested']==params['count'] and
                    reply['end_frame']==self.frame+reply['count'] and reply['state']=='frozen',
                    'step is not bound to current vblank')
        return reply

    def step(self,n):
        r = self.call('step',dict(unit='frames',count=n,cpu='main'))
        require(r['status']=='completed' and r['count']==n,'incomplete advance')
        self.frame += n
        return r

    def status(self):
        r = self.call('status')
        require(r['frame']==self.frame and r['state']=='frozen' and
                r['runtime_instance']['launch_id']==self.generation,'changed generation or boundary')
        return r

    def registers(self):
        return self.call('get_state',dict(cpu='main'))

    def read(self,address,length):
        area = dict(memory_type='cpu',address=address,length=length)
        reply = self.call('read_memory',area)
        require(all(reply[k]==v for k,v in area.items()),'virtual read mismatch')
        data = bytes.fromhex(reply['hex'])
        require(len(data)==length,'short virtual read')
        return data

    def input(self,keys):
        return self.call('debug',dict(operation='set_input',known_capability_revision=self.revision,
                                      arguments=dict(buttons=keys)))

    def reject(self,keys,port):
        return self.call('debug',dict(operation='set_input',known_capability_revision=self.revision,
                                      arguments=dict(buttons=keys,port=port)))

    def close(self):
        reply = self.call('stop',dict(launch_id=self.generation))
        process = reply['processes']['emulator']
        require(reply['stopped'] and reply['launch_id']==self.generation and reply['processes']['completed']
                and process['pid']==self.pid and process['after']=='exited'
                and not self.stream.read(1),'incomplete stop or trailing call')


def input_proof(manifest, movie_hash, baseline, replay, events):
    """Project only observed button masks and links into the audited movie."""
    commands = schedule(manifest['origin'],'record')
    require(data_digest(movie(manifest,commands))==movie_hash and
            len(commands)==2*len(BUTTONS)==len(replay)-1 and replay==baseline,'incomplete recorded input')
    by_id = {e['checkId']:e for e in events if e['type']=='check'}
    checks = {}
    for index,key in enumerate(BUTTONS):
        observations = {}
        for pos,(action,field) in enumerate((('press','held'),('release','released'))):
            n = 2*index+pos
            point = replay[n+1]
            mask = point['scene']['held']
            before,after = (by_id[f'{phase}.{action}.{key}'] for phase in ('record','replay'))
            require(point['frame']==commands[n]['until']==after['frame']+manifest['firstFrame']
                    and mask==(0 if pos else 1<<BITS.index(key))
                    and before['frame']==after['frame'] and before['ok'] and after['ok']
                    and before['evidence']==after['evidence']==dict(kind='digital-button',button=key,
                                                                  observedInGame=True,pressed=not pos),
                    'incomplete button proof for '+key)
            observations[field] = dict(frame=after['frame'],gameMask=mask,recordedEvent=before['id'],
                                       replayedEvent=after['id'])
        checks[key] = dict(checkId=after['checkId'],checkEvent=after['id'],press=True,release=True,
                           replayMatch=True,**observations)
    return dict(requiredKeys=BUTTONS,inputSha256=movie_hash,checks=checks)


def audit(root,policy):
    from media import digest
    import package as disc_package
    import witness
    import xboxsession
    manifest = json.loads((root/'manifest.json').read_bytes())
    require(manifest['probe'] is False and re.fullmatch('[a-z0-9._-]{1,80}',manifest['runId'])
            and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z',manifest['recordedUtc']),
            'probe or invalid run identity')
    require(encode(policy)==encode(policy_for(manifest)) and manifest['criteria']==criteria()
            and manifest['policySha256']==data_digest(encode(policy)),'changed criteria or session')
    require(manifest['producer']=={p.name:digest(root/'producer'/p.name) for p in sources()},
            'changed producer archive')
    disc,xbe = BUILD/'game.iso',BUILD/'default.xbe'
    require(manifest['emulatorSha256']==xboxsession.HOST and manifest['serverSha256']==xboxsession.MCP
            and manifest['contentSha256']==digest(disc) and manifest['xbeSha256']==digest(xbe),
            'host or disc mismatch')
    disc_package.verify(disc,xbe,content=BASE/'pair/Replay/staged-content')
    code = witness.function(xbe,witness.SCENE)
    evidence = {name:digest(root/name) for name in ('manifest.json','movie.json')}
    for name in ('main.exe','main.map'):
        evidence[name] = digest(BUILD/name)
    generations = set()
    pids = set()
    frames,events = [],[]
    baseline = machine = None
    for label in PHASES:
        folder = root/label
        path = folder/'journal.jsonl'
        commands = commands_for(root,manifest,label,evidence['movie.json'])
        with path.open('rb') as stream:
            g = JournalGuest(stream,disc)
            g.verify_boot(manifest['contentSha256'])
            result = play(g,folder,manifest,label,code,commands,baseline,review=True)
            g.close()
        require(g.generation not in generations and g.pid not in pids,'reused launch')
        pids.add(g.pid)
        generations.add(g.generation)
        if label=='record':
            baseline,machine = result['samples'],result['machine']
            require(movie(manifest,result['recorded'])==(root/'movie.json').read_bytes(),'movie not bound to recording')
        require(machine==result['machine'],'different machine inputs or RTC')
        evidence[label] = dict(journal=digest(path),ram={p.name:digest(p) for p in sorted(folder.glob('*.ramz'))})
        steps = [e for e in result['events'] if e['type']=='step']
        first = manifest['firstFrame']
        require(len(steps)==schedule(manifest['origin'],label)[-1]['until']-first,'missing guest image')
        for i,path in enumerate(sorted((folder/'frames').iterdir()),first+1):
            require(path.name==f'{i:06}.png' and not path.is_symlink(),'unexpected frame path')
            frames.append((path,digest(path)))
        require(len(list((folder/'frames').iterdir()))==len(steps),'extra or missing image')
        events.extend(result['events'])
        if label=='replay':
            evidence['digitalInput'] = input_proof(manifest,evidence['movie.json'],baseline,result['samples'],events)
    required = [e['checkId'] for e in events if e['type']=='check']
    require(sorted(required)==sorted(policy['requiredChecks']),'incomplete checks')
    return manifest,frames,sorted(events,key=lambda e:e['t']),evidence
