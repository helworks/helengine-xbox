"""Build or independently review a complete Xbox Timeline presentation offline."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

from timeline_audit import audit, native, FPS, encode, require
from media import CLIPS, digest, video

HERE = Path(__file__).resolve().parent
SITE = HERE.parents[4]/'helworks.github.io'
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


def public_documents(manifest, player, checks, events):
    """Publish localized summaries and artifact hashes without raw evidence or local paths."""
    public = {k: manifest[k] for k in ('platform','feature','timelineSource','video','videoFallback',
                                      'clips','recordedUtc','subject','bytes','fallbackBytes','sha256',
                                      'fallbackSha256')}
    receipt = dict(platform='xbox', feature='timelineSeek', runId=manifest['runId'], singleRun=True,
                   passed=len(checks), total=len(checks), fullReceiptSha256=manifest['receipt']['sha256'])
    qualification = dict(receipt, clipWindow=manifest['clipWindow'], policyId=manifest['criteria']['id'],
                         policySha256=digest(POLICY), runTimelineSha256=manifest['runTimeline']['sha256'],
                         masterSha256=manifest['master']['sha256'], logsSha256=[r['sha256'] for r in manifest['logs']],
                         preservation='The master, private journals, full timeline and receipt are retained separately.')
    pt = ('Xbox original no candidato isolado xemu 0028 r2. O 0027 apresentou falhas de IRQ com intervalos '
          'de 24 e 36 quadros. A correção desarma o temporizador de vídeo anterior ao restaurar um estado. '
          'Com checkpoints a cada 24 quadros, memória, registradores e imagem coincidem nas 11 buscas. '
          'Dez capturas por segundo, sem áudio.')
    en = ('Original Xbox on the isolated xemu 0028 r2 candidate. Build 0027 had IRQ failures with '
          '24- and 36-frame intervals. The fix disarms the previous video timer during state restoration. '
          'With checkpoints every 24 frames, memory, registers and pixels match on all 11 seeks. '
          'Ten captures per second, no audio.')
    es = ('Xbox original en el candidato aislado xemu 0028 r2. La versión 0027 presentó fallos de IRQ '
          'con intervalos de 24 y 36 cuadros. La corrección desactiva el temporizador de vídeo anterior '
          'al restaurar un estado. Con puntos de control cada 24 cuadros, memoria, registros e imagen '
          'coinciden en los 11 saltos. Diez capturas por segundo, sin audio.')
    receipt.update(date=manifest['recordedUtc'][:10], summary=pt, summaryEn=en, summaryEs=es,
                   timelineProfile=manifest['subject']['timelineProfile'],
                   compatibility=manifest['subject']['compatibility'],
                   evidencePreservation=qualification['preservation'])
    captions = [dict(t=e['t'], pt=e['what'], en=e['whatEn'], es=e['whatEs']) for e in events
                if e.get('checkId') in ('record','seek1','resume','end','control')]
    public.update(qualification=qualification, caption=pt, captionEn=en, captionEs=es, captions=captions,
                  sourceEvents=[e['id'] for e in events], inWindowChecks=[c['id'] for c in checks])
    return {'manifest.json':public, 'receipt.json':receipt, 'timeline.json':player}


def package(args, public, review):
    """Reconcile source journals before creating or reviewing the five public files."""
    root = args.root.resolve(strict=True)
    folder = root/'bundle'
    public = public.resolve()
    require(not root.is_relative_to(SITE.resolve()), 'keep native records outside the website')
    if not review:
        require(not public.exists() and not public.is_relative_to(SITE.resolve())
                and not public.is_relative_to(folder), 'stage in a new folder outside the site and private bundle')
    policy = json.loads(POLICY.read_bytes())
    criteria = {k:v for k,v in policy.items() if k not in ('platform','feature','pins')}
    start, frames, events, evidence = audit(args, policy)
    fps = FPS
    if not review:
        folder.mkdir()
    master, clips, geometry = video(folder, frames, fps, review)
    total = master['durationS']
    config = start['candidate']
    subject = dict(adapter='xemu', emulatorSha256=args.host_pin, stackSha256=args.stack_pin,
                   compatibility=config['compatibility'], candidateBuildSha256=args.build_pin,
                   bridgeSha256=config['bridgeSha256'],
                   timelineProfile=policy['profile'],
                   serverSha256=args.server_pin, contentSha256=config['iso'], xbeSha256=config['xbe'],
                   contentName='Original Xbox Demo Disc, Replay scene',
                   renderer=f'xemu native guest screenshots, {geometry} RGB24',
                   firstFrame=config['origin'],
                   clock='Relative guest frames. One frozen capture per command at 10 images/s. '
                         'Boot and entry checks precede frame zero. No audio.')
    source = b''.join(encode(dict(runId=start['runId'], event=e,
                                  raw=start['frames'][round(e['t']*fps)])) for e in events)
    path = folder/'events.jsonl'
    if review:
        require(path.read_bytes() == source, 'changed event log')
    else:
        with path.open('xb') as stream:
            stream.write(source)
    logs = [dict(path=path.name, sha256=digest(path))]
    common = dict(platform='xbox', feature='timelineSeek', runId=start['runId'], subject=subject,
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
    docs = public_documents(manifest, projection['player'], checks, events)
    if not review:
        public.mkdir()
    for name, data in docs.items():
        document(public, name, data, review)
    for clip in clips:
        path = public/clip['path']
        if not review:
            shutil.copyfile(folder/path.name, path)
        require(digest(path) == clip['sha256'], 'public video mismatch')
    require(all(f.is_file() and not f.is_symlink() for f in public.iterdir()), 'unexpected public link')
    require({f.name for f in public.iterdir()} == set(docs) | {c[0] for c in CLIPS}, 'unexpected public files')
    return dict(runId=start['runId'], checks=len(checks), frames=len(frames), fullApproval=True,
                receiptSha256=manifest['receipt']['sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('mode', choices=('build','review'))
    parser.add_argument('public', type=Path)
    options, flags = parser.parse_known_args()
    args = native.parse(['review', '--full', *flags])
    result = package(args, options.public, options.mode == 'review')
    print(json.dumps(result, indent=2))
