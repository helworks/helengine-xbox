"""Offline tests. Pass an unmodified xemu 0027 source tree and a Sweet Storage folder."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runpy import run_path

patch = run_path(str(Path(__file__).with_name("apply.py")))["patch"]
trace = run_path(str(Path(__file__).with_name("diagnostic.py")))["patch"]


MODEL = r"""
#include <assert.h>
#include <stdbool.h>
typedef struct { bool armed; unsigned deadline; } Timer;
typedef struct { Timer *vblank_timer; } NV2AState;
typedef NV2AState Object;
typedef enum { RESET_TYPE_COLD, RESET_TYPE_SNAPSHOT_LOAD } ResetType;
#define NV2A_DEVICE(x) (x)
static int resets;
static void timer_del(Timer *timer) { timer->armed = false; }
static void nv2a_reset(NV2AState *d) { (void)d; ++resets; }
@HANDLER@
int main(void) {
    Timer outgoing = {true, 101};
    NV2AState gpu = {&outgoing};
    nv2a_reset_hold(&gpu, RESET_TYPE_COLD);
    assert(outgoing.armed && outgoing.deadline == 101 && resets == 1);
    for (int i = 0; i < 4; i++) {
        nv2a_reset_hold(&gpu, RESET_TYPE_SNAPSHOT_LOAD);
        assert(resets == 2 + i);
        /* PCIBUS is decoded first. The old timer must never contribute
           while the restored virtual clock is ahead of the old deadline. */
        int irq_count = 1;
        if (outgoing.armed && outgoing.deadline <= 200) {
            ++irq_count;
        }
        *gpu.vblank_timer = (Timer){true, 201};
        --irq_count; /* Guest masks the GPU interrupt. */
        if (irq_count != 0) return 42;
        outgoing.deadline = 101;
    }
    return 0;
}
"""


@unittest.skipUnless(__name__ == "__main__", "needs an offline 0027 checkout and WSL lease")
class Tests(unittest.TestCase):
    def test_pins(self):
        for func, name in [(trace, "hw/pci/pci.c"),
                           (patch, "hw/xbox/nv2a/nv2a.c")]:
            src = (tree / name).read_bytes()
            with self.assertRaises(ValueError):
                func(src + b" ")
            with self.assertRaises(ValueError):
                func(func(src))

    def test_reset(self):
        src = (tree / "hw/xbox/nv2a/nv2a.c").read_bytes()
        for code, expected in [(src, 42), (patch(src), 0)]:
            begin = code.index(b"static void nv2a_reset_hold(")
            body = code[begin:code.index(b"\n}", begin) + 2].decode()
            with tempfile.TemporaryDirectory(dir=lease) as folder:
                exe = Path(folder) / "irq"
                subprocess.run(["cc", "-std=c11", "-Wall", "-Wno-unused-function",
                                "-Werror", "-x", "c", "-", "-o", exe],
                               check=True, text=True, input=MODEL.replace("@HANDLER@", body))
                self.assertEqual(subprocess.run([exe]).returncode, expected)


if __name__ == "__main__":
    tree = Path(sys.argv.pop(1))
    lease = Path(os.environ["HELWORKS_SWEET_TEMP"]).resolve(strict=True)
    if lease.parent != Path("/mnt/c/sweet-temp") or not lease.is_dir():
        raise SystemExit("WSL Sweet Storage folder required")
    os.environ["TMPDIR"] = str(lease)
    unittest.main()
