"""Require both externally pinned, complete Xbox proof bundles."""

import hashlib
import json
from pathlib import Path
import re

FEATURES = ('saveLoad', 'restartReplay')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            result.update(block)
    return result.hexdigest()


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items), 'ambiguous JSON')
    return obj


def check_pair(feature, public, full, pin):
    require(feature in FEATURES and sha(public) == pin, 'wrong public receipt digest')
    raw = public + b'\n' + full
    pub, proof = [json.loads(data, object_pairs_hook=unique) for data in (public, full)]
    require(pub['fullReceiptSha256'] == sha(full), 'wrong private receipt digest')
    require(not re.search(rb'"(?:admissionOnly|relabelledFromAdmission)"\s*:', raw),
            'rehearsal is not approval')
    run = pub['runId']
    require(isinstance(run, str) and run.strip(), 'missing run id')
    total = pub['total']
    require(type(total) is int and total > 0, 'empty proof')
    for receipt in (pub, proof):
        require(receipt['platform'] == 'xbox' and receipt['feature'] == feature and
                receipt['singleRun'] is True and receipt['runId'] == run and
                receipt.get('mode', 'full') == 'full', 'wrong proof identity')
        for key in ('passed', 'total'):
            n = receipt[key] if receipt is pub else receipt.get(key, total)
            require(type(n) is int and n == total, 'incomplete proof')
    checks = proof['checks']
    require(proof['format'] == 'helworks-proof-receipt/1' and proof['captureVerified'] is True
            and isinstance(checks, list) and len(checks) == total, 'missing checks or capture')
    ids = set()
    for check in checks:
        key = check['id']
        require(isinstance(key, str) and key and key not in ids and check['eventId']
                and check['ok'] is True and check['runId'] == run, 'invalid check')
        ids.add(key)
    return dict(runId=run, publicSha256=pin, fullReceiptSha256=sha(full), total=total)


def approve(folder, save_pin, replay_pin):
    result = {}
    for feature, pin in zip(FEATURES, (save_pin, replay_pin), strict=True):
        root = folder / feature
        result[feature] = check_pair(feature, (root/'receipt.json').read_bytes(),
                                     (root/'receipt-full.json').read_bytes(), pin)
    return result


def arguments(parser):
    parser.add_argument('--proofs', type=Path, required=True)
    parser.add_argument('--save-pin', required=True)
    parser.add_argument('--replay-pin', required=True)
