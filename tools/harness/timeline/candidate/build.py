"""Build a disposable Timeline server from the exact 0027 Cargo archive offline."""

import argparse
import json
from pathlib import Path
import subprocess

from gate import approve, arguments, file_sha, require

HERE = Path(__file__).resolve().parent
IMAGE = 'sha256:b39c71be938e3ab01c3a8fe1d040d8fa7a8f4012805fb8ba048b5e032a9482d3'
ARCHIVE = 'f1e817aef695a85af1c5ec099e0ef925197556150bfcc211445271ad54dcc4bb'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    parser.add_argument('lease', type=Path)
    parser.add_argument('--archive', type=Path, required=True)
    args = parser.parse_args()
    proofs = args.proofs.resolve(strict=True)
    pins = approve(proofs, args.save_pin, args.replay_pin)
    lease = args.lease.resolve(strict=True)
    require(lease.parent in (Path('C:/sweet-temp'), Path('/mnt/c/sweet-temp'))
            and lease.name.startswith('agent-'), 'expected private Sweet Storage reservation')
    archive = args.archive.resolve(strict=True)
    require(file_sha(archive) == ARCHIVE, 'unreviewed Cargo cache')
    out = lease/'timeline-server'
    out.mkdir(mode=0o700)
    subprocess.run(['docker', 'run', '--rm', '--network=none', '--pull=never', '--read-only',
                    '--user=1000:1000', '--cap-drop=ALL', '--security-opt=no-new-privileges',
                    '--cpus=4', '--memory=10g', '--pids-limit=512',
                    '--tmpfs', '/home/helena:rw,exec,size=8g,uid=1000,gid=1000',
                    '-e', 'HOME=/home/helena', '-e', 'CARGO_NET_OFFLINE=true',
                    '-v', f'{archive.as_posix()}:/rust.tgz:ro',
                    '-v', f'{proofs.as_posix()}:/proofs:ro',
                    '-v', f'{HERE.as_posix()}:/scripts:ro', '-v', f'{out.as_posix()}:/out:rw',
                    IMAGE, 'python3', '-B', '/scripts/private_build.py', args.save_pin, args.replay_pin],
                   check=True)
    receipt = json.loads((out/'build.json').read_bytes())
    require(receipt['proofs'] == pins and receipt['server'] == file_sha(out/'emucap-mcp'),
            'unexpected build output')
    print(receipt['server'])


if __name__ == '__main__':
    main()
