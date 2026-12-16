"""Check the clock helpers in independent host processes without starting xemu."""

import argparse
import json
import os
from pathlib import Path
import subprocess


def check(binary, cpu=None, gpu=None, args=(), invalid=False):
    """Validate the runtime receipt and the process exit status."""
    env = os.environ.copy()
    for name, value in (("HELWORKS_XBOX_CPU", cpu), ("HELWORKS_XBOX_GPU", gpu)):
        env.pop(name, None)
        if value is not None:
            env[name] = value
    result = subprocess.run([binary, *args], capture_output=True, env=env, text=True)
    records = []
    for line in result.stderr.splitlines():
        assert line.startswith("HELWORKS_XBOX_CLOCKS "), line
        records.append(json.loads(line.split(" ", 1)[1]))
    if invalid:
        assert result.returncode and records == [{"phase": "invalid"}]
        return
    assert result.returncode == 0
    if cpu is None and gpu is None:
        assert not records
        return
    assert [r["phase"] for r in records] == ["config", "cpu", "ptimer"]
    cpu, gpu = int(cpu or 100), int(gpu or 100)
    for r in records:
        assert r["cpu"] == cpu and r["gpu"] == gpu
    _, execution, timer = records
    assert execution["base"] == 10000 << int(args[0] if args else 0)
    assert execution["adjusted"] == execution["base"] * 100 // cpu
    assert timer["base"] == 10000 and timer["adjusted"] == 100 * gpu


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    path = parser.parse_args().binary.resolve()
    check(path)
    check(path, "100", "100")
    check(path, "101")
    check(path, gpu="8000")
    for shift in range(4):
        check(path, "8000", "7999", [str(shift)])
    for bad in ("", "0", "99", "8001", "0100", "+101", "100 ", "1" * 60):
        check(path, bad, invalid=True)
        check(path, gpu=bad, invalid=True)
    for bad in (["-1"], ["4"], ["1", "sleep"]):
        check(path, "100", args=bad, invalid=True)
