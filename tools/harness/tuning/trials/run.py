"""Cold private Xbox trials. Invoke only through runtime/run.sh."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import sys
import time

TUNING = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TUNING.parent / "runtime"), str(TUNING / "trace")]
import xboxsession as xb
from validate import validate

ISO = "b1987203976f00ea306a50de023d0950ffba131fab8603e71004841bf2aa2788"
IDENTITY = "b40df571b3d253e18a7015d23114837127b501f8425d1adf04fad3efc2072c0d"
PROFILES = dict(stock={}, cpu={"XBOX_CPU":"800"}, gpu={"XBOX_GPU":"800"},
                both={"XBOX_CPU":"800","XBOX_GPU":"800"},
                model={"IO_MODE":"model"},
                dvd={"IO_MODE":"model","DVD_READ":"16","DVD_SEEK":"16"},
                hdd={"IO_MODE":"model","HDD_READ":"16","HDD_WRITE":"16"},
                ram64={}, ram128={"XBOX_RAM":"128"})


def stage(root):
    """Install the pinned experimental trio in the private mount only."""
    xb.private_display()
    home = Path.home()
    xb.require(home.is_mount() and (home/"tmp").samefile("/tmp"), "invalid namespace")
    src = root / "host"
    xb.require(xb.digest(src/"identity.json") == IDENTITY, "wrong host identity")
    info = json.loads((src/"identity.json").read_bytes())
    dest = home / "tuned"
    (dest/"dist").mkdir(parents=True)
    for name in ("xemu","emucap-xemu-build.json","emucap-mcp","emucap-xemu-bridge"):
        target = (dest/"dist" if name in ("xemu","emucap-xemu-build.json") else dest) / name
        shutil.copyfile(src/name, target)
        xb.require(xb.digest(target) == info["sha256"][name], name)
        target.chmod(0o700)
    os.environ.update(EMUCAP_MCP_BIN=str(dest/"emucap-mcp"),
                      EMUCAP_XEMU_BIN=str(dest/"dist/xemu"),
                      EMUCAP_XEMU_BRIDGE_BIN=str(dest/"emucap-xemu-bridge"))


def observe(root, profile, rep, limit):
    """Collect only game hardware telemetry and independent launch receipts."""
    name = profile + rep
    local = Path.home() / name
    trace = Path.home() / (name + ".jsonl")
    disc = Path(os.environ["HELWORKS_SWEET_TEMP"])/"xbox/current-rendering.iso"
    expected = ISO
    probe = None
    raw = None
    if profile in ("ram64", "ram128"):
        folder = root/"ram"
        xb.require(xb.digest(folder/"manifest.json") ==
                   "4513477678f5ecb002fc7e0509ad43d4398df5b2159aef450e725e9aab4cb035", "wrong probe manifest")
        probe = json.loads((folder/"manifest.json").read_bytes())
        disc = folder/"game.iso"
        expected = "2eedf78829aad91ae5cad7931d9f5be676bdcee9714ebc69596502cdbd1e06c6"
        xb.require(probe["imageSha256"]==expected and probe["virtualAddress"]==0x32c000, "wrong image")
        xb.require(probe["memoryType"]=="cpu" and probe["bytes"]==64, "unexpected probe")
    config = dict(XBOX_CPU="100", XBOX_GPU="100", XBOX_RAM="64", IO_MODE="host",
                  DVD_READ="1", DVD_SEEK="1", HDD_READ="1", HDD_WRITE="1",
                  XBOX_TRACE=str(trace), IO_RUN_ID=secrets.token_hex(16))
    config.update(PROFILES[profile])
    overrides = {"HELWORKS_"+key:value for key,value in config.items()}
    before = set(Path("/tmp").glob("emu-*"))
    start = time.monotonic()
    with xb.cold(disc, expected, local, tuned=True, env_overrides=overrides) as guest:
        env = Path(f"/proc/{guest.pid}/environ").read_bytes().split(b"\0")
        for key,value in overrides.items():
            xb.require(f"{key}={value}".encode() in env, "missing "+key)
        guest.input([])
        while guest.frame < limit:
            guest.step(min(60,limit-guest.frame))
            guest.status()
            records = [json.loads(line) for line in trace.read_bytes().splitlines()]
            frames = [e for e in records if e["event"]=="frame"]
            first = next((r["frame"] for r in frames if r["draws"]), None)
            print(name,guest.frame,len(frames),first,round(time.monotonic()-start,2),flush=True)
            if probe:
                if guest.frame < min(limit,240):
                    continue
                try:
                    raw = guest.read(probe["virtualAddress"],64)
                except ValueError as error:
                    if "GDB memory read failed: E14" not in str(error) or guest.frame==limit:
                        raise
                    print(name,guest.frame,"probe page not mapped",flush=True)
                    continue
                if raw.startswith(b"XBR128M!") and int.from_bytes(raw[8:12],"little") in (2,3,4):
                    break
            elif first:
                break
    workspace, = set(Path("/tmp").glob("emu-*")) - before
    xb.require(workspace.resolve()==workspace and workspace.parent==Path("/tmp"),"unsafe workspace")
    log, = workspace.rglob("xemu.log")
    shutil.copyfile(log,local/"host.log")
    shutil.copyfile(trace,local/"nv2a.jsonl")
    journal = [json.loads(line) for line in (local/"journal.jsonl").read_bytes().splitlines()]
    xb.require(journal[-1]["method"]=="stop" and journal[-1]["response"]["stopped"],"missing stop")
    shutil.rmtree(workspace)
    result = dict(name=name, launch=guest.generation, identity=IDENTITY, iso=expected,
                  profile=config, frames=guest.frame, first_draw=first, ranking_eligible=False)
    if first:
        result["nv2a"] = validate(trace, partial=True)
    if probe:
        result["probe"] = dict(address=probe["virtualAddress"],raw=raw.hex())
        print(name,raw[:20].hex(),flush=True)
    result["hashes"] = {p.name:xb.digest(p) for p in local.iterdir() if p.is_file()}
    destination = root/"trials"/name
    destination.mkdir(parents=True,exist_ok=True)
    xb.require(destination.resolve()==destination,"unsafe destination")
    for filename in result["hashes"]:
        target = destination/filename
        xb.require(not target.is_symlink() and (not target.exists() or target.stat().st_nlink==1),filename)
        shutil.copyfile(local/filename,target)
    report = destination/"trial.json"
    xb.require(not report.is_symlink() and (not report.exists() or report.stat().st_nlink==1),"unsafe report")
    report.write_bytes(xb.encode(result)+b"\n")


def main():
    """Reuse the private X server but never the emulator, HDD or generation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles",nargs="+",choices=PROFILES)
    parser.add_argument("--limit",type=int,default=600)
    parser.add_argument("--repeat",choices=("A","B","AB"),default="AB")
    parser.add_argument("--wait-ram", type=int, default=0)
    args = parser.parse_args()
    xb.require(0 < args.limit <= 3000 and len(set(args.profiles))==len(args.profiles),"invalid route")
    root = Path(os.environ["HELWORKS_XBOX_BASE"]).parent/"tuning"
    stage(root)
    if any(p.startswith("ram") for p in args.profiles):
        deadline = time.monotonic()+args.wait_ram
        while not (root/"ram/manifest.json").exists() and time.monotonic()<deadline:
            time.sleep(2)
    for rep in args.repeat:
        for profile in args.profiles:
            observe(root,profile,rep,args.limit)


if __name__ == "__main__":
    main()
