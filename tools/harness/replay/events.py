"""Emit the canonical live log, then reproduce each row from raw journals at review."""
from model import BUTTONS, FPS, PHASES, encode, require, schedule

TITLES = {
    'record': ('Gravação','Recording','Grabación'),
    'replay': ('Reprodução','Replay','Reproducción'),
    'substitute': ('B no lugar de A','B instead of A','B en lugar de A'),
    'shift': ('A um quadro depois','A one frame later','A un cuadro después'),
}
TEXT = {
    'boot': ('Início a frio verificado','Cold boot verified','Arranque en frío verificado'),
    'code': ('Código idêntico ao XBE','Code matches the XBE','Código idéntico al XBE'),
    'pc': ('CPU na atualização da cena','CPU in the scene update','CPU en la actualización de la escena'),
    'origin': ('Estado inicial neutro','Neutral initial state','Estado inicial neutro'),
    'bad_button': ('Botão inválido recusado','Invalid button rejected','Botón inválido rechazado'),
    'bad_port': ('Porta inválida recusada','Invalid port rejected','Puerto inválido rechazado'),
    'counter': ('Contador da cena avançou','Scene counter advanced','El contador de la escena avanzó'),
    'record': ('Comandos gravados','Inputs recorded','Entradas grabadas'),
    'replay': ('Estado igual nos 33 pontos','State matches at all 33 checkpoints','Estado igual en los 33 puntos'),
    'substitute': ('Trocar o botão mudou o estado','Changing the button changed the state','Cambiar el botón cambió el estado'),
    'shift': ('O atraso mudou o estado','Input delay changed the state','El retraso cambió el estado'),
}


def criteria():
    required = []
    identity = []
    for label in PHASES:
        keys = ['boot','code','pc','origin','bad_button','bad_port']
        for event in schedule(1,label):
            if event['buttons']:
                button, = event['buttons']
                keys.append('press.'+button)
            else:
                keys.append('release.'+button)
        keys.extend(['counter',label])
        required.extend(label+'.'+key for key in keys)
        identity.append(dict(phase=label, **{k:label+'.'+k for k in ('code','pc','counter')}))
    return dict(id='xbox-restart-replay/1',requiredChecks=required,identity=identity,digitalButtons=BUTTONS)


class Log:
    def __init__(self,folder,manifest,label,review=False):
        self.label = label
        self.run = manifest['runId']
        self.start = manifest['firstFrame']
        self.offset = sum(schedule(manifest['origin'],k)[-1]['until']-self.start
                          for k in PHASES[:PHASES.index(label)])
        self.path = folder/'events.jsonl'
        self.review = review
        self.events = []
        if review:
            self.lines = iter(self.path.read_bytes().splitlines(keepends=True))
        else:
            self.path.touch(exist_ok=False)

    def time(self,frame):
        return round((self.offset+frame)/FPS,9)

    def emit(self,frame,kind,raw,**details):
        absolute = frame
        frame = max(0,frame-self.start)
        event = dict(id=f'{self.label}.{len(self.events)+1}',frame=frame,type=kind,
                     t=self.time(frame if kind=='step' else max(0,frame-1)),**details)
        data = encode(dict(runId=self.run,event=event,sourceFrame=absolute,raw=raw))
        if self.review:
            require(next(self.lines,None)==data,'changed event '+event['id'])
        else:
            with self.path.open('ab') as stream:
                stream.write(data)
        self.events.append(event)
        return event['id']

    def step(self,frame,buttons,png):
        require(frame>self.start,'frame before game')
        self.emit(frame-1,'step',dict(pngSha256=png),buttons=buttons,frameAfter=frame-self.start,
                  frames=1,tEnd=self.time(frame-self.start))

    def check(self,key,frame,raw,evidence=None,text=None):
        title = TITLES[self.label]
        words = [f'{t} · {w}' for t,w in zip(title,text or TEXT[key],strict=True)]
        return self.emit(frame,'check',raw,what=words[0],whatEn=words[1],whatEs=words[2],
                         checkId=self.label+'.'+key,ok=True,**({'evidence':evidence} if evidence else {}))

    def pc(self,phase,frame,value,codeStart,codeEnd):
        require(phase=='scene' and value==codeStart<codeEnd,'scene entry')
        self.check('pc',frame,dict(pc=value),dict(kind='pc',value=value,codeStart=codeStart,codeEnd=codeEnd))

    def code(self,phase,frame,expectedSha256,actualSha256,bytesCompared):
        require(phase=='scene' and expectedSha256==actualSha256 and bytesCompared>0,'scene code')
        self.check('code',frame,dict(sha256=actualSha256),dict(kind='code',expectedSha256=expectedSha256,
                   actualSha256=actualSha256,bytesCompared=bytesCompared))

    def button(self,frame,button,pressed,raw):
        name = button.upper()
        words = (('Pressão','Press','Pulsación') if pressed else ('Soltura','Release','Liberación'))
        return self.check(('press.' if pressed else 'release.')+button,frame,raw,
                          dict(kind='digital-button',button=button,observedInGame=True,pressed=pressed),
                          [word+' · '+name for word in words])

    def close(self):
        if self.review:
            require(next(self.lines,None) is None,'extra events')
