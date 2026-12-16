"""Small deterministic stand-in for the transport in offline tests."""
from dataclasses import asdict
from functools import lru_cache
from io import BytesIO
import struct
from PIL import Image

from model import BUTTONS, BITS, PHASES, REGS, TRIGGERS, Scene, controls, digest, encode, expected

PC = 0x12000
COMPONENT = 0x13000
STATE = 0x14000
CODE = b'example scene code'


@lru_cache(maxsize=20)
def test_image(held):
    from presentation import Frame
    rgb = bytes([held%256,32,83])*(640*480)
    output = BytesIO()
    Image.frombytes('RGB',(640,480),rgb).save(output,format='PNG')
    pixels = Frame(rgb)
    pixels.png = output.getvalue()
    return pixels,digest(rgb)


class Simulation:
    def __init__(self,label,stream):
        self.stream = stream
        self.index = 1
        self.label = label
        self.pid = 11+PHASES.index(label)
        self.media = f'/generations/{label}/boot.iso'
        self.inputs = dict(hdd=dict(template_sha256='1'*64),eeprom=dict(initial_sha256='2'*64),
                           mcpx=dict(sha256='3'*64),flash=dict(sha256='4'*64))
        self.boot = dict(controlled=True,boundary='pre_first_instruction',
                         real_time_clock=dict(fixed=True),eeprom=dict(pinned=True))
        self.state = Scene()
        self.keys = []
        self.armed = False
        self.sequence = 1
        self.regs = dict.fromkeys(REGS,0)
        self.regs.update({'cpu.eip':PC,'cpu.ecx':COMPONENT+32})

    def rgb(self):
        self.call('screenshot')
        return 640,480,test_image(self.state.held)[0]

    def call(self,method,args=None,negative=False):
        self.index += 1
        params = args or {}
        result = self.reply(method,params)
        stored = result
        if method=='read_memory_batch':
            part = result['reads'][0].copy()
            part['sha256'] = digest(bytes.fromhex(part.pop('hex')))
            stored = dict(result,reads=[part])
        self.stream.write(encode(dict(index=self.index,method=method,params=params,response=stored,
                                      startNs=self.index,endNs=self.index)))
        return result

    def reply(self,method,p):
        frame = self.state.tick
        _,ns,instructions = expected(frame)
        if method=='bootstrap':
            return {}
        if method=='screenshot':
            pixels,rgb = test_image(self.state.held)
            return dict(width=640,height=480,frame=frame,format='png',byte_len=len(pixels.png),
                        sha256=digest(pixels.png),rgb=rgb)
        if method=='launch':
            inputs = dict(self.inputs,dvd=dict(sha256=digest(b'game.iso'),path=self.media))
            for key in ('hdd','eeprom'):
                inputs[key] = dict(inputs[key],path=f'/generations/{self.label}/{key}')
            return dict(launch_id=self.label,launched=True,start_frozen=True,xemu_pid=self.pid,
                        state='frozen',display=True,sound=False,launch_start=self.boot,machine_inputs=inputs)
        if method=='status':
            axes = {k:dict(minimum=0,maximum=32767,neutral=0) for k in TRIGGERS.values()}
            return dict(system='xbox',adapter='xemu-rust-qmp-gdb',state='frozen',frame=frame,
                        runtime_instance=dict(launch_id=self.label,emulator_pid=self.pid,start_frozen=True,
                                              content=self.media),
                        launch_start=self.boot,machine_inputs=self.inputs,
                        input_buttons=dict(implemented=True,buttons=BUTTONS),
                        input_axes=dict(ports=[dict(port=0,axes=axes)],semantics='complete_persistent_controller_state'),
                        input_override=controls(self.keys)[1],clock_profile=dict(scheduler='precise-icount'),
                        scheduler_diagnostics=dict(virtual_ns=ns,instructions=instructions))
        if method=='debug' and p['operation']=='describe':
            return dict(capability_revision='fixture')
        if method=='get_state':
            return dict(state=self.regs)
        if method=='debug' and p['operation']=='set_input':
            self.sequence += 1
            p = p['arguments']
            if 'port' in p:
                reason = ('Xbox input supports only controller port 0 (got 1)' if p['port'] else
                          'unsupported Xbox button: invalid_button; valid: '+', '.join(BUTTONS))
                return dict(ok=False,error=dict(code='bad_params',message='emulator error [bad_params]: '+reason))
            self.keys = p['buttons']
            return controls(self.keys)[0]
        if method=='read_memory':
            data = {PC:CODE,COMPONENT+68:struct.pack('<I',STATE),
                    STATE+8:struct.pack('<I4xQQQI',*asdict(self.state).values())}
            return dict(p,hex=data[p['address']].hex())
        if method=='read_memory_batch':
            area, = p['ranges']
            data = struct.pack('<I',self.state.digest).ljust(area['length'],b'\x00')
            epoch = f'f{frame}#s{self.sequence}'
            return dict(state='frozen',consistency='frozen_boundary',total_bytes=len(data),
                        reads=[dict(area,index=0,hex=data.hex())],
                        boundary=dict(runtime_generation=self.label,stop_epoch=epoch,memory_mapping_epoch=epoch,
                                      clocks=[dict(domain='xbox.nv2a_vblank',value=frame),
                                              dict(domain='qemu.virtual_ns',value=ns)]))
        if method=='set_breakpoint':
            self.armed = True
            return dict(p,id=1)
        if method=='clear_breakpoint':
            self.armed = False
            return dict(cleared=1)
        if method=='poll_events':
            hit = dict(type='breakpoint_hit',kind='exec',memory_type='cpu',address=PC,
                       breakpoint_id=1,pc=PC,regs=self.regs)
            return dict(events=[hit] if self.armed else [],dropped=0)
        if method=='step':
            count = 0 if self.armed else p['count']
            self.state = self.state.advance(1<<BITS.index(self.keys[0]) if self.keys else 0,count)
            return dict(count=count,requested=p['count'],state='frozen',unit='frames',
                        status='interrupted' if self.armed else 'completed',reason='debugger_stop' if self.armed else '',
                        clock='nv2a_vblank_guest_time',start_frame=frame,end_frame=frame+count)
        if method=='stop':
            return dict(launch_id=self.label,stopped=True,
                        processes=dict(completed=True,emulator=dict(pid=self.pid,after='exited')))
        raise ValueError(method)
