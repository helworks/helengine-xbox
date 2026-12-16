"""Verify each distinct edited Xbox disc against an independent boot."""
import argparse
import json
from statistics import median
import shutil

from replay import emulator, native, output, request
import sys
sys.path.insert(0,str(native.HERE.parent/'runtime'))
from record import FIRST_FRAME, INPUTS

START, END = 1840, 1854


def report(source,control,boot=None):
    """Compare each replay with the corresponding disc after an independent boot."""
    if FIRST_FRAME!=1694 or FIRST_FRAME+len(INPUTS)<END:
        raise ValueError('expected the reviewed Xbox menu route')
    rows,verified = [],{}
    folders = sorted((d for d in source.iterdir() if d.is_dir() and d.name.isdigit()),key=lambda d:int(d.name))
    for index,folder in enumerate(folders):
        file = folder/'preview.json'
        item = json.loads(file.read_bytes())
        digest = item['iso']
        if int(file.parent.name)!=index or native.sha(file.parent/'game.iso')!=digest:
            raise ValueError('missing or damaged input')
        if item['mode']=='checkpoint':
            if ((item['start'],item['end'])!=(START,END) or item['patchBytes'] not in (1,2,5,6,7)):
                raise ValueError('invalid preview')
        elif item['mode']!='cold' or item['mounted']!=digest or item['patchBytes']!=0:
            raise ValueError('unknown replay mode')
        if item['end']!=END or item['routeFrame']!=END:
            raise ValueError('unexpected end')
        if digest not in verified:
            directory = control/f'{index:02d}'
            if boot:
                directory.mkdir()
                shutil.copyfile(file.parent/'game.iso',directory/'game.iso')
                for product in (native.XBE,native.MAP,native.PE):
                    if (file.parent/product).exists():
                        shutil.copyfile(file.parent/product,directory/product)
                fresh = request(boot,control.name,index,digest,True)
                (directory/'cold.json').write_text(json.dumps(fresh,indent=2)+'\n')
            fresh = json.loads((directory/'cold.json').read_bytes())
            if fresh['mode']!='cold' or fresh['iso']!=digest or native.sha(directory/'game.iso')!=digest:
                raise ValueError('invalid control')
            journal = [json.loads(r) for r in (directory/'cold/journal.jsonl').read_bytes().splitlines()]
            launch, = [r['response'] for r in journal if r['method']=='launch']
            stop, = [r['response'] for r in journal if r['method']=='stop']
            save, = [r['response'] for r in journal if r['method']=='save_state']
            if (save['status']!='completed' or save['content_binding']['binding']['content']['digest']!=digest
                    or any(r['method'] in ('write_memory','load_state') for r in journal)
                    or not stop['stopped'] or launch['launch_id']!=stop['launch_id']
                    or journal[-3]['method']!='screenshot'
                    or journal[-3]['response']['frame']!=END
                    or journal[-3]['response']['rgb']!=fresh['state']['rgb']
                    or journal[-2]['method']!='get_state' or journal[-2]['response']['state']!=fresh['state']['registers']
                    or stop['launch_id']!=fresh['session'] or launch['start_frozen'] is not True
                    or next(r['response'] for r in journal if r['method']=='status')['launch_start']['boundary']!='pre_first_instruction'):
                raise ValueError('not an independent control')
            verified[digest] = fresh
        ref = verified[digest]
        state = item['state']
        if not (item['session']!=ref['session'] and item['routeFrame']==ref['routeFrame']==END
                and ref['state']==state and len(state['registers'])==16):
            changed = [k for k,v in state.items() if ref['state'].get(k)!=v]
            raise ValueError(f'{index}: cold mismatch {changed}')
        if not index:
            setup = item['setup_s']
        rows.append(dict(variant=item['version'],mode=item['mode'],iso=digest,result=state['result'],
                         rgb=state['rgb'],codegenMs=round(item['codegen_s']*1000,3),
                         discMs=round(item['edit_to_iso_s']*1000,3),resultMs=round(item['edit_to_result_s']*1000,3)))
        if boot:
            print(index,item['version'],state['result'],state['rgb'][:10],flush=True)
    if len(rows)<2 or len(verified)<2 or len(set(r['session'] for r in verified.values()))!=len(verified):
        raise ValueError('insufficient evidence')
    warm = rows[1:]
    return dict(coldMatches=len(verified),setupMs=round(setup*1000,3),warm=summarize(warm),
                compatible=summarize([r for r in warm if r['mode']=='checkpoint']),samples=rows)


def summarize(values):
    """Compute latency from the original measurements in milliseconds."""
    if not values:
        return None
    return dict(count=len(values),**{stat+key:round(agg(r[key] for r in values),3)
                for stat,agg in [('median_',median),('max_',max)] for key in ('discMs','resultMs')})


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('control')
    parser.add_argument('--offline',action='store_true')
    args = parser.parse_args()
    src,dest = output(args.run),output(args.control)
    if args.offline:
        print(json.dumps(report(src,dest),indent=2))
    else:
        dest.mkdir()
        with emulator() as launch:
            result = report(src,dest,launch)
        (dest/'comparison.json').write_text(json.dumps(result,indent=2)+'\n')
        print({k:v for k,v in result.items() if k!='samples'})
