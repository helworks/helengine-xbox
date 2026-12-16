"""Compile and exercise the xemu trace sites in two minimal Linux C translation units."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from apply import apply
from validate import validate


class TraceTests(unittest.TestCase):
    """Keep all synthetic inputs and compilation outputs in the supplied private lease."""

    def setUp(self):
        """Model the vCPU boundary and the PGRAPH return paths."""
        folder = tempfile.TemporaryDirectory(dir=os.environ["HELWORKS_SWEET_TEMP"])
        self.addCleanup(folder.cleanup)
        self.Root = Path(folder.name)
        self.Core = self.Root / "hw/xbox/nv2a"
        self.Device = self.Core / "nv2a.c"
        self.Graph = self.Core / "pgraph/pgraph.c"
        self.Graph.parent.mkdir(parents=True)
        self.Log = self.Root / "nv2a.jsonl"
        common = """
#include <stdio.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define unlikely(x) (x)
void submit(void);
"""
        self.Device.write_text(common + """
#define NV2A_VBLANK_HZ 60
#define QEMU_CLOCK_VIRTUAL 1
#define qemu_clock_get_ns(c) (now)
#define xemu_emucap_frame_boundary() ((void)0)
#define pgraph_init(d) ((void)0)
int main(void)
{
    pgraph_init(d);
    for (int now = 1; now <= 3; now++) {
        if (now == 2) {
            submit();
        }
    xemu_emucap_frame_boundary();
    }
}
""")
        self.Graph.write_text(common + """
enum { NV_KELVIN_PRIMITIVE, NV_IMAGE_BLIT, NV097_DRAW_ARRAYS, NV097_ARRAY_ELEMENT16,
       NV097_ARRAY_ELEMENT32, NV097_INLINE_ARRAY, NV097_CLEAR_SURFACE,
       NV097_FLIP_INCREMENT_WRITE, NV09F_SIZE };
#define GET_MASK(v,m) ((v) >> 24)
#define PG_GET_MASK(reg, mask) 0
#define trace_nv2a_pgraph_method_unhandled() ((void)0)
#define pgraph_reset_inline_buffers(pg) ((void)(pg))
#define PRIM_TYPE_INVALID 0
static int dispatch(unsigned graphics_class, unsigned method, uint32_t parameter, int num_processed)
{
    if (method == 99) {
        goto unhandled;
    }
    return num_processed;

unhandled:
    trace_nv2a_pgraph_method_unhandled();
    return num_processed;
}
void submit(void)
{
    struct { int primitive_mode; } graph = {1}, *pg = &graph;
    dispatch(NV_KELVIN_PRIMITIVE, NV097_DRAW_ARRAYS, 0xff000000, 5);
    dispatch(NV_KELVIN_PRIMITIVE, NV097_ARRAY_ELEMENT16, 0, 3);
    dispatch(NV_KELVIN_PRIMITIVE, NV097_ARRAY_ELEMENT32, 0, 1);
    dispatch(NV_KELVIN_PRIMITIVE, NV097_INLINE_ARRAY, 0, 4);
    dispatch(NV_KELVIN_PRIMITIVE, NV097_CLEAR_SURFACE, 0, 1);
    dispatch(NV_KELVIN_PRIMITIVE, NV097_FLIP_INCREMENT_WRITE, 0, 1);
    dispatch(NV_IMAGE_BLIT, NV09F_SIZE, 0x10001, 1);
    dispatch(NV_IMAGE_BLIT, 99, 0, 1);
    if (pg->primitive_mode) {
        pgraph_reset_inline_buffers(pg);
        pg->primitive_mode = PRIM_TYPE_INVALID;
    }
}
""")

    def test_preflight(self):
        """Refuse a mismatched source before touching the rest of the tree."""
        original = self.Device.read_bytes()
        self.Graph.write_text("")
        with self.assertRaises(ValueError):
            apply(self.Root)
        self.assertEqual(original, self.Device.read_bytes())
        self.assertFalse((self.Core / "helworks-nv2a.h").exists())

    def test_capture(self):
        """Verify exclusive creation, the off path, per-frame resets and strict validation."""
        apply(self.Root)
        with self.assertRaises(ValueError):
            apply(self.Root)
        probe = self.Root / "probe"
        subprocess.run(["gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-Wmissing-prototypes", "-pthread", "-I", self.Root,
                        self.Device, self.Graph, "-o", probe], check=True)
        for path in ["", "nv2a.jsonl", str(self.Log), str(self.Log)]:
            result = subprocess.run([probe], cwd=self.Root, check=True, capture_output=True,
                                    env=dict(os.environ, HELWORKS_XBOX_TRACE=path))
            self.assertEqual(self.Log.exists(), path == str(self.Log))
        self.assertIn(b"new absolute", result.stderr)
        stats = validate(self.Log)
        self.assertTrue(stats["complete"])
        expected = dict(frames=3, activeFrames=1, drawFrames=1, draws=1, dispatches=8,
                        words=17, arrays=1, indices=7, vertices=256, merged=1, blits=1,
                        kelvin=6, flips=1, clears=1, unhandled=1, inlineWords=4, lastVirtualNs=3)
        self.assertEqual(stats, dict(expected, complete=True))
        rows = self.Log.read_bytes().splitlines(keepends=True)
        prefix = b"".join(rows[:-1])
        self.Log.write_bytes(prefix)
        with self.assertRaises(ValueError):
            validate(self.Log)
        self.assertFalse(validate(self.Log, partial=True)["complete"])
        for bad in [prefix[:-1], prefix + rows[-2], prefix + b'{"event":"limit"}\n',
                    prefix.replace(b'"virtualNs":3', b'"virtualNs":1'),
                    prefix.replace(b'"vertices":256', b'"vertices":257'),
                    prefix.replace(b'"words":17', b'"words":false'),
                    prefix.replace(b'"totalDraws":1', b'"totalDraws":0'),
                    prefix + rows[-1] * 2]:
            self.Log.write_bytes(bad)
            with self.assertRaises(ValueError):
                validate(self.Log, partial=True)


if __name__ == "__main__":
    unittest.main()
