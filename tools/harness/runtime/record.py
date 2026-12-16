"""Record the original Xbox Demo Disc Code route or measure a private timing probe."""
import argparse
from datetime import datetime, timezone
from functools import partial
import os
from pathlib import Path
import re
import struct
import sys
from time import monotonic

from xboxsession import cold, digest, require, HOST, MCP
from presentation import image
from witness import Witness, function, gain as linked_gain, MENU, SCENE, PRESENT, UPDATE_INTERFACE, TICK
from code_server import collect, media
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'proof'))
from events import Log, LABELS, encode

ROOT = Path(__file__).resolve().parents[4]/'builds/helengine-xbox/xbox/harness'
PAIR = ROOT/'iteration/native'
WINDOW = (1685, 1750)
FIRST_FRAME = 1694
SCENE_WINDOW = (80, 436)
PRESSES = ('a:7:40', 'a:80:118')
ELAPSED = 352


def route(window, presses):
    """Convert inclusive button intervals into the input submitted before each step."""
    require(4 < window[0] < window[1] <= 10000, 'invalid scene window')
    inputs = [[] for _ in range(window[-1])]
    for press in presses:
        button, first, last = press.split(':')
        first, last = int(first), int(last)
        require(button in ('a','b','x','y','start','back','up','down','left','right',
                           'black','white','l','r','lstick','rstick')
                and 2 <= first <= last <= len(inputs), 'invalid press')
        for frame in range(first-1, last):
            require(button not in inputs[frame], 'duplicate press')
            inputs[frame].append(button)
    return inputs


INPUTS = route(SCENE_WINDOW, PRESSES)


def capture_this(objects, label, guest, phase, registers):
    """Update is dispatched on the secondary IUpdateable base."""
    objects[phase] = registers['cpu.ecx'] - UPDATE_INTERFACE
    print(label, guest.frame, phase, hex(objects[phase]), flush=True)


def read_code(version):
    """Resolve each linked range separately for the selected build."""
    path = PAIR/('00' if version == 'A' else '01')/'default.xbe'
    return {k:function(path, sym) for k, sym in [('menu', MENU), ('scene', SCENE),
                                                 ('present', PRESENT)]}


def diagnostic_line(w, version):
    """Read the guest's bounded Diagnostics::LastLine buffer only after a missed probe."""
    path = PAIR/('00' if version == 'A' else '01')/'main.map'
    matches = re.findall(r'(?m)^[ \t]*0003:[0-9a-fA-F]+[ \t]+'
                         r'\?storage@\?1\?\?LastLine@Diagnostics@xbox@helengine@@\S+'
                         r'[ \t]+([0-9a-fA-F]{8,16})[ \t]+main\.obj', path.read_text(encoding='utf-8'))
    require(len(matches) == 1, 'missing guest diagnostic symbol')
    address = int(matches[0], 16)
    return w.read(address, 96).split(b'\0', 1)[0]


def observe(w, objects, phase):
    """Read a counter through a fresh pointer at each sample."""
    if phase == 'menu':
        value = w.elapsed(w.u32(objects[phase]+8)+ELAPSED)
        print(w.g.frame, 'elapsed', value, flush=True)
    else:
        scene = objects[phase]
        require(w.u32(scene+40) == 6, 'wrong scenario')
        value = w.counter('scene', w.state_address(scene)+TICK)
        print(w.g.frame, 'tick', value, flush=True)
    return value


def finish(w, objects, code, tick, version):
    """Bind the output to private guest reads, including the exact displayed string."""
    scene = objects['scene']
    address, active = code['present']
    require(w.read(address, len(active)) == active, 'wrong arithmetic in guest')
    address, raw = w.result(scene)
    value = int(raw[7:-1])
    gain = linked_gain(active)
    require(gain == (3 if version == 'A' else 5), 'wrong linked gain')
    require(w.hud(scene) == (f'REV 1  GAIN {gain}', f'RESULT {value}'), 'wrong code HUD')
    require(value == tick*gain+1, 'wrong code result')
    return value, address, raw


def measure(w, objects, code, frames, inputs, arm, samples, retry):
    """Measure input timing in one private launch. No replay evidence is written."""
    g = w.g
    frame = g.frame
    path = str(frames.parent/'menu.state')
    saved = None
    if retry:
        saved = g.call('save_state', dict(path=path))
        require(saved['status']=='completed' and saved['frame']==frame and saved['state']=='frozen'
                and saved['launch_id']==g.generation and saved['path']==path, 'wrong save point')
    elapsed_address = w.u32(objects['menu']+8) + ELAPSED
    for attempt, buttons in enumerate([inputs] + retry):
        if attempt:
            loaded = g.call('load_state', dict(path=path))
            require(loaded['status']=='completed' and loaded['state']=='frozen'
                    and loaded['launch_id']==g.generation and loaded['frame']==frame
                    and loaded['sha256']==saved['sha256'], 'wrong restore point')
            g.frame = frame
            g.status()
            g.input([])
        previous = None
        print('attempt', attempt, flush=True)
        for n, keys in enumerate(buttons, 1):
            if n == arm:
                w.arm('scene', *code['scene'])
            if n > 1:
                if keys != buttons[n-2]:
                    g.input(keys)
                w.step()
            require(g.frame==frame+n-1, 'wrong probe frame')
            seconds, = struct.unpack('<d', w.read(elapsed_address, 8))
            changed = seconds != previous
            if changed:
                print('elapsed', n, g.frame, seconds, keys, flush=True)
                previous = seconds
            if not samples or changed or n in samples or n == len(buttons):
                destination = f'{attempt}-{n:04d}.png' if attempt else f'{n:04d}.png'
                pic = image(*g.view.rgb(), frames/destination)
                print('image', n, pic['rgb'][:12], flush=True)
            if 'scene' in objects and (changed or n == len(buttons)):
                scene = objects['scene']
                require(w.u32(scene+40)==6, 'wrong scenario')
                tick = w.u32(w.state_address(scene)+TICK)
                print('tick', n, tick, flush=True)
        if 'scene' in objects:
            w.close()
            print('result', finish(w, objects, code, tick, 'A')[0], flush=True)
            return
        if attempt < len(retry):
            w._clear()
    w.close()


