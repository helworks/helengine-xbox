"""Append canonical events while the Xbox recorder is running."""
from hashlib import sha256
import json
from pathlib import Path
import re
import struct

LABELS = ('A1', 'A2', 'B1', 'B2')
PHASES = ('menu', 'scene')
REJECTIONS = {
    'unknown_recording': ('Gravação desconhecida', 'Unknown recording', 'Grabación desconocida'),
    'invalid_target': ('Quadro inválido', 'Invalid target frame', 'Cuadro inválido'),
    'unreadable_image': ('ISO ilegível', 'Unreadable ISO', 'ISO ilegible'),
    'unreviewed_media': ('Arquivo fora do par', 'File outside the approved pair', 'Archivo ajeno al par'),
}


def require(ok, message):
    """Reject invalid evidence even when Python assertions are disabled."""
    if not ok:
        raise ValueError(message)


def encode(data):
    """Serialize one deterministic UTF-8 journal entry including its terminator."""
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False) + '\n').encode()


def is_hash(value):
    """Recognize lowercase SHA-256 digests from the recorder."""
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


class Log:
    """Bind one launch to the selected route, frame clock and observed memory."""
    def __init__(self, run_dir, manifest, label):
        """Open an exclusive live log or reconstruct expected rows in memory during review."""
        self.label = label
        self.route = manifest['inputs']
        self.fps = manifest['fps']
        self.offset = LABELS.index(label) * len(self.route)
        self.frames = []
        self.phases = {key: {} for key in PHASES}
        self.data = dict(runId=manifest['runId'], label=label, frames=self.frames,
                         phases=self.phases, manifestSha256=sha256(encode(manifest)).hexdigest())
        self.folder = Path(run_dir) / label if run_dir else None
        self.rows = []
        if self.folder:
            (self.folder/'events.jsonl').touch(exist_ok=False)
        self.emit(0, 'menu.start', [], ('Início no menu', 'Start at menu', 'Inicio en el menú'))

    def time(self, completed):
        """Place a frame boundary on the combined four-launch timeline."""
        return round((self.offset + completed) / self.fps, 9)

    def emit(self, frame, operation, args, text=None, evidence=None, **kw):
        """Keep raw arguments private and emit only approved localized text."""
        require(type(frame) is int and 0 <= frame <= len(self.route), 'invalid frame')
        event = dict(id=f'{self.label}.{len(self.rows)+1}', frame=frame-1 if operation == 'step' else frame,
                     t=self.time(max(0, frame-1)), **kw)
        if text:
            check_id = operation if operation.startswith('reject.') else self.label+'.'+operation
            event.update(type='check', checkId=check_id, ok=True,
                         **{k: f'{self.label} · {v}' for k, v in zip(('what','whatEn','whatEs'), text)})
            if evidence:
                event['evidence'] = evidence
        row = dict(runId=self.data['runId'], event=event, raw=dict(operation=operation, args=args))
        self.rows.append(row)
        if self.folder:
            with (self.folder/'events.jsonl').open('ab') as stream:
                stream.write(encode(row))
        return event['id']

    def step(self, frame, buttons, pngSha256):
        """Bind the next input sample and its PNG to a single completed guest frame."""
        require(frame == len(self.frames)+1 and self.route[frame-1] == buttons and is_hash(pngSha256),
                'wrong step, buttons or frame hash')
        self.frames.append(dict(frame=frame, pngSha256=pngSha256))
        self.emit(frame, 'step', [frame, buttons, pngSha256], type='step', buttons=buttons,
                  frameAfter=frame, frames=1, tEnd=self.time(frame))

    def code(self, phase, frame, expectedSha256, actualSha256, bytesCompared):
        """Record agreement between XBE code and the bytes read at the x86 stop."""
        require(is_hash(expectedSha256) and expectedSha256 == actualSha256 and
                type(bytesCompared) is int and bytesCompared > 0, 'code mismatch')
        data = dict(expectedSha256=expectedSha256, actualSha256=actualSha256, bytesCompared=bytesCompared)
        self.phases[phase]['code'] = dict(data, frame=frame)
        self.emit(frame, phase+'.code', [phase, frame, expectedSha256, actualSha256, bytesCompared],
                  ('Código idêntico ao XBE', 'Code matches XBE', 'Código idéntico al XBE'), dict(data, kind='code'))

    def pc(self, phase, frame, value, codeStart, codeEnd):
        """Locate the stopped instruction inside the reviewed function."""
        require(all(type(x) is int for x in (value, codeStart, codeEnd)) and
                0 <= codeStart <= value < codeEnd, 'PC outside code')
        data = dict(value=value, codeStart=codeStart, codeEnd=codeEnd)
        self.phases[phase]['pc'] = dict(data, frame=frame)
        name = ('menu','menu','menú') if phase == 'menu' else ('jogo','game','juego')
        self.emit(frame, phase+'.pc', [phase, frame, value, codeStart, codeEnd],
                  (f'PC no {name[0]}', f'PC in {name[1]}', f'PC en el {name[2]}'), dict(data, kind='pc'))

    def counter(self, phase, frame, value, address, raw):
        """Decode successive little-endian values at the same absolute CPU virtual address."""
        require(type(value) is int and value >= 0, 'invalid counter')
        require(type(address) is int and 0 <= address <= 0x100000000-len(raw), 'counter address')
        if len(raw) == 8 and phase == 'menu':
            require(int(struct.unpack('<d', raw)[0] * 1_000_000) == value, 'menu elapsed')
        else:
            require(raw == value.to_bytes(4,'little'), 'wrong counter value')
        data = self.phases[phase].setdefault('counter', {})
        args = [phase, frame, value, address, raw.hex()]
        if not data:
            first = self.emit(frame, phase+'.before', args, type='note', what=f'Contador inicial · {value}',
                              whatEn=f'Initial counter · {value}', whatEs=f'Contador inicial · {value}')
            data.update(before=value, beforeFrame=frame, beforeEventId=first, address=address, beforeRaw=raw.hex())
            return
        require('after' not in data and value > data['before'] and frame > data['beforeFrame'], 'counter stalled')
        require(data['address'] == address and len(data['beforeRaw']) == len(raw)*2, 'counter moved')
        data.update(after=value, afterFrame=frame, afterEventId=f'{self.label}.{len(self.rows)+1}', afterRaw=raw.hex())
        self.emit(frame, phase+'.counter', args, (f'Contador avançou para {value}', f'Counter advanced to {value}',
                                                 f'Contador avanzó a {value}'), dict(data, kind='counter'))

    def finish(self, frame, value, expected, address, raw):
        """Save the final NUL-terminated HUD text only after checking the complete route."""
        require(len(self.frames) == frame == len(self.route) and type(value) is type(expected) is int
                and value == expected, 'unexpected result')
        require(type(address) is int and 0 <= address <= 0x100000000-len(raw)
                and raw == f'RESULT {value}\0'.encode(), 'wrong HUD text')
        self.data['result'] = dict(frame=frame, value=value, expected=expected, address=address, raw=raw.hex())
        self.emit(frame, 'input', [], ('Comandos conferidos', 'Inputs verified', 'Entradas verificadas'))
        self.emit(frame, 'result', [frame, value, expected, address, raw.hex()],
                  (f'Resultado em memória · {value}', f'Result in memory · {value}', f'Resultado en memoria · {value}'),
                  self.data['result'])
        if self.folder:
            with (self.folder/'observations.json').open('xb') as stream:
                stream.write(encode(self.data))

    def reject(self, kind, frame, request, response):
        """Bind one expected refusal to the still-live A1 guest."""
        require(self.label == 'A1' and self.data['result']['frame'] == frame and
                request['id'] == response['id'] and response['result']['isError'] is True and
                response['result']['content'] == [dict(type='text', text=kind)], 'missing rejection')
        pt, en, es = REJECTIONS[kind]
        self.emit(frame, 'reject.'+kind, [kind, frame, request, response],
                  (pt+' · recusado', en+' · rejected', es+' · rechazado'))

    def rerun(self, frame, request, response):
        """Attach the Code replay acknowledgement to the corresponding launch."""
        require(self.label != 'A1' and self.data['result']['frame'] == frame and
                request['id'] == response['id'] and response['result']['isError'] is False and
                response['result']['structuredContent']['label'] == self.label, 'rerun mismatch')
        self.emit(frame, 'replay', [frame, request, response],
                  ('Reprodução concluída', 'Replay complete', 'Repetición completada'))
