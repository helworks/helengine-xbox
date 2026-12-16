"""Canonical original Xbox input movie and independent HarnessState oracle."""
from dataclasses import dataclass
from hashlib import sha256
import json

BUTTONS = 'a b x y white black start back up down left right l r lstick rstick'.split()
BITS = 'a b x y white black lstick rstick l r up down left right start back'.split()
TRIGGERS = {'l':'left_trigger', 'r':'right_trigger'}
PHASES = ['record','replay','substitute','shift']
WIDTH = 12
FPS = 60
CHUNK = 65536
RAM = 64*1024*1024
REGS = {'cpu.'+k for k in 'eax ecx edx ebx esp ebp esi edi eip eflags cs ss ds es fs gs'.split()}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(value):
    return (json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)+'\n').encode()


def digest(data):
    return sha256(data).hexdigest()


def schedule(origin, label):
    require(type(origin) is int and origin>0 and label in PHASES,'route')
    keys = BUTTONS if label in PHASES[:2] else ['b' if label=='substitute' else 'a']
    result = []
    for index,key in enumerate(keys):
        start = origin+index*2*WIDTH
        result.append(dict(at=start+int(label=='shift'),until=start+WIDTH,buttons=[key]))
        result.append(dict(at=start+WIDTH,until=start+2*WIDTH,buttons=[]))
    return result


def movie(manifest, commands):
    require(commands == schedule(manifest['origin'],'record'), 'recorded order')
    return encode(dict(version=1,platform='xbox',boot='pre_first_instruction',port=0,
                       binding=digest(encode(manifest)),origin=manifest['origin'],events=commands))


def controls(keys):
    axes = {TRIGGERS[k]:32767 for k in keys if k in TRIGGERS}
    owner = 'emucap' if keys else 'native'
    return (dict(port=0,buttons=keys,axes=axes,override_engaged=bool(keys),ownership=owner),
            dict(buttons=keys or None,axes=axes if keys else None,engaged=bool(keys),ownership=owner))


def supported(status):
    require(status['system']=='xbox' and status['adapter']=='xemu-rust-qmp-gdb' and
            status['input_buttons']['implemented'] is True and status['input_buttons']['buttons']==BUTTONS,
            'unreviewed Xbox button inventory')
    axes = status['input_axes']
    port, = axes['ports']
    require(port['port']==0 and axes['semantics']=='complete_persistent_controller_state' and
            all(port['axes'][k]==dict(minimum=0,maximum=32767,neutral=0) for k in TRIGGERS.values()),
            'unreviewed trigger semantics')


def expected(frame):
    insns = (frame*1_000_000_000//FPS+7)//8
    return [frame,insns*8,insns]


def frozen(status,generation,frame):
    diag = status['scheduler_diagnostics']
    clock = [status['frame'],diag['virtual_ns'],diag['instructions']]
    require(status['runtime_instance']['launch_id']==generation and status['state']=='frozen' and
            status['clock_profile']['scheduler']=='precise-icount' and clock==expected(frame),
            f'unexpected frozen clock at {frame}')
    return clock


@dataclass(frozen=True)
class Scene:
    """Simulate the game's FNV transition per Update, independent of vblank count."""
    tick: int = 0
    held: int = 0
    seen: int = 0
    released: int = 0
    digest: int = 2166136261

    def advance(self,mask,count):
        state = self
        for _ in range(count):
            tick = state.tick+1
            value = state.digest
            for word in (mask & 0xffffffff,mask>>32,tick):
                value = ((value^word)*16777619)&0xffffffff
            state = Scene(tick,mask,state.seen|mask,state.released|(state.held & ~mask),value)
        return state

    def delay(self,actual,keys):
        mask = 1 << BITS.index(keys[0]) if keys else 0
        count = actual.tick-self.tick
        require(mask!=self.held and 0<count<=256,'no valid input interval')
        delays = [n for n in range(count) if self.advance(self.held,n).advance(mask,count-n)==actual]
        require(len(delays)==1, f'unobserved or ambiguous transition to {keys} at tick {actual.tick}')
        return delays[0]


def compare(label, samples, baseline):
    """Compare entire observations, keeping per-launch IDs and stop epochs outside them."""
    require(len(samples)==len(schedule(samples[0]['frame'],label))+1,'missing checkpoints')
    end = Scene(**samples[-1]['scene'])
    require(end.held==0 and end.released==end.seen,'unreleased controls')
    if label in PHASES[:2]:
        require(end.seen==65535,'missing digital button')
    if label=='replay':
        require(encode(samples)==encode(baseline),'checkpoint mismatch on cold replay')
    if label in PHASES[2:]:
        require(samples[0]==baseline[0],'negative control started in different state')
        for i in (1,2):
            require(samples[i]['ram']!=baseline[i]['ram'] and
                    samples[i]['scene']['digest']!=baseline[i]['scene']['digest'],
                    f'{label} did not distinguish input at checkpoint {i}')
