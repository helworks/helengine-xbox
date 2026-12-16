"""Private Xbox preview with a same-generation snapshot and verified native deltas."""
from contextlib import ExitStack
from itertools import groupby
import json
import os
from pathlib import Path
import re
import sys
from time import perf_counter

from edits import HERE, references, changes, target_for
from xboxsession import HOST, cold, digest, require, sha
from witness import Witness, UPDATE_INTERFACE, TICK, function, SCENE, PRESENT
from record import FIRST_FRAME, INPUTS
sys.path.extend(str(HERE.parent/d) for d in ('timeline','replay'))
from snapshot import transfer

BASE = Path(os.environ['HELWORKS_SWEET_TEMP'])


class Observation:
    """Verify the executable at entry and read the rendered result from guest memory."""

    def pc(self,phase,frame,pc,start,end):
        require(phase=='scene' and pc==start and end>start,'bad entry')
        self.hit = frame
        self.address = pc

    def code(self,phase,frame,expected,observed,length):
        require(expected==observed and length>0,'unexpected scene code')

    def capture(self,phase,registers):
        self.entry = registers
        self.scene = registers['cpu.ecx']-UPDATE_INTERFACE

    def observe(self,g,target,end):
        w = Witness(g,self,self.capture)
        w.arm('scene',*target['update'])
        while g.frame<end and w.armed:
            w.step()
        w.close()
        if g.frame<end:
            g.step(end-g.frame)
        g.status()
        require(self.hit==1840,'unexpected Update time')
        require(w.u32(self.scene+40)==6,'Code scene missing')
        tick = w.u32(w.state_address(self.scene)+TICK)
        held,seen = w.hud(self.scene)
        match = re.fullmatch('REV 1  GAIN ([0-9]+)',held)
        require(tick>0 and match and re.fullmatch('RESULT [0-9]+',seen),'invalid HUD')
        require(sha(w.read(*self.code_range(target)))==sha(target['code'][1]),'wrong PresentCode')
        rgb = sha(g.view.rgb()[2])
        return dict(tick=tick,gain=int(match[1]),result=int(seen[7:]),registers=g.registers()['state'],
                    rgb=rgb,entry=self.entry,pc=self.address,hit=self.hit)

    @staticmethod
    def code_range(target):
        pc,body = target['code']
        return pc,len(body)


class Menu:
    """Keep a private machine frozen immediately before Code enters the scene."""

    def __init__(self,stack,disc,expected,source,start):
        self.g = g = stack.enter_context(cold(disc,expected,disc.parent/'cold',preview=True,checkpoint=True))
        self.expected,self.source,self.start = expected,source,start
        g.input([])
        while g.frame<FIRST_FRAME:
            g.step(min(300,FIRST_FRAME-g.frame))
        for buttons,frames in groupby(INPUTS[:start-FIRST_FRAME]):
            g.input(buttons)
            g.step(sum(1 for _ in frames))
        require(g.frame==start,'route mismatch')
        status = g.status()
        runtime = status['runtime_instance']
        require(status['emulator_build']==status['emulator_identity']['build'],'wrong Xbox bridge')
        self.identity = dict(launch=g.generation,content=runtime['content'],build=runtime['build'],
                             bridge=status['emulator_build'],
                             machine=status['machine_inputs'],pid=g.pid,host=HOST,iso=expected,
                             size=disc.stat().st_size)
        self.slot = Path.home()/f'menu-{g.pid}.state'
        self.point = dict(regs=g.registers()['state'])
        self.checkpoint = transfer(g,start,self.slot,str(self.slot),self.identity,self.point)

    def restore(self,target):
        edits = changes(self.source['disc'],target['disc'],self.source['fields'])
        require(edits is not None,'unapproved XBE differences')
        g = self.g
        transfer(g,self.start,self.slot,str(self.slot),self.identity,self.point,self.checkpoint)
        require(g.registers()['state']==self.point['regs'],'changed CPU after restore')
        # Restoring the snapshot rewinds RAM but can leave a translated x86 block
        # from the previous edit. Invalidate it through the debugger on every load.
        if not edits:
            offset,address,size = self.source['fields'][0]
            original = self.source['disc'][offset:offset+size]
            edits = [(address,original,original)]
        for address,old,new in edits:
            require(g.read(address,len(old))==old,'wrong instruction or gain')
            written = g.call('write_memory',dict(memory_type='cpu',address=address,hex=new.hex()))
            require(written['written']==written['input_bytes']==len(new)
                    and written['input_sha256']==sha(new) and g.read(address,len(new))==new,'readback failed')
        return sum(len(row[1]) for row in edits)


def play(stack,menus,run,index,expected,fresh):
    require(re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}',run) and type(index) is int and index>=0
            and type(fresh) is bool,'bad request')
    folder = BASE/run/f'{index:02d}'
    disc,exe = folder/'game.iso',folder/'default.xbe'
    data,rom = disc.read_bytes(),exe.read_bytes()
    require(sha(data)==expected and data.count(rom)==1,'XISO or XBE mismatch')
    target = target_for(data,rom)
    cacheable = target is not None and not fresh
    if target:
        require(target['rom']==sha(rom),'unexpected XBE')
    else:
        target = dict(update=function(exe,SCENE),code=function(exe,PRESENT))
    # A trial starts after the final input and before the first scene update.
    start,end = 1840,1854
    require(FIRST_FRAME==1694 and FIRST_FRAME+len(INPUTS)>=end and
            FIRST_FRAME+max(n for n,keys in enumerate(INPUTS,1) if keys)<start,
            'measure the route again before using the Xbox preview')
    begin = perf_counter()
    with ExitStack() as once:
        if cacheable and menus:
            menu = menus[0]
            size = menu.restore(target)
            mode = 'checkpoint'
        else:
            menu = Menu(stack if cacheable else once,disc,expected,target,start)
            if cacheable:
                menus.append(menu)
            size,mode = 0,'cold'
        g = menu.g
        if 'variable' in target:
            require(int.from_bytes(g.read(target['variable'],4),'little')==target['gain'],'wrong gain')
        ready = perf_counter()
        state = Observation().observe(g,target,end)
        require(digest(disc)==expected,'disc changed during replay')
        return dict(mode=mode,iso=expected,mounted=menu.expected,start=start if mode=='checkpoint' else 0,
                    end=g.frame,routeFrame=g.frame,patchBytes=size,session=g.generation,state=state,
                    restore_s=ready-begin,replay_s=perf_counter()-ready)


if __name__=='__main__':
    with ExitStack() as sessions:
        cache = []
        references()
        print('ready',flush=True)
        for line in sys.stdin:
            print(json.dumps(play(sessions,cache,*json.loads(line))),flush=True)