def run(root, manifest, label, probe, live=None, deadline=WINDOW[1], samples=(), retry=()):
    """Keep the raw launch journal private and start images at the first menu hit."""
    inputs = manifest['inputs']
    version = label[0]
    expected = manifest['contentSha256' if version == 'A' else 'contentBSha256']
    code = read_code(version)
    out = root/label
    started = monotonic()
    with cold(media(PAIR)[version], expected, out, preview=probe, checkpoint=bool(probe and retry)) as g:
        log = Log(None if probe else root, manifest, label)
        objects = {}
        w = Witness(g, log, partial(capture_this, objects, label, g), relative_menu=True)
        frames = out/'frames'
        frames.mkdir()
        g.input([])
        while g.frame < manifest['armMenu']-1:
            g.step(min(300, manifest['armMenu']-1-g.frame))
        w.arm('menu', *code['menu'])
        while g.frame < deadline and w.armed is not None:
            w.step()
        if probe and w.armed is not None:
            image(*g.view.rgb(), out/'miss.png')
            regs = g.registers()['state']
            print('menu miss', g.frame, hex(regs['cpu.eip']), flush=True)
            address, expected_text = code['menu']
            data = w.read(address, len(expected_text))
            print('mapped menu', hex(address), data == expected_text, data[:16].hex(), flush=True)
            if data == expected_text:
                print('last guest message', diagnostic_line(w, version), flush=True)
        w.close()
        first = w.frame_base
        require(first is not None and g.frame == first+1, 'missing first menu frame')
        if probe:
            print('firstFrame', first, round(monotonic()-started, 2), flush=True)
            return measure(w, objects, code, frames, inputs, manifest['armScene'], samples, list(retry))
        else:
            require(first == manifest['firstFrame'], 'menu frame changed')
        tick = scene_sample = None
        for n, buttons in enumerate(inputs, 1):
            if n == manifest['armScene']:
                w.arm('scene', *code['scene'])
            if n > 1:
                if inputs[n-2] != buttons:
                    g.input(buttons)
                if w.step():
                    scene_sample = n + 4
                    require(scene_sample < len(inputs), 'scene hit too late')
            require(g.frame == first+n, 'image outside logical frame')
            rgb = g.view.rgb()
            pic = image(*rgb, frames/f'{n:04d}.png')
            log.step(n, buttons, pic['png'])
            if n in (1, 18):
                observe(w, objects, 'menu')
            if n == len(inputs):
                w.close()
            if n == scene_sample or n == len(inputs):
                tick = observe(w, objects, 'scene')
        require(g.view.rgb() == rgb and g.status()['frame'] == first + len(inputs), 'unstable endpoint')
        value, address, raw = finish(w, objects, code, tick, version)
        log.finish(len(inputs), value, tick*(3 if version == 'A' else 5)+1, address, raw)
        if live:
            live.finish(g, label, log)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--window', nargs=2, type=int, help='absolute first and last step to seek menu')
    parser.add_argument('--press', action='append', help='button:first:last relative to hit, inclusive')
    parser.add_argument('--retry', action='append', help='retry comma-separated presses from a private menu save')
    parser.add_argument('--scene', nargs=2, type=int, help='scene arm frame and endpoint relative to hit')
    parser.add_argument('--sample', nargs='+', type=int, help='extra relative PNG frames alongside counter changes')
    args = parser.parse_args()
    require(re.fullmatch('[a-z0-9-]+', args.run), 'invalid name')
    require(args.probe or not (args.window or args.press or args.sample or args.scene or args.retry), 'probe-only options')
    start, deadline = args.window or WINDOW
    require(1 < start < deadline <= 10000, 'invalid menu window')
    scene = tuple(args.scene or SCENE_WINDOW)
    inputs = route(scene, args.press if args.press is not None else PRESSES)
    samples = args.sample or []
    retry = [route(scene, group.split(',')) for group in args.retry or []]
    require(all(0 < n <= len(inputs) for n in samples), 'invalid sample frame')
    root = Path(os.environ['HELWORKS_SWEET_TEMP'])/args.run if args.probe else ROOT/'proof'
    manifest = dict(runId=args.run, recordedUtc=datetime.now(timezone.utc).isoformat().replace('+00:00','Z'),
                    emulatorSha256=HOST, serverSha256=MCP, contentSha256=digest(media(PAIR)['A']),
                    fps=60, inputs=inputs, firstFrame=FIRST_FRAME, armMenu=start, armScene=scene[0])
    if args.probe:
        manifest.update(probe=True, window=[start, deadline], samples=samples, retry=retry)
    else:
        manifest.update(contentBSha256=digest(media(PAIR)['B']))
        require(manifest['contentSha256'] != manifest['contentBSha256'], 'same media')
    root.mkdir()
    (root/'manifest.json').write_bytes(encode(manifest))
    if args.probe:
        run(root, manifest, LABELS[0], True, deadline=deadline, samples=samples, retry=retry)
    else:
        collect(root, manifest, PAIR)
