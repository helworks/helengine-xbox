"""Audit the paired private Demo Disc trials and their partial NV2A traces."""
import argparse
import json
from pathlib import Path
import sys

from run import IDENTITY, ISO, PROFILES, TUNING, xb
from validate import validate
from xboxsession import require

sys.path.insert(0, str(TUNING / "ram"))
from verify import verify


def receipts(log, config):
    """Recalculate each clock sample and match the host IO and RAM settings."""
    lines = log.read_text(errors="replace").splitlines()
    clocks = [json.loads(s.split(" ", 1)[1]) for s in lines if s.startswith("HELWORKS_XBOX_CLOCKS ")]
    io, = [json.loads(s.split(" ", 1)[1]) for s in lines if s.startswith("HELWORKS_IO ")]
    ram, = [json.loads(s.split(" ", 1)[1]) for s in lines if s.startswith("HELWORKS_XBOX_RAM ")]
    require(io["run_id"] == config["IO_RUN_ID"] and io["mode"] == {"host":"host","model":"paced"}[config["IO_MODE"]] and
            io["clock"] == "host-monotonic" and
            io["io"] == {k.lower():int(config[k]) for k in ("DVD_READ","DVD_SEEK","HDD_READ","HDD_WRITE")},
            "wrong IO profile")
    mib = int(config["XBOX_RAM"])
    require(ram == dict(event="active", mib=mib, bytes=mib<<20), "wrong memory")
    samples = dict(cpu=0,ptimer=0)
    for record in clocks:
        phase = record["phase"]
        require(record["cpu"]==int(config["XBOX_CPU"]) and record["gpu"]==int(config["XBOX_GPU"]),
                "wrong clock profile")
        if phase == "config":
            continue
        base = record["base"]
        expected = base*100//record["cpu"] if phase=="cpu" else base*record["gpu"]//100
        require(record["adjusted"]==expected and record["samples"]==1<<samples[phase], "clock mismatch")
        samples[phase] += 1
    require(clocks[0]["phase"]=="config" and samples["cpu"]>0, "incomplete clock records")
    return samples


def audit(root, profile, rep):
    """Require pinned host and media, exact step counts and a confirmed guest shutdown."""
    directory = root/"trials"/(profile+rep)
    result = json.loads((directory/"trial.json").read_bytes())
    require(result["identity"]==IDENTITY==xb.digest(root/"host/identity.json") and
            result["name"]==directory.name and result["ranking_eligible"] is False, "wrong identity")
    config = result["profile"]
    expected = dict(XBOX_CPU="100",XBOX_GPU="100",XBOX_RAM="64",IO_MODE="host",
                    DVD_READ="1",DVD_SEEK="1",HDD_READ="1",HDD_WRITE="1")
    expected.update(PROFILES[profile])
    require(all(config[k]==v for k,v in expected.items()), "profile mismatch")
    for key in ("host.log","nv2a.jsonl","journal.jsonl","mcp.log"):
        require(result["hashes"][key]==xb.digest(directory/key), "altered "+key)
    counts = receipts(directory/"host.log",config)
    journal = [json.loads(line) for line in (directory/"journal.jsonl").read_bytes().splitlines()]
    launch, = [r for r in journal if r["method"]=="launch"]
    sidecar = json.loads((root/"host/emucap-xemu-build.json").read_bytes())
    require(launch["response"]["host_build"]==sidecar and launch["params"]["sound"] is False and
            launch["params"]["start_frozen"] and launch["response"]["launch_id"]==result["launch"],
            "wrong launch")
    require(journal[-1]["method"]=="stop" and journal[-1]["response"]["stopped"] and
            journal[-1]["response"]["processes"]["completed"],"missing shutdown")
    frame = 0
    step_ns = 0
    for row in journal:
        event = row["response"]
        if row["method"]=="step":
            require(event["clock"]=="nv2a_vblank_guest_time" and event["start_frame"]==frame
                    and event["status"]=="completed" and event["state"]=="frozen" and
                    0<event["count"]==event["requested"],"invalid advancement")
            step_ns += row["endNs"] - row["startNs"]
            frame += event["count"]
            require(event["end_frame"]==frame,"unexpected endpoint")
        elif row["method"]=="status":
            require(event["state"]=="frozen" and event["frame"]==frame, "wrong frame")
    row = dict(name=directory.name,launch=result["launch"],run_id=config["IO_RUN_ID"],
               frames=frame,clock_samples=counts,step_ns=step_ns)
    require(result["frames"]==frame, "unexpected total")
    if profile.startswith("ram"):
        manifest = json.loads((root/"ram/manifest.json").read_bytes())
        require(result["iso"]==manifest["imageSha256"]==xb.digest(root/"ram/game.iso") and
                result["probe"]["address"]==manifest["virtualAddress"], "wrong probe")
        memory = [r["response"] for r in journal if r["method"]=="read_memory"]
        require(memory and memory[-1]["address"]==manifest["virtualAddress"] and
                memory[-1]["length"]==64 and memory[-1]["memory_type"]=="cpu" and
                memory[-1]["hex"]==result["probe"]["raw"],"altered memory report")
        raw = bytes.fromhex(memory[-1]["hex"])
        reported = int.from_bytes(raw[16:20],"little")
        row["ram"] = verify(raw,reported)
        row["requested_mib"] = int(config["XBOX_RAM"])
        row["capacity_passed"] = reported == row["requested_mib"]
        require(validate(directory/"nv2a.jsonl",partial=True)["frames"]==frame, "wrong probe boundary")
    else:
        require(result["iso"]==ISO, "wrong disc")
        trace = directory/"nv2a.jsonl"
        totals = validate(trace,partial=True)
        require(totals==result["nv2a"] and totals["frames"]==frame,"trace mismatch")
        with trace.open("rb") as stream:
            first = next(r["frame"] for r in map(json.loads,stream) if r.get("draws"))
        require(first==result["first_draw"],"wrong first draw")
        row.update(first_draw=first,draws=totals["draws"],dispatches=totals["dispatches"],
                   words=totals["words"],virtual_ns=totals["lastVirtualNs"],exit_seal=totals["complete"])
    return row


def review(root, profiles, repeats="AB"):
    """Keep independent replicas, including any differences, without ranking them."""
    rows = [audit(root,p,r) for p in profiles for r in repeats]
    for key in ("launch","run_id"):
        require(len({row[key] for row in rows})==len(rows),"reused "+key)
    return dict(identity=IDENTITY, ranking_eligible=False, trials=rows)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--ram",action="store_true")
    args = parser.parse_args()
    selected = [p for p in PROFILES if p.startswith("ram")==args.ram]
    result = review(args.root,selected,"A" if args.ram else "AB")
    print(json.dumps(result,indent=2))
    if args.ram and not all(row["capacity_passed"] for row in result["trials"]):
        raise SystemExit("Requested memory unavailable to the guest")
