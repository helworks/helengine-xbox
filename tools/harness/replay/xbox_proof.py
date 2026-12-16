"""Build or independently review a complete Xbox Replay presentation offline."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

from audit import audit
from model import PHASES, FPS, encode, require
from media import CLIPS, digest, video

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


def public_documents(manifest, player, checks, events, digital_input):
    """Publish localized summaries and artifact hashes without raw evidence or local paths."""
    public = {k: manifest[k] for k in ('platform','feature','timelineSource','video','videoFallback',
                                      'clips','recordedUtc','subject','bytes','fallbackBytes','sha256',
                                      'fallbackSha256')}
    receipt = dict(platform='xbox', feature='restartReplay', runId=manifest['runId'], singleRun=True,
                   passed=len(checks), total=len(checks), fullReceiptSha256=manifest['receipt']['sha256'])
    qualification = dict(receipt, clipWindow=manifest['clipWindow'], policyId=manifest['criteria']['id'],
                         policySha256=digest(POLICY), runTimelineSha256=manifest['runTimeline']['sha256'],
                         masterSha256=manifest['master']['sha256'], logsSha256=[r['sha256'] for r in manifest['logs']],
                         preservation='The master, private journals, full timeline and receipt are retained separately.')
    pt = ('Quatro partidas do Xbox original desde o início. A reprodução dos 16 botões coincide em '
          '33 pontos. Trocar A por B ou atrasar A em um quadro altera o estado do jogo. Vídeo sem áudio.')
    en = ('Four cold boots on the original Xbox. Replaying all 16 buttons matches at 33 checkpoints. '
          'Replacing A with B or delaying A by one frame changes game state. Silent video.')
    es = ('Cuatro arranques en frío de Xbox original. La repetición de los 16 botones coincide en '
          '33 puntos. Cambiar A por B o retrasar A un cuadro altera el estado del juego. Vídeo sin audio.')
    require(digital_input['inputSha256']==manifest['subject']['inputSha256'],'different input recording')
    receipt.update(date=manifest['recordedUtc'][:10], summary=pt, summaryEn=en, summaryEs=es,
                   digitalInput=digital_input,
                   evidencePreservation=qualification['preservation'])
    captions = [dict(t=e['t'], pt=e['what'], en=e['whatEn'], es=e['whatEs']) for e in events
                if e.get('checkId','').endswith(('.boot','.origin','.replay','.substitute','.shift'))]
    public.update(qualification=qualification, caption=pt, captionEn=en, captionEs=es, captions=captions,
                  sourceEvents=[e['id'] for e in events], inWindowChecks=[c['id'] for c in checks])
    return {'manifest.json':public, 'receipt.json':receipt, 'timeline.json':player}


def package(root, public, review):
    """Reconcile source journals before creating or reviewing the five public files."""
    root = root.resolve(strict=True)
    folder = root/'bundle'
    public = public.resolve()
    if not review:
        require(not public.exists() and not public.is_relative_to(SITE.resolve())
                and not public.is_relative_to(folder), 'stage in a new folder outside the site and private bundle')
    policy = json.loads(POLICY.read_bytes())
    criteria = {k:v for k,v in policy.items() if k not in ('platform','feature','pins')}
    start, frames, events, evidence = audit(root, policy)
    fps = FPS
    if not review:
        folder.mkdir()
    master, clips, geometry = video(folder, frames, fps, review)
    total = master['durationS']
    subject = {k:start[k] for k in ('emulatorSha256','serverSha256','contentSha256','xbeSha256')}
    subject.update(adapter='xemu',contentName='Xbox Demo Disc, Replay',
                   renderer=f'xemu guest screenshot, {geometry} RGB24',
                   firstFrame=start['firstFrame'],
                   inputSha256=evidence['movie.json'],
                   clock='60 guest vblanks per second from scene entry in each of four boots, no audio')
    logs = [dict(path=f'../{label}/events.jsonl', sha256=digest(root/label/'events.jsonl')) for label in PHASES]
    common = dict(platform='xbox', feature='restartReplay', runId=start['runId'], subject=subject,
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
    docs = public_documents(manifest, projection['player'], checks, events, evidence['digitalInput'])
    if not review:
        public.mkdir()
    for name, data in docs.items():
        document(public, name, data, review)
    for clip in clips:
        path = public/clip['path']
        if not review:
            shutil.copyfile(folder/path.name, path)
        require(digest(path) == clip['sha256'], 'public video mismatch')
    require({f.name for f in public.iterdir()} == set(docs) | {c[0] for c in CLIPS}, 'unexpected public files')
    return dict(runId=start['runId'], checks=len(checks), frames=len(frames), fullApproval=True,
                receiptSha256=manifest['receipt']['sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('build','review'))
    parser.add_argument('root', type=Path)
    parser.add_argument('public', type=Path)
    args = parser.parse_args()
    print(json.dumps(package(args.root, args.public, args.mode == 'review'), indent=2))
