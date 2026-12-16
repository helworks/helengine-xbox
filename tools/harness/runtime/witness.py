"""Xbox x86 code identity from the XBE, its matching PE and linker map."""
from pathlib import Path
import re
import struct

from xboxsession import require, sha

MENU = '?Update@MenuComponent@'
SCENE = '?Update@HarnessSceneComponent@'
PRESENT = '?PresentCode@HarnessSceneComponent@'
IMAGE_BASE = 0x10000
TEXT_VALUE = 0x40
UPDATE_INTERFACE = 32
TICK = 8
STATE_FIELDS = struct.Struct('<I4xQQQI')


def virtual(address, size):
    """Check a complete non-null x86 guest virtual interval."""
    require(size > 0 and 0 < address < address + size <= 1 << 32, 'invalid Xbox virtual interval')
    return address


def _xbe_text(xbe):
    """Locate one executable .text section using XBE virtual header pointers."""
    require(len(xbe) >= 0x124 and xbe[:4] == b'XBEH', 'invalid Xbox image')
    base, headers = struct.unpack_from('<II', xbe, 0x104)
    count, table = struct.unpack_from('<II', xbe, 0x11c)
    require(base == IMAGE_BASE and 0 < count < 32 and table >= base + 0x124
            and table - base + count * 56 <= headers <= len(xbe), 'invalid XBE section table')
    found = []
    for i in range(count):
        flags, va, size, start, length, name = struct.unpack_from('<6I', xbe, table-base+i*56)
        require(base <= name < base + headers, 'invalid XBE name')
        end = xbe.index(b'\0', name - base, headers)
        if xbe[name-base:end] == b'.text':
            require(flags & 4 and headers <= start and start + length <= len(xbe)
                    and 0 < length <= size, 'invalid XBE code')
            found.append((virtual(va, length), xbe[start:start + length]))
    require(len(found) == 1, 'missing or ambiguous XBE code')
    return found[0]


def _pe_text(pe):
    """Map the linked PE32 raw .text section to its preferred Xbox address."""
    require(len(pe) >= 64 and pe[:2] == b'MZ', 'invalid DOS header')
    off, = struct.unpack_from('<I', pe, 60)
    require(pe[off:off+4] == b'PE\0\0' and off + 56 <= len(pe), 'invalid PE signature')
    machine, count = struct.unpack_from('<HH', pe, off + 4)
    opt, magic = struct.unpack_from('<H2xH', pe, off + 20)
    base, = struct.unpack_from('<I', pe, off + 52)
    table = off + 24 + opt
    require(machine == 332 and base == IMAGE_BASE and magic == 0x10b and opt >= 96
            and 0 < count < 64 and table + 40 * count <= len(pe), 'invalid x86 PE32')
    found = []
    for i in range(count):
        name, size, rva, length, start = struct.unpack_from('<8s4I', pe, table+i*40)
        if name.rstrip(b'\0') == b'.text':
            require(0 < size <= length and start + length <= len(pe), 'invalid PE code')
            found.append((base + rva, pe[start:start + length]))
    require(len(found) == 1, 'missing or ambiguous PE code')
    return found[0]


def _extract(xbe, pe, link, symbol):
    """Include alignment padding up to the next distinct mapped symbol."""
    base, text = _xbe_text(xbe)
    require((base, text) == _pe_text(pe), 'PE and XBE code differ')
    rows = re.findall(r'(?m)^[ \t]*([0-9a-fA-F]{4}):([0-9a-fA-F]{8})[ \t]+(\S+)'
                      r'[ \t]+([0-9a-fA-F]{8,16})[ \t]+(\S+)', link)
    entries = [(name, int(address, 16)) for section, off, name, address, obj in rows
               if int(section, 16) == 1 and int(off, 16) + base == int(address, 16)
               and int(off, 16) < len(text)]
    starts = [pc for name, pc in entries if name.startswith(symbol)]
    require(len(starts) == 1, 'missing or ambiguous Xbox symbol ' + symbol)
    pc = starts[0]
    end = min((pos for _, pos in entries if pos > pc), default=base + len(text))
    return pc, text[pc-base:end-base]


def function(xbe_path, symbol):
    """Resolve the virtual PC and linked bytes for one XBE in its build directory."""
    path = Path(xbe_path)
    return _extract(path.read_bytes(), path.with_name('main.exe').read_bytes(),
                    path.with_name('main.map').read_text(encoding='utf-8'), symbol)


def gain(code):
    """Recognize the reviewed StateValue/Tick loads and the LEA gain plus revision."""
    require(code[0x18:0x20] == bytes.fromhex('8b48448b49088d4c')
            and code[0x20:0x22] in (b'\x49\x01', b'\x89\x01'), 'unexpected PresentCode arithmetic')
    return 1 + (1 << (code[0x20] >> 6))


