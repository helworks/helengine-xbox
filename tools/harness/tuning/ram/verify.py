"""Decode the Xbox RAM probe's little-endian guest report."""
import struct

FIELDS = ('magic0 magic1 status pages capacityMiB lowPhysical highPhysical '
          'blocks words digest errors index expected actual query stage').split()
MARKER = b'XBR128M!'


def expected(mib):
    """Recompute the deterministic readback independently of the guest."""
    if type(mib) is not int or mib not in (64, 128):
        raise ValueError('expected 64 or 128 MiB')
    words = mib * 256
    digest = 2166136261
    for i in range(words, 0, -1):
        word = i * 0x9e3779b1 ^ 0x613cfd17
        digest = (digest ^ word) * 16777619 & 0xffffffff
    return dict(status=2 if mib == 128 else 3, pages=mib * 256, capacityMiB=mib,
                blocks=mib // 64, words=words, digest=digest, errors=0, index=0,
                expected=0, actual=0, query=0, stage=4)


def verify(raw, mib):
    """Require the requested capacity and two disjoint physical extents when expanded."""
    if len(raw) != 64 or not raw.startswith(MARKER):
        raise ValueError('invalid XBR128M! report')
    row = dict(zip(FIELDS, struct.unpack('<16I', raw)))
    if any(row[key] != value for key, value in expected(mib).items()):
        raise ValueError(f'Xbox RAM proof mismatch for {mib} MiB: {row}')
    low, high = row['lowPhysical'], row['highPhysical']
    if low % 4096 or high % 4096 or not 1 << 20 <= low <= (64 << 20) - 65536:
        raise ValueError('unaligned or misplaced control allocation')
    if (mib == 64 and high) or (mib == 128 and not 64 << 20 <= high <= (128 << 20) - 65536):
        raise ValueError('invalid high allocation')
    return row
