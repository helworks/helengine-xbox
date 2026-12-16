"""Instrument a disposable Linux xemu 0027 checkout for per-VBlank NV2A summaries."""
import argparse
from pathlib import Path


def before(source: str, anchor: str, hook: str) -> str:
    """Require an unambiguous site for each hook."""
    if source.count(anchor) != 1:
        raise ValueError(f"expected one xemu anchor {anchor!r}")
    return source.replace(anchor, hook + anchor)


def apply(root: Path) -> None:
    """Verify both source files before installing any instrumentation."""
    core = root.resolve(strict=True) / "hw/xbox/nv2a"
    device = core / "nv2a.c"
    graph = core / "pgraph/pgraph.c"
    header = core / "helworks-nv2a.h"
    for path in [device, graph, header]:
        if path.resolve() != path:
            raise ValueError(f"redirected source {path}")
    nv = device.read_text(encoding="utf-8")
    pg = graph.read_text(encoding="utf-8")
    if header.exists() or "hw_nv_" in nv or "hw_nv_" in pg:
        raise ValueError("already instrumented")
    include = '#include "hw/xbox/nv2a/helworks-nv2a.h"\n'
    nv = before(nv, "#define NV2A_VBLANK_HZ 60",
                "#define HELWORKS_NV2A_WRITER\n" + include + "\n")
    nv = before(nv, "    pgraph_init(d);", "    hw_nv_init();\n")
    nv = before(nv, "    xemu_emucap_frame_boundary();",
                "    if (unlikely(hw_nv_enabled)) {\n"
                "        hw_nv_frame(qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));\n"
                "    }\n")
    pg = before(pg, "#define PG_GET_MASK(reg, mask)", include + "\n")
    pg = before(pg, "    return num_processed;\n\nunhandled:",
                "    if (unlikely(hw_nv_enabled)) {\n"
                "        hw_nv_dispatch(graphics_class, method, parameter, num_processed, true);\n"
                "    }\n")
    pg = before(pg, "    trace_nv2a_pgraph_method_unhandled(",
                "    if (unlikely(hw_nv_enabled)) {\n"
                "        hw_nv_dispatch(graphics_class, method, parameter, num_processed, false);\n"
                "    }\n")
    pg = before(pg, "        pgraph_reset_inline_buffers(pg);\n        pg->primitive_mode = PRIM_TYPE_INVALID;",
                "        if (unlikely(hw_nv_enabled)) {\n"
                "            hw_nv_draw();\n"
                "        }\n")
    with header.open("xb") as writer:
        writer.write(Path(__file__).with_name(header.name).read_bytes())
    device.write_bytes(nv.encode())
    graph.write_bytes(pg.encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xemu", type=Path)
    apply(parser.parse_args().xemu)
