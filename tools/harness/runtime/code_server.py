"""original Xbox Code MCP over stdio. Keep the current boot alive until the next authorized replay."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'proof'))
from events import LABELS, encode, require


def digest(data):
    """Hash the same binary representation that the recorder writes."""
    return sha256(data).hexdigest()


def media(pair):
    """Map a reviewed build pair to its two bootable discs."""
    return {v:pair/i/'game.iso' for v,i in zip('AB', ('00','01'))}


def recording(manifest, data):
    """Freeze A1 inputs, output hashes and result into the replay identifier."""
    return encode(dict(content=manifest['contentSha256'], inputs=manifest['inputs'],
                       frames=data['frames'], result=data['result']['value']))


def tool(name, description, **fields):
    """Disallow missing or unknown arguments in the advertised MCP schema."""
    return dict(name=name, description=description, inputSchema=dict(
        type='object', properties=fields, required=list(fields), additionalProperties=False))


TOOLS = [
    tool('code_record', 'Cold boot the reviewed original Xbox A and record the Code Iteration route.'),
    tool('code_status', 'Check live launch, frozen frame and HUD result in original Xbox RAM.'),
    tool('code_rerun', 'Replay a recording to its full witnessed boundary with a reviewed ISO.',
         recording_id=dict(type='string'), build_b=dict(type='string'), target=dict(type='integer',minimum=1))
]
REASONS = ('unknown_recording','invalid_target','unreadable_image','unreviewed_media')
PROTOCOL = '2025-06-18'


def rpc(i, method, **params):
    """Create one request for an ordered exchange in the private journal."""
    return dict(jsonrpc='2.0', id=i, method=method, params=params)


def call(i, name, **kwargs):
    """Build the MCP envelope without adding unrequested parameters."""
    return rpc(i, 'tools/call', name=name, arguments=kwargs)


def requests(root, pair, recording_id, target):
    """Canonical client requests. The recording ID comes from the live code_record response."""
    yield rpc(1, 'initialize', protocolVersion=PROTOCOL, capabilities={},
              clientInfo=dict(name='xbox-record',version='1'))
    yield rpc(2, 'tools/list')
    yield call(3, 'code_record')
    yield call(4, 'code_status')
    paths = media(pair)
    args = dict(recording_id=recording_id, build_b=str(paths['B']), target=target)
    changes = [dict(recording_id='0'*64), dict(target=target+1), dict(build_b=str(root/'missing.iso')),
               dict(build_b=str(root/'manifest.json')), dict(build_b=str(paths['A'])), {}, {}]
    for i, change in enumerate(changes):
        yield call(5+2*i, 'code_rerun', **(args | change))
        yield call(6+2*i, 'code_status')


def success(value):
    """Expose the same reply in both MCP structured and text content."""
    return dict(isError=False, structuredContent=value, content=[dict(type='text',text=encode(value).decode())])


class Service:
    """Hold one live original Xbox endpoint until a validated replay or EOF."""
    def __init__(self, root, manifest, pair, reader, writer):
        """Bind the pair, route and channel for exactly one recording session."""
        self.root, self.manifest = root, manifest
        self.reader, self.writer = reader, writer
        self.paths = media(pair)
        self.hashes = dict(A=manifest['contentSha256'], B=manifest['contentBSha256'])
        require(self.hashes['A'] != self.hashes['B'], 'same media')
        self.target = len(manifest['inputs'])
        require(type(manifest['firstFrame']) is int and manifest['firstFrame'] >= 0, 'unexpected initial frame')
        self.generations = set()
        self.rid = self.pending = self.guest = None
        self.file = root/'recording.json'
        self.counts = dict(A=0,B=0)

    def authorize(self, name, args):
        """Reject stale recordings, unknown discs or an invalid target before changing the guest."""
        schema = next((t['inputSchema'] for t in TOOLS if name == t['name']), None)
        require(schema and type(args) is dict and set(args)==set(schema['required']), 'bad request')
        if name == 'code_record':
            require(not self.rid, 'already recorded')
            version, inputs = 'A', self.manifest['inputs']
        else:
            require(name=='code_rerun', 'expected replay')
            require(self.rid and args['recording_id']==self.rid, REASONS[0])
            require(type(args['target']) is int and args['target']==self.target, REASONS[1])
            path = args['build_b']
            require(type(path) is str and Path(path).is_file(), REASONS[2])
            version = next((v for v,p in self.paths.items() if str(p)==path), None)
            require(version is not None, REASONS[3])
            raw = self.file.read_bytes()
            require(digest(raw)==self.rid, 'recording changed')
            inputs = json.loads(raw)['inputs']
        path = self.paths[version]
        require(not path.is_symlink() and digest(path.read_bytes())==self.hashes[version], 'ISO changed')
        label = version+str(self.counts[version]+1)
        require(label == next(iter(LABELS[len(self.generations):]), None), 'unexpected replay order')
        return label, dict(self.manifest, inputs=inputs)

    def status(self):
        """Read the frozen guest again so a previously logged result cannot mask drift."""
        require(self.guest and self.rid, 'missing recording')
        g, log = self.guest, self.log
        status = g.status()
        info = log.data['result']
        raw = bytes.fromhex(info['raw'])
        require(status['frame']-self.manifest['firstFrame']==info['frame']==self.target and status['state']=='frozen'
                and status['runtime_instance']['launch_id']==g.generation
                and g.read(info['address'],len(raw))==raw, 'live guest drift')
        return dict(recording_id=self.rid, generation=g.generation, frame=self.target,
                    state='frozen', label=log.label, image=log.frames[-1]['pngSha256'],
                    result=info['value'], content=self.hashes[log.label[0]], qualification=False)

    def reply(self, req, result):
        """Return the exact JSON-RPC response written to the client."""
        response = dict(jsonrpc='2.0',id=req['id'],result=result)
        self.writer.write(encode(response))
        self.writer.flush()
        return response

    def receive(self):
        """Return only for EOF or a fully validated request for another cold boot."""
        for line in self.reader:
            req = json.loads(line)
            if 'id' not in req:
                continue
            require(req['jsonrpc']=='2.0','bad protocol')
            method = req['method']
            if method=='initialize':
                self.reply(req,dict(protocolVersion=PROTOCOL, capabilities=dict(tools={}),
                                    serverInfo=dict(name='helworks-xbox-code',version='1')))
            elif method=='tools/list':
                self.reply(req,dict(tools=TOOLS))
            elif method=='ping':
                self.reply(req,{})
            elif method=='tools/call':
                p = req['params']
                name, args = p['name'], p.get('arguments',{})
                try:
                    if name=='code_status':
                        require(args=={},'bad request')
                        self.reply(req,success(self.status()))
                        continue
                    pending = self.authorize(name,args)
                except (ValueError,OSError) as err:
                    reason = str(err)
                    response = self.reply(req,dict(isError=True,content=[dict(type='text',text=reason)]))
                    if reason in REASONS and self.guest and self.log.label=='A1':
                        self.log.reject(reason,self.target,req,response)
                    continue
                self.pending, self.req = pending, req
                return
            else:
                self.writer.write(encode(dict(jsonrpc='2.0',id=req['id'],
                                              error=dict(code=-32601,message='Method not found'))))
                self.writer.flush()

    def finish(self, guest, label, log):
        """Commit A1 or report the first image difference before waiting for another request."""
        require(label==log.label==self.label and guest.generation not in self.generations,
                'wrong guest generation')
        self.generations.add(guest.generation)
        self.counts[label[0]] += 1
        self.guest, self.log = guest, log
        require(log.route==self.manifest['inputs'] and len(log.frames)==self.target,'wrong route')
        if label=='A1':
            raw = recording(self.manifest,log.data)
            with self.file.open('xb') as out:
                out.write(raw)
            self.rid = digest(raw)
        status = self.status()
        if label!='A1':
            original = json.loads(self.file.read_bytes())['frames']
            status['firstImage'] = next((a['frame'] for a,b in zip(original,log.frames,strict=True)
                                         if a!=b),None)
        response = self.reply(self.req,success(status))
        if label!='A1':
            log.rerun(self.target,self.req,response)
        self.receive()
        self.guest = None

    def serve(self, run):
        """Run only the cold boots accepted by the request handler."""
        self.receive()
        while self.pending:
            self.label, manifest = self.pending
            self.pending = None
            run(self.root,manifest,self.label,False,self)
            require(self.label[0]+str(self.counts[self.label[0]])==self.label,'missing live endpoint')


def drive(root, manifest, pair, reader, writer):
    """Journal the complete trial and check that rejected calls preserve the live endpoint."""
    n = len(manifest['inputs'])
    initial = requests(root,pair,None,n)
    generations = set()
    with (root/'code.jsonl').open('xb') as journal:
        for i in range(1,19):
            if i==5:
                replay = requests(root,pair,current['recording_id'],n)
                for _ in range(4):
                    next(replay)
            req = next(initial if i<5 else replay)
            writer.write(encode(req))
            writer.flush()
            response = json.loads(reader.readline())
            journal.write(encode(dict(request=req,response=response)))
            journal.flush()
            require(response['jsonrpc']=='2.0' and response['id']==i,'bad Code reply')
            result = response['result']
            if i==1:
                require(result['protocolVersion']==PROTOCOL,'bad initialization')
                writer.write(encode(dict(jsonrpc='2.0',method='notifications/initialized',params={})))
                writer.flush()
            elif i==2:
                require(result['tools']==TOOLS,'unexpected tools')
            elif i in (5,7,9,11):
                reason = REASONS[(i-5)//2]
                require(result==dict(isError=True,content=[dict(type='text',text=reason)]), 'wrong refusal')
            else:
                value = result['structuredContent']
                require(result==success(value),'bad Code response')
                if i%2==0:
                    require(value==current,'live guest changed')
                else:
                    require(value['label']==LABELS[len(generations)] and value['generation'] not in generations
                            and value['frame']==n and value['state']=='frozen','bad boot')
                    generations.add(value['generation'])
                    if i!=3:
                        require(value['recording_id']==current['recording_id'],'changed recording')
                        value.pop('firstImage')
                    current = value


def collect(root, manifest, pair):
    """Drive the Code server over stdio and propagate any collection failure."""
    command = [sys.executable,'-B',str(Path(__file__).resolve()),str(root)]
    with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        try:
            drive(root,manifest,pair,proc.stdout,proc.stdin)
        finally:
            proc.stdin.close()
        require(proc.wait(timeout=60)==0,'Code server failed')


if __name__=='__main__':
    output = sys.stdout.buffer
    with redirect_stdout(sys.stderr):
        import record
        root = Path(sys.argv[1]).resolve(strict=True)
        require(root==record.ROOT.resolve(strict=True)/'proof','wrong run root')
        manifest = json.loads((root/'manifest.json').read_bytes())
        require(manifest['inputs']==record.INPUTS and manifest['firstFrame']==record.FIRST_FRAME
                and manifest['armMenu']==record.WINDOW[0] and manifest['armScene']==record.SCENE_WINDOW[0]
                and manifest['fps']==60 and not manifest.get('probe'), 'unreviewed route')
        Service(root,manifest,record.PAIR,sys.stdin.buffer,output).serve(record.run)
