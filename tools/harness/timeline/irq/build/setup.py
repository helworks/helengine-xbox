"""Build an offline patched xemu and two bound MCPs without touching official hosts."""
import argparse
import hashlib
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parents[2]
OUT = HARNESS.parents[2]/"builds/helengine-xbox/xbox/harness/timeline"
IMAGE = "sha256:b39c71be938e3ab01c3a8fe1d040d8fa7a8f4012805fb8ba048b5e032a9482d3"


def main():
    """Compile inside private memory mounts and publish only fully successful products."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lease",type=Path)
    parser.add_argument("--revision",type=int,required=True)
    args = parser.parse_args()
    folder = args.lease.resolve(strict=True)
    if folder.parent not in (Path("C:/sweet-temp"),Path("/mnt/c/sweet-temp")) or not folder.name.startswith("agent-"):
        raise ValueError("expected a Sweet Storage lease")
    if args.revision<1:
        raise ValueError("positive revision required")
    target = OUT/f"irq-host-r{args.revision}"
    if target.exists() or target.is_symlink() or OUT.resolve()!=OUT:
        raise ValueError("existing or redirected destination")
    for line in (HERE/"archives.sha256").read_text().splitlines():
        sha,name = line.split("  ")
        with (folder/name).open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=sha:
                raise ValueError("wrong archive "+name)
    stage = folder/f"products-r{args.revision}"
    stage.mkdir()
    subprocess.run(["docker","run","--rm","--pull","never","--network","none","--memory=10g","--cpus=4",
                    "--pids-limit","512","--cap-drop","ALL","--security-opt=no-new-privileges","--read-only",
                    "--user","1000:1000","--tmpfs","/tmp:rw,exec,size=8g,uid=1000,gid=1000",
                    "--tmpfs","/home/helena:rw,exec,size=8g,uid=1000,gid=1000","-e","HOME=/home/helena",
                    "-e","PYTHONDONTWRITEBYTECODE=1","-e",f"IRQ_REVISION={args.revision}",
                    "-v",folder.as_posix()+":/inputs:ro",
                    "-v",HARNESS.as_posix()+":/harness:ro","-v",stage.as_posix()+":/out:rw",
                    "-v",(OUT/"candidate-20261216-r1").as_posix()+":/original:ro",
                    "-v",(OUT/"prerequisites-20261216").as_posix()+":/proofs:ro",
                    IMAGE,"bash","/harness/timeline/irq/build/build.sh"],check=True)
    stage.rename(target)


if __name__=="__main__":
    main()
