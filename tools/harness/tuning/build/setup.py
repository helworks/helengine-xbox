"""Fetch read-only Xbox 0027 inputs and compile the local Linux candidate without network access."""
import argparse
import os
from pathlib import Path
import subprocess

IMAGE = "sha256:b39c71be938e3ab01c3a8fe1d040d8fa7a8f4012805fb8ba048b5e032a9482d3"
SOURCE = "dev/helworks-emu/emucap/adapters/xemu/work/xemu"
CACHE = "dev/helworks/builds/demodisc/xbox/saveload/rebuild-0027-r1"
HARNESS = Path(__file__).resolve().parents[2]
OUTPUT = HARNESS.parents[2] / "builds/helengine-xbox/xbox/harness/tuning/host"
ARCHIVES = {
    "sources.tgz": f"cd {SOURCE} && tar --format=posix --exclude=.git --exclude=./build "
                   "--exclude=./dist --exclude=./roms -cf - .",
    "cache.tgz": f"cd {CACHE} && tar --format=posix --exclude=ninja/qemu-system-i386.baseline "
                 "-cf - patched ninja candidate/dist/emucap-xemu-build.json",
    "rust.tgz": f"cd {CACHE} && tar --format=posix --exclude=mcp/.git/config "
                "--exclude=mcp/.git/hooks --exclude=mcp/.git/logs -cf - mcp cargo/registry target "
                "candidate/emucap-xemu-bridge -C /home/helena/.rustup/toolchains/stable-x86_64-unknown-linux-gnu bin lib",
}


def fetch(lease, filename, command):
    """Stream remote archives to a fresh Sweet Storage file and propagate remote pipeline errors."""
    remote = os.environ['HELWORKS_SSH_TARGET']
    if not remote or remote.startswith('-') or any(c.isspace() for c in remote):
        raise ValueError('expected the SSH alias of the build server')
    with (lease / filename).open("xb") as stream:
        subprocess.run(["ssh", "-o", "BatchMode=yes", remote, f'bash -o pipefail -c "{command} | gzip -1"'],
                       stdout=stream, check=True)


def image_present():
    """Check the exact native image digest instead of relying on a mutable local tag."""
    status = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", IMAGE],
                            capture_output=True, text=True)
    return status.returncode == 0 and status.stdout.strip() == IMAGE


def main():
    """Use a private unprivileged container with read-only inputs and ephemeral build directories."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lease", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    root = args.lease.resolve(strict=True)
    if root.parent not in (Path("C:/sweet-temp"), Path("/mnt/c/sweet-temp")) or not root.name.startswith("agent-"):
        raise ValueError("expected Sweet Storage lease")
    if not args.offline:
        for filename, command in ARCHIVES.items():
            fetch(root, filename, command)
        if not image_present():
            fetch(root, "image.tgz", "docker image save " + IMAGE)
            with (root / "image.tgz").open("rb") as stream:
                subprocess.run(["docker", "image", "load"], stdin=stream, check=True)
    if not image_present() or not all((root / name).is_file() for name in ARCHIVES):
        raise ValueError("missing local image or input archives")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    subprocess.run(["docker", "run", "--rm", "--pull", "never", "--network", "none",
                    "--memory=10g", "--cpus=6", "--pids-limit", "512", "--cap-drop", "ALL",
                    "--security-opt=no-new-privileges", "--read-only", "--user", "1000:1000",
                    "--tmpfs", "/tmp:rw,exec,size=8g,uid=1000,gid=1000",
                    "--tmpfs", "/home/helena:rw,exec,size=8g,uid=1000,gid=1000",
                    "-e", "HOME=/home/helena", "-e", "PYTHONDONTWRITEBYTECODE=1",
                    "-v", f"{root.as_posix()}:/inputs:ro", "-v", f"{HARNESS.as_posix()}:/harness:ro",
                    "-v", f"{OUTPUT.as_posix()}:/out:rw", IMAGE,
                    "bash", "/harness/tuning/build/build.sh"], check=True)


if __name__ == "__main__":
    main()
