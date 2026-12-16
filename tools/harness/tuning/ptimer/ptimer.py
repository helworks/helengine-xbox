"""Offline PTIMER analysis for the pinned Xbox Demo Disc probe."""
from struct import unpack
from pathlib import Path
from hashlib import sha256
import json

MARKER = b'XBPTIMR!'
MANIFEST = 'b7c82cbb79e7bb8d0e7abce25f936b7663aedf7fb741366f785792c2189e0931'
ENTRY_MANIFEST = 'f1e49ef97d2291997d64bbabde8d0c1536c0b9da47f98df2723ef5374ba9356c'
ADDRESS = 0x32c000
SIZE = 192


def check(condition, why):
    if not condition:
        raise ValueError(why)


def media(folder, entry=False):
    data = (folder/'manifest.json').read_bytes()
    check(sha256(data).hexdigest() == (ENTRY_MANIFEST if entry else MANIFEST), 'unexpected PTIMER manifest')
    meta = json.loads(data)
    check((meta['virtualAddress'], meta['bytes'], meta['memoryType'], meta['marker']) ==
          (ADDRESS, SIZE, 'cpu', MARKER.decode()), 'wrong probe format')
    files = [(folder/'game.iso', 'image'), (folder/'default.xbe', 'xbe'),
             (folder/'main.map', 'map'), (Path(__file__).with_name('probe.cpp'), 'probe')]
    if entry:
        files.append((Path(__file__).with_name('entry.cpp'), 'entry'))
    for path, key in files:
        check(sha256(path.read_bytes()).hexdigest() == meta[key+'Sha256'], f'wrong {key}')
    return meta['imageSha256']


def decode(raw, entry=False):
    check(len(raw) == SIZE and raw.startswith(MARKER), 'invalid PTIMER report')
    data = unpack('<48I', raw)
    check(data[2:5] == (2, 13, 4) and data[7] in ((1, 2) if entry else (0,)), f'incomplete probe {data[2:5]}')
    hz = data[5] | (data[6] << 32)
    check(hz > 0, 'zero performance frequency')
    mask = (1 << 56) - 1
    points = []
    for i in range(4):
        frame, num, den, hi, lo, a, b, c, d, attempt = data[8+10*i:18+10*i]
        check(frame == 1 + 4*i and num and den, 'invalid divider or sample')
        check((num, den) == (data[9], data[10]), 'changed divider')
        if data[7] != 1:
            check((num, den) == (56968, 7629), 'unexpected pbkit divider')
        check(hi < 1 << 29 and lo & 31 == 0 and 1 <= attempt <= 8, 'bad register encoding')
        before, after = a | (b << 32), c | (d << 32)
        ticks = hi << 27 | lo >> 5
        check(before <= after, 'nonmonotone counter')
        if points:
            prev = points[-1]
            check(prev['after'] < before, 'overlapping counter samples')
            delta = (ticks - prev['ticks']) & mask
            check(0 < delta < (1 << 55), 'PTIMER stalled or reversed')
        points.append(dict(frame=frame, ticks=ticks, before=before, after=after, attempt=attempt))
    first, last = points[0], points[-1]
    elapsed = last['before'] + last['after'] - first['before'] - first['after']
    check(all((p['after'] - p['before']) * 200 <= elapsed for p in points), 'uncertain sample')
    rate = ((last['ticks'] - first['ticks']) & mask) * hz * 2 / elapsed
    return dict(hz=hz, stage=data[7], numerator=num, denominator=den, samples=points, timerHz=rate, inferredCoreHz=rate*num/den)


def compare(stock, scaled, percent):
    check(type(percent) is int and 100 < percent <= 8000, 'invalid multiplier')
    check(stock['hz'] == scaled['hz'], 'reference clock changed')
    check(all(stock[k] == scaled[k] for k in ('stage','numerator','denominator')), 'different PTIMER setup')
    ratio = scaled['timerHz'] / stock['timerHz']
    check(abs(ratio * 100 / percent - 1) <= 0.02, f'PTIMER ratio mismatch: {ratio}')
    return ratio
