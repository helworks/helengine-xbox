"""Build or independently review a complete Xbox Code presentation offline."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory, mkdtemp

from audit import audit
from events import LABELS, encode, require
from media import digest, video

HERE = Path(__file__).resolve().parent
SITE = HERE.parents[3]/'helworks.github.io'
POLICY = HERE/'policy-v1.json'


def document(folder, name, obj, review):
    """Write an exclusive document or verify its canonical bytes in read-only mode."""
    path = folder/name
    data = (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode()
    if review:
        require(path.read_bytes() == data, f'unexpected document {name}')
    else:
        with path.open('xb') as stream:
            stream.write(data)
    return dict(path=name, sha256=sha256(data).hexdigest())


def project(folder, run, manifest, policy):
    """Invoke the site's projection and validation against the preserved bundle."""
    return json.loads(subprocess.check_output(
        ['node', HERE/'project.mjs', SITE/'tools', folder],
        input=encode(dict(run=run, manifest=manifest, policy=policy))))


def endpoint_notes(path, start, frames):
    """Bind an optional human transcription to each reviewed final image, outside the policy."""
    if path is None:
        return None
    notes = json.loads(path.read_bytes())
    n = len(start['inputs'])
    require(notes['runId']==start['runId'] and notes['frame']==n
            and set(notes['images'])==set(LABELS), 'wrong visual review')
    for i,label in enumerate(LABELS,1):
        item = notes['images'][label]
        require(item['pngSha256']==frames[i*n-1][1] and
                all(type(item[k]) is int and 0<=item[k]<2**32 for k in ('updates','result')),
                'wrong reviewed screenshot')
    for version in 'AB':
        require(notes['images'][version+'1']==notes['images'][version+'2'],
                'inconsistent readings of the same image')
    return notes['images']


def public_documents(manifest, player, checks, events, values, n, notes=None):
    """Publish localized summaries and artifact hashes without raw evidence or local paths."""
    public = {k: manifest[k] for k in ('platform','feature','timelineSource','video','videoFallback',
                                      'clips','recordedUtc','subject','bytes','fallbackBytes','sha256',
                                      'fallbackSha256')}
    receipt = dict(platform='xbox', feature='codeRerun', runId=manifest['runId'], singleRun=True,
                   passed=len(checks), total=len(checks), fullReceiptSha256=manifest['receipt']['sha256'])
    qualification = dict(receipt, clipWindow=manifest['clipWindow'], policyId=manifest['criteria']['id'],
                         policySha256=digest(POLICY), runTimelineSha256=manifest['runTimeline']['sha256'],
                         masterSha256=manifest['master']['sha256'], logsSha256=[r['sha256'] for r in manifest['logs']],
                         preservation='The master, private journals, full timeline and receipt are retained separately.')
    a, b = values['A1'], values['B1']
    fps = player['video']['fps']
    pt = (f'Quatro partidas do Demo Disc do Xbox com os mesmos comandos. Cada trecho começa no menu visível, após a inicialização do console e o carregamento inicial. '
          f'No quadro {n}, o resultado em memória é {a} em A e {b} em B. Vídeo sem áudio a {fps} fps.')
    en = (f'Four Xbox Demo Disc runs with the same inputs. Each segment starts at the visible menu after console startup and initial loading. '
          f'At frame {n}, the result in memory is {a} on A and {b} on B. Silent video at {fps} fps.')
    es = (f'Cuatro partidas del Demo Disc de Xbox con las mismas entradas. Cada segmento empieza en el menú visible, tras el arranque de la consola y la carga inicial. '
          f'En el cuadro {n}, el resultado en memoria es {a} en A y {b} en B. Vídeo sin audio a {fps} fps.')
    if notes:
        ticks = {c['id'].split('.')[0]: c['evidence']['after'] for c in checks
                 if c['id'].endswith('.scene.counter')}
        displayed_a, displayed_b = notes['A1']['result'], notes['B1']['result']
        timing = {label:(item['updates'],ticks[label]) for label,item in notes.items()}
        if len(set(timing.values()))==1:
            shown, sampled = timing['A1']
            pt += (f' A última imagem de cada trecho mostra a atualização {shown}, com {displayed_a} em A '
                   f'e {displayed_b} em B. A leitura de memória corresponde à atualização {sampled}.')
            en += (f' Each final image shows update {shown}, with {displayed_a} on A and {displayed_b} on B. '
                   f'The memory sample corresponds to update {sampled}.')
            es += (f' La última imagen de cada segmento muestra la actualización {shown}, con {displayed_a} en A '
                   f'y {displayed_b} en B. La lectura de memoria corresponde a la actualización {sampled}.')
        else:
            pt += f' A última imagem mostra {displayed_a} em A e {displayed_b} em B.'
            en += f' The final image shows {displayed_a} on A and {displayed_b} on B.'
            es += f' La última imagen muestra {displayed_a} en A y {displayed_b} en B.'
    receipt.update(date=manifest['recordedUtc'][:10], summary=pt, summaryEn=en, summaryEs=es,
                   evidencePreservation=qualification['preservation'])
    captions = [dict(t=e['t'], pt=e['what'], en=e['whatEn'], es=e['whatEs']) for e in events
                if e.get('checkId','').endswith(('.menu.start','.result'))]
    public.update(qualification=qualification, caption=pt, captionEn=en, captionEs=es, captions=captions,
                  sourceEvents=[e['id'] for e in events], inWindowChecks=[c['id'] for c in checks])
    return {'manifest.json':public, 'receipt.json':receipt, 'timeline.json':player}


