"""Prepare the pinned Xbox SaveLoad kit with repeatable camera movements."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tarfile


def digest(path):
    """Identify the exact producer, reviewer or external input bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def edit(path, replacements):
    """Reject drift in any of the independent protocol assertions."""
    data = path.read_bytes()
    for old, new in replacements:
        if data.count(old.encode()) != 1:
            raise ValueError(f"Unexpected source in {path}: {old}")
        data = data.replace(old.encode(), new.encode())
    path.write_bytes(data)


def refresh(index):
    """Retain membership and ordering while binding the changed code."""
    rows = index.read_text(encoding="ascii").splitlines()
    names = [line.split("  ", 1)[1] for line in rows]
    index.write_bytes("".join(f"{digest(index.parent / name)}  {name}\n" for name in names).encode())
    return digest(index)


def prepare(archive, output):
    """Derive a separate kit with the original frame numbers, policies and guards."""
    if digest(archive) != "2404a998072ceb3680abc3cf647f78c3e07afa911ca4cf23ed8aaad0c0d93d15":
        raise ValueError("Unexpected Xbox capture kit")
    output.mkdir(mode=0o700)
    # Extract only regular files from the pinned tar, including on Python 3.11.
    with tarfile.open(archive) as tar:
        for member in tar:
            if not member.isfile() or not all(piece and piece not in (".", "..")
                                              for piece in member.name.split("/")):
                raise ValueError(member.name)
            target = output / member.name
            if not target.resolve().is_relative_to(output.resolve()):
                raise ValueError(member.name)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with target.open("xb") as destination, tar.extractfile(member) as source:
                destination.write(source.read())
            target.chmod(0o600)
    pair = output / "pair-20261215"
    review = output / "record-review-20261215"
    post = output / "post-20261215"
    # Tilt, then pan. Replay the identical two inputs after each restoration.
    edit(pair / "guest/collect.py", [
        ("step('continuation',C,60)", "act('continuation','tap',C,buttons=['up'],press_frames=30,after_frames=30)"),
        ("step('later',D,120)", "act('later','tap',D,buttons=['right'],press_frames=42,after_frames=78)"),
        ("step(f'continue{i}',C,60,'continuation')", "act(f'continue{i}','tap',C,'continuation',buttons=['up'],press_frames=30,after_frames=30)"),
        ("step(f'later{i}',D,120,'later')", "act(f'later{i}','tap',D,'later',buttons=['right'],press_frames=42,after_frames=78)"),
        ("tapped=['a'],press_frames=12", "tapped=params['buttons'],press_frames=params['press_frames']"),
    ])
    edit(pair / "video.py", [
        ('return metrics', 'check(len({hashes[k] for k in ("origin","continuation","later")}) == 3, "camera static")\n    return metrics')
    ])
    producer = refresh(pair / "record.sha256")
    guest = review / "guest_audit.py"
    old_guest = digest(guest)
    edit(guest, [
        ("same(r, dict(state='frozen', tapped=['a'], press_frames=12,",
         "key, duration = {2632: ('a',12), 2944: ('a',12), 3004: ('up',30), 3124: ('right',42)}[frame]\r\n"
         "        same(r, dict(state='frozen', tapped=[key], press_frames=duration,"),
        ("after_frames=frame-before-12", "after_frames=frame-before-duration"),
        ("step('continuation', 60, C)", "'continuation', 'tap', dict(buttons=['up'], press_frames=30, after_frames=30), C"),
        ("step('later', 120, D)", "'later', 'tap', dict(buttons=['right'], press_frames=42, after_frames=78), D"),
        ("step('continue'+suffix, 60, C)", "'continue'+suffix, 'tap', dict(buttons=['up'], press_frames=30, after_frames=30), C"),
        ("step('later'+suffix, 120, D)", "'later'+suffix, 'tap', dict(buttons=['right'], press_frames=42, after_frames=78), D"),
    ])
    edit(post / "checks.py", [
        ("elif label in ('render','origin'):", """elif label in ('continuation','continue1','continue2','later','later1','later2'):
        key, duration = {3004: ('up',30), 3124: ('right',42)}[frame]
        fields(row,method='tap',params=dict(buttons=[key],press_frames=duration,after_frames=frame-previous-duration))
        fields(response,state='frozen',tapped=[key],press_frames=duration,after_frames=frame-previous-duration)
    elif label in ('render','origin'):"""),
    ])
    edit(post / "timeline.py", [
        ('"tap", "save_state", "step", "step"', '"tap", "save_state", "tap", "tap"'),
        ('"load_state", "observe", "step"', '"load_state", "observe", "tap"'),
        ('    count = frame-before', '''    if name in ("continuation", "continue1", "later"):
        key, start, press, after = ("right", 3004, 42, 78) if name=="later" else ("up", 2944, 30, 30)
        need(before==start and frame-before==press+after and row["method"]=="tap"
             and same(params,dict(buttons=[key],press_frames=press,after_frames=after))
             and same(reply,dict(tapped=[key],press_frames=press,after_frames=after,state="frozen")),
             "camera input acknowledgement")
        return dict(type="input",action="hold",buttons=[key],frames=press,afterFrames=after)
    count = frame-before''')
    ])
    edit(review / "pair_audit.py", [(old_guest, digest(guest))])
    for path in [review / "pair_audit.py", post / "bundle.py", post / "project.mjs", output / "kit.py"]:
        edit(path, [("a9a6bbca94694f171b8a1679a9218d5e7edd6e412cb06adf1d42c9be34f4966f", producer)])
    refresh(review / "review.sha256")
    refresh(output / "capture.sha256")
    for module in output.rglob("*.py"):
        compile(module.read_bytes(), str(module), "exec")
    subprocess.run([sys.executable, "-I", "-B", output / "kit.py", "verify"], check=True)
    print("producer", producer)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    prepare(options.archive, options.output)
