"""Validate the private Xemu container and its server binding before every load."""

import json
import re
from pathlib import Path

from model import digest, encode, require


def fields(actual, **expected):
    for name, value in expected.items():
        require(encode(actual[name]) == encode(value), f'unexpected {name}')


def validate_pair(path, wire, identity):
    side = Path(str(path) + '.emucap-binding.json')
    for file in (path, side):
        require(not file.is_symlink() and file.is_file() and 0 < file.stat().st_size <= 65536,
                'missing or unsafe checkpoint')
    data, raw = path.read_bytes(), side.read_bytes()
    box = json.loads(data)
    lid = identity['launch']
    content = identity['content']
    require(content.endswith(f'/generations/{lid}/emulators/xemu/media/boot.iso'), 'generation path')
    base = content.removesuffix('/media/boot.iso')
    machine = identity['machine']
    fields(machine['hdd'], role='mutable_generation_copy')
    fields(box, format='emucap-xemu-state', launch_id=lid, server_build=identity['bridge'],
           machine_inputs=dict(mcpx_sha256=machine['mcpx']['sha256'],
                               flash_sha256=machine['flash']['sha256'],
                               hdd_template_sha256=machine['hdd']['template_sha256'],
                               eeprom_initial_sha256=machine['eeprom']['initial_sha256']),
           media=dict(path=content, size=identity['size'], sha256=identity['iso']))
    fields(box['host_build'], binary_sha256=identity['host'])
    storage = box['storage']
    fields(storage, hdd_path=base+'/machine/hdd.qcow2', eeprom_path=base+'/machine/eeprom.bin')
    image = bytes.fromhex(storage['eeprom_hex'])
    require(len(image) == 256 and digest(image) == storage['eeprom_sha256'], 'EEPROM')
    require(re.fullmatch('emucap-[a-z0-9]{26}', storage['snapshot_tag']) and
            re.fullmatch('#block[0-9]+', storage['hdd_node']), 'invalid snapshot')
    medium = dict(scope='file', algorithm='sha256', digest=identity['iso'], size=identity['size'])
    state = dict(bytes=len(data), sha256=digest(data))
    body = dict(format='emucap-state-binding', version=1,
                binding=dict(adapter='xemu', system='xbox', content=medium), state=state)
    record = dict(body, saved_launch_id=lid)
    checksum = digest(b'emucap-state-binding/1\0' + json.dumps(record, separators=(',', ':')).encode())
    require(encode(json.loads(raw)) == encode(dict(record, digest=checksum)), 'invalid binding')
    return dict(binding=dict(body, record=wire+'.emucap-binding.json'),
                side=digest(raw), node=storage['hdd_node'], tag=storage['snapshot_tag'])


def transfer(guest, frame, path, wire, identity, point, saved=None):
    """Only the live process may consume its HDD snapshot. Review reads journal replies."""
    require(guest.generation == identity['launch'], 'wrong launch')
    params = dict(path=wire)
    if saved is None:
        require(frame == guest.frame, 'wrong save frame')
        reply = guest.call('save_state', params)
        pair = validate_pair(path, wire, identity)
        fields(reply, content_binding=pair['binding'], bytes=pair['binding']['state']['bytes'],
               boundary='frame_boundary', media_boundary='exact_current_disc_required_on_load',
               save_point=dict(source='server-observed stop', stop='frame_boundary', verified=True))
    else:
        pair = validate_pair(path, wire, identity)
        require(pair == saved, 'checkpoint changed')
        reply = guest.call('load_state', params)
        fields(reply, cpu=point['regs'], frame_counter_continuous=False, control_serviceable=True,
               backend_round_trip_verified=True, cleanup=dict(rollback_snapshot='deleted'),
               media_boundary='exact_current_disc_preserved')
    fields(reply, path=wire, format='emucap-xemu-state', state='frozen', status='completed',
           launch_id=guest.generation, frame=frame, scope='same_generation',
           sha256=pair['binding']['state']['sha256'])
    guest.frame = frame
    guest.status()
    return pair