PUBLIC = {'clip.mp4','clip-h264.mp4','manifest.json','timeline.json','receipt.json'}
PRIVATE = PUBLIC - {'receipt.json'} | {'master.mp4','receipt-full.json','run-timeline.json'}


def approved_target(path, names):
    """Refuse links and unrelated files before replacing a previously staged directory."""
    require(not path.is_symlink() and path.absolute() == path.resolve(), 'linked destination')
    if path.exists():
        require({f.name for f in path.iterdir()} == names and
                all(f.is_file() and not f.is_symlink() for f in path.iterdir()), 'unexpected target contents')
        manifest = json.loads((path/'manifest.json').read_bytes())
        require(manifest['platform']=='xbox' and manifest['feature']=='codeRerun', 'wrong target proof')


def install(work, private, public):
    """Swap validated directories on the same volume and reverse any partial installation."""
    targets = [(work/'bundle',private,PRIVATE), (work/'public',public,PUBLIC)]
    # Keep recovery copies outside TemporaryDirectory until installation or rollback completes.
    recovery = Path(mkdtemp(prefix='proof-rollback-',dir=work.parent))
    undo = []
    try:
        for source, target, names in targets:
            approved_target(target,names)
            if target.exists():
                backup = recovery/source.name
                target.rename(backup)
                undo.append((backup,target))
            source.rename(target)
            undo.append((target,source))
    except BaseException:
        try:
            for source,target in reversed(undo):
                source.rename(target)
        except OSError as error:
            raise RuntimeError(f'Could not roll back both directories. Retain {recovery}') from error
        recovery.rmdir()
        raise
    recovery.rename(work/'superseded')


def package(root, public, review, endpoint_review=None):
    """Reconcile journals before publishing either directory into its fixed local staging location."""
    root = root.resolve(strict=True)
    folder = root/'bundle'
    public = public.absolute()
    if review:
        return project_files(root,folder,public,True,endpoint_review)
    lease = Path(os.environ['HELWORKS_SWEET_TEMP'])
    require(lease.parent == Path('C:/sweet-temp') and lease.resolve(strict=True) == lease, 'private lease required')
    require(not root.is_relative_to(SITE.resolve()) and not public.resolve().is_relative_to(SITE.resolve())
            and not public.is_relative_to(folder)
            and not root.is_relative_to(public), 'use a separate staging directory outside the website')
    approved_target(folder,PRIVATE)
    approved_target(public,PUBLIC)
    with TemporaryDirectory(dir=lease) as directory:
        work = Path(directory)
        for label in LABELS:
            (work/label).mkdir()
            shutil.copyfile(root/label/'events.jsonl', work/label/'events.jsonl')
        result = project_files(root,work/'bundle',work/'public',False,endpoint_review)
        install(work,folder,public)
        return result


