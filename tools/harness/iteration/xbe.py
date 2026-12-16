"""Read and validate nxdk disc executables and reproducible header dates."""
import hashlib
from pathlib import Path
import struct

EPOCH = 1704067200


def sections(data):
    """Bound the unsigned nxdk section table and record the loaded bytes by name."""
    if len(data) < 0x180 or data[:4] != b'XBEH':
        raise ValueError('invalid XBE')
    base,headers = struct.unpack_from('<II',data,0x104)
    count,table = struct.unpack_from('<II',data,0x11C)
    table -= base
    if base != 65536 or not 0 < count < 32 or not 0 < table < table+count*56 <= headers <= len(data):
        raise ValueError('invalid XBE section table')
    entries = {}
    for i in range(count):
        flags,va,mem,pos,size,label = struct.unpack_from('<6I',data,table+56*i)
        if not base <= label < base+headers or pos+size > len(data) or (size and pos < headers):
            raise ValueError('XBE section outside file')
        name = data[label-base:data.index(b'\0',label-base,headers)].decode('ascii')
        if name in entries:
            raise ValueError('duplicate XBE section')
        length = min(size,mem)
        entries[name] = dict(address=va,flags=flags,offset=pos,size=length,memory=mem,
                             sha256=hashlib.sha256(data[pos:pos+length]).hexdigest())
    if '.text' not in entries or not entries['.text']['flags'] & 4 or not entries['.text']['size']:
        raise ValueError('no XBE code section')
    return entries


def verify_pe(data, layout):
    """Compare the PE used by the linker map with the code in the packaged image."""
    offset, = struct.unpack_from('<I',data,60)
    if data[:2]!=b'MZ' or data[offset:offset+4]!=b'PE\0\0':
        raise ValueError('invalid PE')
    machine,count = struct.unpack_from('<HH',data,offset+4)
    optional, = struct.unpack_from('<H',data,offset+20)
    base, = struct.unpack_from('<I',data,offset+52)
    if machine != 332 or offset+24+optional+40*count > len(data):
        raise ValueError('invalid PE32 section table')
    found = 0
    for i in range(count):
        name,virtual,rva,size,pos = struct.unpack_from('<8s4I',data,offset+24+optional+40*i)
        if name.rstrip(b'\0') == b'.text':
            found += 1
            entry = layout['.text']
            if (base+rva != entry['address'] or size != entry['size'] or pos+size > len(data)
                    or hashlib.sha256(data[pos:pos+size]).hexdigest() != entry['sha256']):
                raise ValueError('PE and XBE code differ')
    if found != 1:
        raise ValueError('ambiguous PE code section')


def normalize(path):
    """Align the two wall-clock fields in unsigned nxdk headers to LLD's fixed timestamp."""
    with path.open('r+b') as stream:
        header = stream.read(0x180)
        if header[:4] != b'XBEH' or any(header[4:0x104]):
            raise ValueError('only unsigned nxdk output is supported')
        base,headers = struct.unpack_from('<II',header,0x104)
        date,cert,_,table = struct.unpack_from('<4I',header,0x114)
        if base != 65536 or not 0x178 <= cert-base < cert-base+8 <= table-base <= headers:
            raise ValueError('invalid certificate offset')
        stream.seek(cert-base+4)
        if stream.read(4) != struct.pack('<I',date):
            raise ValueError('inconsistent cxbe timestamps')
        for offset in (0x114,cert-base+4):
            stream.seek(offset)
            stream.write(struct.pack('<I',EPOCH))


if __name__ == '__main__':
    normalize(Path('default.xbe'))