class Witness:
    """Call step() once per frame. on_hit(phase, registers) runs while frozen."""

    def __init__(self, g, log, on_hit=None, *, relative_menu=False):
        self.g, self.log, self.on_hit = g, log, on_hit
        self.armed = None
        self.relative_menu = relative_menu
        self.frame_base = None if relative_menu else 0

    def read(self, address, size):
        return self.g.read(virtual(address, size), size)

    def u32(self, address):
        return int.from_bytes(self.read(address, 4), 'little')

    def state_address(self, component):
        """Follow StateValue from the complete HarnessSceneComponent."""
        return virtual(self.u32(component + 68), TICK + STATE_FIELDS.size)

    def replay(self, component):
        """Return one contiguous game-state read and its decoded button history."""
        address = self.state_address(component) + TICK
        raw = self.read(address, STATE_FIELDS.size)
        names = ('tick', 'held', 'seen', 'released', 'digest')
        return address, raw, dict(zip(names, STATE_FIELDS.unpack(raw), strict=True))

    def _text(self, component, field):
        # nxdk libc++ stores short strings inline and long strings behind a pointer.
        text = virtual(self.u32(component + field), TEXT_VALUE + 13)
        header = self.read(text + TEXT_VALUE, 13)
        require(header[12] == 0, 'null Xbox HUD string')
        if header[0] & 1:
            capacity, length, ptr = struct.unpack_from('<III', header)
            require((capacity & ~1) > length, 'invalid Xbox string capacity')
        else:
            length, ptr = header[0] >> 1, text + TEXT_VALUE + 1
            require(length <= 10, 'invalid inline Xbox string length')
        require(0 < length <= 32, 'invalid Xbox HUD string length')
        raw = self.read(ptr, length + 1)
        require(raw[-1:] == b'\0' and raw[:-1].isascii() and b'\0' not in raw[:-1],
                'invalid HUD string')
        return ptr, raw

    def result(self, component):
        """Return the absolute virtual address and exact NUL-terminated SeenText receipt."""
        address, raw = self._text(component, 0x54)
        require(re.fullmatch(rb'RESULT [0-9]{1,10}\x00', raw), 'unexpected RESULT text')
        return address, raw

    def hud(self, component):
        held = self._text(component, 0x50)[1]
        seen = self.result(component)[1]
        return held[:-1].decode('ascii'), seen[:-1].decode('ascii')

    def elapsed(self, address):
        raw = self.read(address, 8)
        seconds, = struct.unpack('<d', raw)
        require(0 <= seconds < (1 << 53) / 1_000_000, 'invalid Core elapsed time')
        value = int(seconds * 1_000_000)
        self.log.counter('menu', self.g.frame-self.frame_base, value, virtual(address, 8), raw)
        return value

    def counter(self, phase, address):
        raw = self.read(address, 4)
        value = int.from_bytes(raw, 'little')
        self.log.counter(phase, self.g.frame-self.frame_base, value, virtual(address, 4), raw)
        return value

    def arm(self, phase, start, expected):
        require(self.armed is None and phase in ('menu', 'scene'), 'invalid witness phase')
        virtual(start, len(expected))
        self.g.status()
        drain = self.g.call('poll_events')
        require(drain['events'] == [] and drain['dropped'] == 0, 'stale breakpoint events')
        request = dict(kind='exec', memory_type='cpu', start=start, end=start, pause_on_hit=True)
        bp = self.g.call('set_breakpoint', request)
        require(type(bp['id']) is int and bp['id'] > 0, 'breakpoint refused')
        self.armed = (bp['id'], phase, start, bytes(expected))
        if any(bp.get(k) != v for k, v in request.items()):
            self._clear()
            raise ValueError('wrong xemu breakpoint')

    def _clear(self):
        result = self.g.call('clear_breakpoint', dict(id=self.armed[0]))
        require(result['cleared'] == self.armed[0], 'breakpoint cleanup failed')
        self.armed = None

    def close(self):
        if self.armed is not None:
            phase = self.armed[1]
            self._clear()
            raise ValueError('missing breakpoint hit for ' + phase)

    def _observe(self):
        bid, phase, start, expected = self.armed
        g = self.g
        g.status()
        poll = g.call('poll_events')
        require(poll['dropped'] == 0 and len(poll['events']) == 1, 'ambiguous breakpoint event')
        event = poll['events'][0]
        regs = g.registers()['state']
        require(event['type'] == 'breakpoint_hit' and event['kind'] == 'exec'
                and event['memory_type'] == 'cpu' and event['address'] == start
                and event['breakpoint_id'] == bid and event['pc'] == event['regs']['cpu.eip']
                == regs['cpu.eip'] == start and event['regs']['cpu.ecx'] == regs['cpu.ecx']
                and all(regs.get(key) == value for key, value in event['regs'].items()),
                'breakpoint register mismatch')
        actual = self.read(start, len(expected))
        require(actual == expected, 'guest code differs from XBE at ' + hex(start))
        if self.relative_menu and phase == 'menu':
            require(self.frame_base is None, 'repeated menu origin')
            self.frame_base = g.frame
        require(self.frame_base is not None, 'missing menu origin')
        frame = g.frame - self.frame_base
        self.log.pc(phase, frame, regs['cpu.eip'], start, start + len(expected))
        self.log.code(phase, frame, sha(expected), sha(actual), len(actual))
        if self.on_hit:
            self.on_hit(phase, regs)

    def step(self):
        """Advance one vblank, even if stopped before an instruction. Return whether hit."""
        g = self.g
        if self.armed is None:
            g.step(1)
            return False
        try:
            result = g.call('step', dict(unit='frames', count=1, cpu='main'))
            require(result['start_frame'] == g.frame, 'wrong xemu start frame')
            if result['status'] == 'completed':
                require(result['count'] == 1 and result['state'] == 'frozen'
                        and result['end_frame'] == result['start_frame'] + 1, 'wrong frame')
                g.frame += 1
                g.status()
                return False
            require(result['status'] == 'interrupted' and result['reason'] == 'debugger_stop'
                    and result['end_frame'] == g.frame and result['count'] == 0
                    and result['state'] == 'frozen', 'wrong stop')
            self._observe()
        except BaseException:
            self._clear()
            raise
        self._clear()
        g.step(1)
        g.status()
        return True
