"""Xbox Demo Disc, isolated Linux EmuCap stdio sessions and frozen observations."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import queue
import socket
import subprocess
import threading
import time

MCP = '88c33393f235c85c49333c8a620b71047045b7405fb343fe94c1dd5f41bb8760'
HOST = '0b674e9a32b8025f0aa20b396a4d8ca790dcae55910ed0d7b10b671547dd0ac6'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(obj):
    return json.dumps(obj,separators=(',',':'),sort_keys=True,allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def private_display():
    display = os.environ['DISPLAY']
    pid = int(os.environ['HELWORKS_XVFB_PID'])
    cmd = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
    require(display.startswith(':') and display[1:].isdigit() and display.encode() in cmd
            and any(p.endswith(b'/Xvfb') or p==b'Xvfb' for p in cmd)
            and b'-nolisten' in cmd and b'tcp' in cmd
            and not os.getenv('WAYLAND_DISPLAY') and not os.getenv('PULSE_SERVER')
            and os.getenv('SDL_AUDIODRIVER')=='dummy','expected a private muted Xvfb display')
    return display


class Client:
    """Issue one request at a time, retaining original receipts. Bulk reads retain only hashes."""
    def __init__(self, proc, stream, checkpoint=False):
        self.checkpoint = checkpoint
        self.proc, self.log, self.count = proc,stream,0
        self.inbox = queue.Queue()
        threading.Thread(target=self._reader,daemon=True).start()
        self.rpc('initialize',dict(protocolVersion='2025-06-18',capabilities={},
                                    clientInfo=dict(name='helworks-xbox-code',version='1')))
        self.send(dict(jsonrpc='2.0',method='notifications/initialized',params={}))

    def _reader(self):
        try:
            for line in self.proc.stdout:
                self.inbox.put(json.loads(line))
        finally:
            self.inbox.put(None)

    def send(self, item):
        self.proc.stdin.write(encode(item)+b'\n')
        self.proc.stdin.flush()

    def rpc(self, method, params):
        self.count += 1
        self.send(dict(jsonrpc='2.0',id=self.count,method=method,params=params))
        while True:
            reply = self.inbox.get(timeout=150)
            require(reply is not None,'MCP disconnected')
            if 'id' in reply:
                break
        require(reply.get('id')==self.count and reply.get('jsonrpc')=='2.0','MCP response mismatch')
        require('result' in reply,str(reply.get('error'))[:500])
        return reply['result']

    def call(self, name, args=None, *, negative=False, frame=None):
        require(name in ('bootstrap','launch_plan','launch','status','get_state','debug','step',
                         'read_memory_batch','stop','set_breakpoint','clear_breakpoint',
                         'resume','poll_events','read_memory','screenshot') or
                (self.checkpoint and name in ('save_state','load_state','write_memory')),'unapproved method')
        args = args or {}
        start = time.monotonic_ns()
        result = self.rpc('tools/call',dict(name=name,arguments=args))
        end = time.monotonic_ns()
        if negative:
            require(name=='debug' and args.get('operation')=='set_input' and result.get('isError') is True,'unexpected command success')
            error = json.loads(result['content'][0]['text'])
            data = dict(ok=False,error=error.get('error',error))
            self.log.write(encode(dict(index=self.count,method=name,params=args,startNs=start,endNs=end,
                                       response=data))+b'\n')
            return data
        require(not result.get('isError'),f'{name}: {str(result.get("content"))[:550]}')
        if name=='screenshot':
            from presentation import capture
            pixels,proof = capture(result,frame)
            self.log.write(encode(dict(index=self.count,method=name,params=args,startNs=start,endNs=end,
                                       response=proof))+b'\n')
            return pixels
        data = result.get('structuredContent')
        if data is None:
            data = json.loads(result['content'][0]['text'])
        stored = data
        if name == 'launch' and data.get('launch_id'):
            self.launch_id = data['launch_id']
        if name == 'read_memory_batch':
            stored = dict(data,reads=[{**{k:v for k,v in part.items() if k!='hex'},
                                       'sha256':sha(bytes.fromhex(part['hex']))} for part in data['reads']])
        self.log.write(encode(dict(index=self.count,method=name,params=args,startNs=start,endNs=end,
                                   response=stored))+b'\n')
        return data


class Guest:
    def __init__(self, call, disc, expected, xemu, preview):
        self.call, self.frame = call, 0
        require(disc.is_absolute() and disc.suffix=='.iso' and digest(disc)==expected, 'wrong ISO')
        args = dict(system='xbox',content_path=str(disc))
        call('bootstrap')
        launch = call('launch',dict(args,start_frozen=True,sound=False,display=True,name='xbox_session'))
        status = call('status')
        runtime = status['runtime_instance']
        self.pid = runtime['emulator_pid']
        self.generation = runtime['launch_id']
        argv = Path(f'/proc/{self.pid}/cmdline').read_bytes().split(b'\0')
        require(os.fsencode(xemu) in argv and self.generation==launch['launch_id'],'wrong process')
        self.first_frame = 0
        require(os.environ['ALSA_CONFIG_PATH']=='/dev/null' and not any(Path('/dev/snd').glob('*')) and digest(runtime['content'])==expected,
                'wrong sound backend or mounted image')
        require(status['frame']==self.first_frame and status['state']=='frozen' and runtime['start_frozen']
                and status['launch_start']['controlled'] is True and status['launch_start']['boundary']=='pre_first_instruction'
                and status['launch_start']['real_time_clock']['fixed'] and status['launch_start']['eeprom']['pinned'],'wrong boot')
        self.cpu = (status.get('cpu_targets') or [dict(id='main')])[0]['id']
        desc = call('debug',dict(operation='describe'))
        self.revision = desc['capability_revision']
        if preview:
            call('debug',dict(operation='execution_speed',known_capability_revision=self.revision,
                              arguments=dict(mode='unlimited')))
            require(self.status()['execution_speed']['mode']=='unlimited','host speed limited')

    def status(self):
        s = self.call('status')
        require(s['runtime_instance']['launch_id']==self.generation and s['state']=='frozen'
                and s['frame']==self.frame+self.first_frame,'wrong boundary')
        return s

    def step(self,n):
        require(type(n) is int and n>0,'step count')
        result = self.call('step',dict(unit='frames',count=n,cpu='main'))
        self.frame += n
        require(result['count']==n and result['end_frame']==self.frame and result['start_frame']==self.frame-n and result['status']=='completed' and result['state']=='frozen','step mismatch')
        return result

    def input(self,buttons):
        return self.call('debug',dict(operation='set_input',known_capability_revision=self.revision,
                                      arguments=dict(buttons=buttons)))

    def reject(self,buttons,port):
        return self.call('debug',dict(operation='set_input',known_capability_revision=self.revision,
                                      arguments=dict(buttons=buttons,port=port)),negative=True)

    def registers(self):
        return self.call('get_state',dict(cpu=self.cpu))

    def read(self,address,length):
        require(type(length) is int and 0<length<=65536,'bad read length')
        part = self.call('read_memory',dict(memory_type='cpu',address=address,length=length))
        data = bytes.fromhex(part['hex'])
        require(len(data)==length,'short RAM read')
        return data


@contextmanager
def cold(disc,expected,output,*,preview=False,checkpoint=False,tuned=False,env_overrides=None):
    private_display()
    binary = Path(os.environ['EMUCAP_MCP_BIN'])
    host = Path(os.environ['EMUCAP_XEMU_BIN'])
    require(digest(os.environ['EMUCAP_XEMU_BRIDGE_BIN'])=='e6ed7608a6d59450f15dd010cf00be0fe4b7523b7cd22ae14ef71efab7767a8c','wrong bridge')
    pins = (MCP,HOST)
    overrides = env_overrides or {}
    if tuned:
        pins = ('a4106667876b73800726e1d8e37729120fc943e95b016a9bde7a9429df30b087',
                '7514f19f0717223d8d637e34d6e5586b0c9b5ea4c88a8e9d8ca7d9c65c356905')
        allowed = {'HELWORKS_'+key for key in ('XBOX_RAM','XBOX_CPU','XBOX_GPU','XBOX_TRACE',
                   'DVD_READ','DVD_SEEK','HDD_READ','HDD_WRITE','IO_MODE','IO_RUN_ID',
                   'DVD_READ_BPS','DVD_SEEK_US','HDD_READ_BPS','HDD_WRITE_BPS')}
        require(set(overrides)<=allowed,'unexpected tuning options')
    else:
        require(not overrides and not any(k.startswith(('HELWORKS_IO_', 'HELWORKS_DVD_', 'HELWORKS_HDD_'))
                or k in ('HELWORKS_XBOX_RAM','HELWORKS_XBOX_CPU','HELWORKS_XBOX_GPU','HELWORKS_XBOX_TRACE')
                for k in os.environ),'unexpected tuning in reference session')
    require((digest(binary),digest(host))==pins,'wrong binaries')
    home = Path(os.environ['HOME'])
    require(Path(os.environ['HELWORKS_SWEET_TEMP']) in home.parents,'expected isolated home')
    # run.sh binds this exact private directory from the lease to /tmp to keep the HDD copies private.
    require(Path('/tmp').samefile(home/'tmp'),'missing private socket mount')
    output.mkdir(parents=True)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = sock.getsockname()[1]
    workspace = Path('/tmp')/f'emu-{port}'
    workspace.mkdir(mode=0o700)
    (workspace/'runtime').mkdir(mode=0o700)
    env = dict(os.environ,EMUCAP_NATIVE_RUNTIME_DIR=str(workspace/'runtime'),EMUCAP_PORT=str(port),EMUCAP_EMU_HOME=str(Path('/tmp')/f'emu-{port}'),
               HELWORKS_XBOX_BIN=str(binary.parent))
    env.update(overrides)
    with (output/'mcp.log').open('xb') as log, (output/'journal.jsonl').open('xb') as journal:
        proc = subprocess.Popen([binary],cwd=output,env=env,stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE,stderr=log)
        try:
            client = Client(proc,journal,checkpoint)
            try:
                guest = Guest(client.call,disc,expected,host,preview)
                from presentation import Presentation
                guest.view = Presentation(guest)
                try:
                    yield guest
                finally:
                    guest.view.close()
            finally:
                if hasattr(client,'launch_id'):
                    result = client.call('stop',dict(launch_id=client.launch_id))
                    require(result['stopped'] is True,'stop failed')
        except Exception:
            for f in (Path('/tmp')/f'emu-{port}').rglob('*.log'):
                print(f.name,f.read_text(errors='replace')[-900:],file=__import__('sys').stderr)
            raise
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
            finally:
                proc.stdout.close()
    require(digest(disc)==expected,'ISO changed')
    # The namespace owns these ephemeral sessions, including a 1 GiB HDD per generation.
    if not tuned and workspace.parent==Path('/tmp') and not workspace.is_symlink() and proc.returncode==0:
        import shutil
        shutil.rmtree(workspace)