def project_files(root, folder, public, review, endpoint_review=None):
    """Assemble the full private run, validate it against the site and project its public files."""
    policy = json.loads(POLICY.read_bytes())
    criteria = {k:v for k,v in policy.items() if k not in ('platform','feature')}
    start, frames, events, values, evidence = audit(root, policy)
    notes = endpoint_notes(endpoint_review, start, frames)
    if notes:
        evidence['endpointReviewSha256'] = digest(endpoint_review)
    n = len(start['inputs'])
    fps = start['fps']
    if not review:
        folder.mkdir()
    master, clips, geometry = video(folder, frames, fps, review)
    total = master['durationS']
    subject = {k:start[k] for k in ('emulatorSha256','serverSha256','contentSha256','contentBSha256')}
    subject.update(adapter='xemu', contentName='Xbox Demo Disc, Rendering and Code Iteration, ISO A and B',
                   renderer=f'xemu native frozen guest frames, {geometry} RGB24',
                   pairSha256=policy['pairSha256'], routeSha256=policy['routeSha256'],
                   inputSha256=sha256(encode(start['inputs'])).hexdigest(),
                   armMenu=start["armMenu"], armScene=start["armScene"], firstFrame=start['firstFrame'],
                   clock=f'Console startup and loading excluded. Steps 1 through {n} from menu hit at xemu frame {start["firstFrame"]} at {fps} fps per launch, A1 A2 B1 B2, no audio')
    logs = [dict(path=f'../{label}/events.jsonl', sha256=digest(root/label/'events.jsonl')) for label in LABELS]
    common = dict(platform='xbox', feature='codeRerun', runId=start['runId'], subject=subject,
                  master=master, logs=logs, criteria=criteria)
    run = dict(common, format='helworks-proof-run/1', timeBase='run', durationS=total, fps=fps,
               recordedUtc=start['recordedUtc'], start=dict(frame=0,state='frozen'), events=events)
    common.update(singleRun=True, runTimeline=document(folder, 'run-timeline.json', run, review))
    checks = [dict(id=e['checkId'], eventId=e['id'], runId=start['runId'], ok=e['ok'],
                   **({'evidence':e['evidence']} if 'evidence' in e else {}))
              for e in events if e['type'] == 'check']
    receipt = dict(common, format='helworks-proof-receipt/1', checks=checks, captureVerified=True,
                   policySha256=digest(POLICY), evidence=evidence)
    manifest = dict(common, receipt=document(folder, 'receipt-full.json', receipt, review),
                    recordedUtc=start['recordedUtc'], timelineSource='recording',
                    clips=clips, clipWindow=dict(startS=0,endS=total), video=clips[0]['path'],
                    videoFallback=clips[1]['path'], bytes=(folder/clips[0]['path']).stat().st_size,
                    fallbackBytes=(folder/clips[1]['path']).stat().st_size, sha256=clips[0]['sha256'],
                    fallbackSha256=clips[1]['sha256'])
    document(folder, 'manifest.json', manifest, review)
    projection = project(folder, run, manifest, policy)
    document(folder, 'timeline.json', projection['timeline'], review)
    docs = public_documents(manifest, projection['player'], checks, events, values, n, notes)
    if not review:
        public.mkdir()
    for name, data in docs.items():
        document(public, name, data, review)
    for clip in clips:
        path = public/clip['path']
        if not review:
            shutil.copyfile(folder/path.name, path)
        require(digest(path) == clip['sha256'], 'public video mismatch')
    approved_target(folder, PRIVATE)
    approved_target(public, PUBLIC)
    return dict(runId=start['runId'], checks=len(checks), results=values, fullApproval=True,
                receiptSha256=manifest['receipt']['sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('build','review'))
    parser.add_argument('root', type=Path)
    parser.add_argument('public', type=Path)
    parser.add_argument('--endpoint-review', type=Path, help='private transcription of the four final images')
    args = parser.parse_args()
    print(json.dumps(package(args.root, args.public, args.mode == 'review', args.endpoint_review), indent=2))
