"""Bind the fast Xbox path to the verified Demo Disc pair and two x86 changes."""
from functools import lru_cache
from pathlib import Path
import json
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
REFERENCE = HERE.parents[3]/'builds/helengine-xbox/xbox/harness/iteration/native'
sys.path.insert(0,str(HERE.parent/'runtime'))
from xboxsession import require, sha
from witness import PRESENT, SCENE, function, gain
from xbe import sections


def locate(layout,address,size,section):
    """Map a bounded guest virtual address to its XBE raw file offset."""
    part = layout[section]
    delta = address-part['address']
    require(0<=delta<delta+size<=part['size'],'invalid XBE section range')
    return part['offset']+delta


def spans(code,gain_address,rom):
    """Only the multiplier in the LEA and the matching uint constant can change."""
    address,body = code
    layout = sections(rom)
    value = gain(body)
    text = locate(layout,address,len(body),'.text')
    data = locate(layout,gain_address,4,'.rdata')
    require(rom[text:text+len(body)]==body and rom[data:data+4]==struct.pack('<I',value),
            'inconsistent executable and symbols')
    return [(text+32,address+32,1),(data,gain_address,4)]


def changes(source,target,parts):
    """Reject every difference outside the linked gain instruction and value."""
    if len(source)!=len(target):
        return None
    edited = []
    start = 0
    for offset,address,length in parts:
        end = offset+length
        require(start<=offset<end<=len(source),'overlapping edits')
        if source[start:offset]!=target[start:offset]:
            return None
        a,b = source[offset:end],target[offset:end]
        if a!=b:
            edited.append((address,a,b))
        start = end
    if source[start:]!=target[start:]:
        return None
    return edited


@lru_cache(maxsize=1)
def references():
    """A preview can only apply deltas between these two completely verified discs."""
    pins = json.loads((HERE.parent/'proof/policy-v1.json').read_bytes())
    pair = {}
    for name,expected in [('00',3),('01',5)]:
        folder = REFERENCE/name
        file = folder/'default.xbe'
        binary = file.read_bytes()
        disc = (folder/'game.iso').read_bytes()
        key = 'contentSha256' if name=='00' else 'contentBSha256'
        require(sha(disc)==pins[key],'reference does not match reviewed XISO')
        at = disc.index(binary)
        require(disc.count(binary)==1,'ambiguous XBE in XISO')
        code = function(file,PRESENT)
        require(gain(code[1])==expected,'wrong reference gain')
        link = (folder/'main.map').read_text(encoding='utf8')
        symbol, = re.findall(r'\?CodeGain@HarnessSceneComponent@@2IB\s+([a-fA-F0-9]{8,16})\s+gameplay\.obj',link)
        variable = int(symbol,16)
        fields = [(at+i,p,n) for i,p,n in spans(code,variable,binary)]
        pair[sha(disc)] = dict(disc=disc,rom=sha(binary),fields=fields,code=code,update=function(file,SCENE),
                               gain=expected,variable=variable)
    a,b = pair.values()
    require(a['fields']==b['fields'] and a['update']==b['update'],'changed executable layout')
    delta = changes(a['disc'],b['disc'],a['fields'])
    require(delta is not None and len(delta)==2,'unexpected A to B difference')
    # Keep the public A/B proof unchanged. These extra sites are preview-only.
    offset,address,_ = a['fields'][0]
    require(a['code'][1][833:836]==bytes.fromhex('83c208'),'expected ADD EDX,8')
    for entry in pair.values():
        entry['fields'] = [entry['fields'][0],(offset+1,address+1,1),
                           (offset+803,address+803,1),entry['fields'][1]]
    return pair


def target_for(disc,rom):
    """Check all bytes against A before enabling any additional same-layout edit."""
    pair = references()
    known = pair.get(sha(disc))
    if known:
        require(known['rom']==sha(rom),'unmatched XBE')
        return known
    a = next(iter(pair.values()))
    delta = changes(a['disc'],disc,a['fields'])
    if not delta or disc.count(rom)!=1 or len(rom)!=(REFERENCE/'00/default.xbe').stat().st_size:
        return None
    first,revision,position,value = a['fields']
    factor = {0x49:3,0x89:5,0xc9:9}.get(disc[first[0]])
    if (factor is None or disc[revision[0]] not in (1,255)
            or disc[position[0]] not in (8,24)
            or disc[value[0]:value[0]+4]!=struct.pack('<I',factor)):
        return None
    pc,body = a['code']
    start = first[0]-32
    updated = disc[start:start+len(body)]
    if rom.count(updated)!=1:
        return None
    return dict(a,disc=disc,gain=factor,code=(pc,updated),rom=sha(rom))
