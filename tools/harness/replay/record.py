"""Drive four independent original Xbox launches using the EmuCap stdio session."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import zlib

HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[3]/'builds/helengine-xbox/xbox/harness/iteration/native/Replay'
sys.path.insert(0,str(HERE.parent/'runtime'))
from events import Log, criteria
from model import (BUTTONS, CHUNK, RAM, REGS, PHASES, Scene, compare, controls, digest, encode,
                   frozen, movie, require, schedule, supported)


def write(path, value, review):
    data = encode(value)
    if review:
        require(path.read_bytes()==data,'changed '+path.name)
    else:
        with path.open('xb') as file:
            file.write(data)


def physical(g, folder, name, clock, review):
    """Verify each physical page at the same stop, retaining independent compressed blocks."""
    from hashlib import sha256
    path = folder/(name+'.ramz')
    epoch = None
    total = sha256()
    with path.open('rb' if review else 'xb') as stream:
        for offset in range(0,RAM,CHUNK):
            area = dict(memory_type='main',address=offset,length=CHUNK)
            result = g.call('read_memory_batch',dict(ranges=[area]))
            boundary = result['boundary']
            if epoch is None:
                epoch = boundary['stop_epoch']
            require(result['state']=='frozen' and result['consistency']=='frozen_boundary'
                    and result['total_bytes']==CHUNK and boundary['runtime_generation']==g.generation
                    and epoch and boundary['stop_epoch']==epoch==boundary['memory_mapping_epoch']
                    and boundary['clocks']==[dict(domain='xbox.nv2a_vblank',value=clock[0]),
                                             dict(domain='qemu.virtual_ns',value=clock[1])], 'RAM clock or stop')
            part, = result['reads']
            require(part['index']==0 and all(part[k]==v for k,v in area.items()),'wrong RAM interval')
            if review:
                size = int.from_bytes(stream.read(4),'little')
                require(0<size<=2*CHUNK,'bad compressed block size')
                block = zlib.decompress(stream.read(size))
                require(digest(block)==part['sha256'],'changed RAM block')
            else:
                block = bytes.fromhex(part['hex'])
                packed = zlib.compress(block,1)
                stream.write(len(packed).to_bytes(4,'little')+packed)
            require(len(block)==CHUNK,'truncated RAM block')
            total.update(block)
            if not review and name=='origin' and (offset+CHUNK)%(16*1024*1024)==0:
                print(folder.name,'origin RAM', (offset+CHUNK)//(1024*1024),'MiB',epoch,flush=True)
        if review:
            require(not stream.read(1),'unexpected RAM tail')
    return total.hexdigest(),epoch


def sample(g,w,component,folder,name,keys,review,probe):
    status = g.status()
    clock = frozen(status,g.generation,g.frame)
    require(status['input_override']==controls(keys)[1],'controller ownership')
    regs = g.registers()['state']
    require(set(regs)==REGS and all(type(n) is int and 0<=n<2**32 for n in regs.values()),'x86 registers')
    address,raw,values = w.replay(component)
    ram,epoch = (None,None) if probe else physical(g,folder,name,clock,review)
    require(regs==g.registers()['state'] and clock==frozen(g.status(),g.generation,g.frame),'unstable stop')
    return dict(frame=g.frame,clock=clock,regs=regs,address=address,raw=raw.hex(),scene=values,ram=ram),epoch


def verify_refusal(reply, button):
    text = ('unsupported Xbox button: invalid_button; valid: '+', '.join(BUTTONS)
            if button else 'Xbox input supports only controller port 0 (got 1)')
    require(reply==dict(ok=False,error=dict(code='bad_params',message='emulator error [bad_params]: '+text)),
            'wrong rejection '+str(reply)[:220])


def refusal_epoch(frame,previous,current):
    # xemu_bridge::handle_request increments boundary_seq before parsing set_input.
    match = re.fullmatch(r'f(0|[1-9][0-9]*)#s(0|[1-9][0-9]*)', previous)
    require(match and int(match[1])==frame and
            current==f'f{frame}#s{int(match[2])+1}','unexpected rejection epoch')


def observe(objects,phase,regs):
    require(phase=='scene' and not objects,'duplicate scene hit')
    objects.append(regs['cpu.ecx']-32)


def advance(g,w,log,folder,until,keys,review,probe,locate=False,trace=None):
    """A breakpoint stop consuming zero frames cannot add a video sample."""
    if not review and not probe:
        from presentation import image
    while g.frame<until:
        hit = w.step()
        if hit and locate:
            until = g.frame+30
            print('Scene hit before F',g.frame,'probing origin',until,flush=True)
        if probe:
            if trace is not None:
                print('Trace',g.frame,w.replay(trace)[2],flush=True)
            continue
        require(hit==(g.frame==log.start+1),'scene entry outside the pinned vblank')
        if g.frame<=log.start:
            continue
        path = folder/'frames'/f'{g.frame:06}.png'
        if review:
            from media import screenshot
            png = screenshot(path,g.call('screenshot'),g.frame)
        else:
            png = image(*g.view.rgb(),path)['png']
        log.step(g.frame,keys,png)


def play(g,folder,manifest,label,code,commands,baseline,review=False,probe=False,locate=False,trace=False):
    from functools import partial
    from witness import Witness
    log = Log(folder,manifest,label,review)
    origin,arm = manifest['origin'],manifest['arm']
    require(0<arm<origin,'invalid breakpoint window')
    if not review:
        (folder/'frames').mkdir()
    status = g.status()
    supported(status)
    frozen(status,g.generation,0)
    boot = status['launch_start']
    require(boot['controlled'] and boot['boundary']=='pre_first_instruction'
            and boot['real_time_clock']['fixed'] and boot['eeprom']['pinned']
            and status['runtime_instance']['start_frozen'],'uncontrolled boot')
    machine = dict(inputs=status['machine_inputs'],rtc=boot['real_time_clock'])
    machine_key = digest(encode(machine))
    if label=='record' and not review:
        manifest['machineSha256'] = machine_key
        write(folder.parent/'manifest.json',manifest,False)
    require(manifest['machineSha256']==machine_key,'wrong machine or clock')
    log.check('boot',0,dict(machine=machine,generation=g.generation))
    objects = []
    w = Witness(g,log,partial(observe,objects))
    g.step(arm)
    w.arm('scene',*code)
    advance(g,w,log,folder,origin,[],review,probe,locate)
    w.close()
    if locate:
        origin = g.frame
        commands = schedule(origin,'record')[:2]
    component, = objects
    first,epoch = sample(g,w,component,folder,'origin',[],review,probe)
    if baseline is not None:
        require(first==baseline[0],label+' origin mismatch: '+str([k for k in first if first[k]!=baseline[0][k]]))
    prior = Scene(**first['scene'])
    require(0<prior.tick<100000 and prior==Scene().advance(0,prior.tick),'non-neutral initial scene')
    first_id = log.check('origin',origin,first)
    for key,keys,port in [('bad_button',['invalid_button'],0),('bad_port',['a'],1)]:
        reply = g.reject(keys,port)
        verify_refusal(reply,key=='bad_button')
        actual,stop = sample(g,w,component,folder,key,[],review,probe)
        require(actual==first,'rejection changed guest')
        if not probe:
            refusal_epoch(origin,epoch,stop)
            epoch = stop
        log.check(key,origin,dict(reply=reply,epoch=stop,sample=actual))
    samples = [first]
    recorded = []
    for index,command in enumerate(commands):
        keys = command['buttons']
        advance(g,w,log,folder,command['at'],[],review,probe)
        at = g.frame
        ack = g.input(keys)
        require(ack==controls(keys)[0] and g.status()['input_override']==controls(keys)[1],'input receipt')
        advance(g,w,log,folder,command['until'],keys,review,probe,trace=component if trace else None)
        point,epoch = sample(g,w,component,folder,f'point-{index:02}',keys,review,probe)
        current = Scene(**point['scene'])
        lag = prior.delay(current,keys)
        if label=='replay':
            expected = baseline[index+1]
            require(point==expected,f'checkpoint {index} mismatch: '+str([k for k in point if point[k]!=expected[k]]))
        if not probe and not review:
            print(label,g.frame,keys,current.tick,current.digest,point['ram'][:12],flush=True)
        recorded.append(dict(at=at,buttons=ack['buttons'],until=g.frame))
        if keys:
            button, = keys
        last_id = log.button(g.frame,button,bool(keys),dict(sample=point,epoch=epoch,ack=ack,lag=lag))
        prior = current
        samples.append(point)
        if probe:
            print(g.frame,keys,current,lag,flush=True)
    if not probe:
        compare(label,samples,baseline)
    log.check('counter',g.frame,dict(component=component),
              dict(kind='counter',before=first['scene']['tick'],after=prior.tick,
                   beforeEventId=first_id,afterEventId=last_id))
    log.check(label,g.frame,dict(recorded=recorded))
    log.close()
    return dict(machine=machine,samples=samples,recorded=recorded,events=log.events)


def commands_for(root,manifest,label,pin):
    if label=='record':
        return schedule(manifest['origin'],label)
    data = (root/'movie.json').read_bytes()
    require(digest(data)==pin and data==movie(manifest,schedule(manifest['origin'],'record')),'changed movie')
    return json.loads(data)['events'] if label=='replay' else schedule(manifest['origin'],label)


def policy_for(manifest):
    pins = {key: manifest[key] for key in ('arm','origin','firstFrame','contentSha256','xbeSha256',
                                            'emulatorSha256','serverSha256')}
    return dict(criteria(),platform='xbox',feature='restartReplay',pins=pins)


def sources():
    return [HERE/f for f in ('record.py','model.py','events.py')] + [
        HERE.parent/'runtime'/f for f in ('xboxsession.py','witness.py','presentation.py',
                                          'run.sh','private.sh','display.sha256','runtime.sha256')]


def run(root,origin,arm,probe,probe_shift=False,locate=False,first_frame=None,trace=False,policy=None):
    import xboxsession as session
    import witness
    disc,xbe = BUILD/'game.iso',BUILD/'default.xbe'
    code = witness.function(xbe,witness.SCENE)
    require(not (probe_shift and locate),'use a fixed origin for the shift probe')
    probe = probe or probe_shift or locate or trace
    require(root.is_absolute() and re.fullmatch('[a-z0-9._-]{1,80}',root.name),'run path')
    require(0<arm<origin,'invalid breakpoint window')
    require(probe or (first_frame is not None and arm<=first_frame<origin),'set first frame from scene hit')
    manifest = dict(runId=root.name,recordedUtc=datetime.now(timezone.utc).isoformat().replace('+00:00','Z'),
                    emulatorSha256=session.HOST,serverSha256=session.MCP,contentSha256=session.digest(disc),
                    xbeSha256=session.digest(xbe),origin=origin,arm=arm,probe=probe,criteria=criteria(),
                    firstFrame=first_frame or 0)
    manifest['policySha256'] = digest(encode(policy_for(manifest)))
    if not probe:
        expected = policy if policy is not None else json.loads((HERE/'policy-v1.json').read_bytes())
        require(encode(expected)==encode(policy_for(manifest)),'reviewed capture policy required')
        print('Xbox Replay',manifest['policySha256'],flush=True)
    root.mkdir()
    archive = root/'producer'
    archive.mkdir()
    manifest['producer'] = {}
    for path in sources():
        data = path.read_bytes()
        with (archive/path.name).open('xb') as output:
            output.write(data)
        manifest['producer'][path.name] = digest(data)
    baseline = pin = None
    for label in PHASES[:1] if probe else PHASES:
        folder = root/label
        commands = commands_for(root,manifest,label,pin)
        if probe_shift:
            commands = schedule(origin,'shift')
        with session.cold(disc,manifest['contentSha256'],folder,preview=probe) as g:
            result = play(g,folder,manifest,label,code,commands[:2] if probe else commands,baseline,
                          probe=probe,locate=locate,trace=trace)
            if label=='record' and not probe:
                baseline,machine = result['samples'],result['machine']
                data = movie(manifest,result['recorded'])
                with (root/'movie.json').open('xb') as file:
                    file.write(data)
                pin = digest(data)
            if not probe:
                require(machine==result['machine'],'machine changed across launches')
            print(label,g.frame,result['samples'][-1]['scene'],flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--origin',type=int,required=True)
    parser.add_argument('--arm',type=int,required=True)
    parser.add_argument('--first-frame',type=int)
    parser.add_argument('--probe',action='store_true')
    parser.add_argument('--probe-shift',action='store_true')
    parser.add_argument('--locate',action='store_true')
    parser.add_argument('--trace',action='store_true')
    run(**vars(parser.parse_args()))
