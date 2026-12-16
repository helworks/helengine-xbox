"""Install the Linux xemu 0027 icount and PTIMER experiment."""

import argparse
from pathlib import Path


def edit(path, changes):
    """Require unique anchors and preserve the source line endings."""
    raw = path.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    source = raw.decode().replace("\r\n", "\n")
    for anchor, replacement in changes:
        if source.count(anchor) != 1:
            raise ValueError(f"{path}: expected a single {anchor!r}")
        source = source.replace(anchor, replacement)
    return source.replace("\n", newline).encode()


def apply(root):
    """Validate all hooks before modifying the disposable source tree."""
    header = root / "include/helworks-xbox-clocks.h"
    if header.exists():
        raise FileExistsError(header)
    include = '#include "helworks-xbox-clocks.h"'
    core = root / "accel/tcg/icount-common.c"
    nv2a = root / "hw/xbox/nv2a"
    reset = nv2a / "nv2a.c"
    timer = nv2a / "ptimer.c"
    cpu = edit(core, [
        ('#include "system/cpu-timers-internal.h"',
         '#include "system/cpu-timers-internal.h"\n' + include +
         '\n\nHelworksClockProfile hwx_clock;'),
        ("    icount_sleep = sleep;",
         "    hwx_configure(time_shift, sleep, align);\n    icount_sleep = sleep;"),
        ("                    timers_state.qemu_icount + executed);",
         """                    timers_state.qemu_icount + executed);
    if (hwx_clock.cpu && executed > 0) {
        hwx_executed(timers_state.qemu_icount);
    }"""),
        ("        icount_to_ns(icount);",
         "        (hwx_clock.cpu ? hwx_time(icount_to_ns(icount)) : icount_to_ns(icount));"),
        ("    return (count + (1 << shift) - 1) >> shift;",
         """    if (hwx_clock.cpu) {
        return hwx_budget(count, shift);
    }
    return (count + (1 << shift) - 1) >> shift;"""),
    ])
    device = edit(reset, [
        ('#include "ui/xemu-emucap.h"', '#include "ui/xemu-emucap.h"\n' + include),
        ("static void nv2a_reset(NV2AState *d)\n{",
         """static void nv2a_reset(NV2AState *d)
{
    if (!hwx_clock.cpu && (getenv("HELWORKS_XBOX_CPU") ||
                           getenv("HELWORKS_XBOX_GPU"))) {
        hwx_invalid();
    }"""),
    ])
    gpu = edit(timer, [
        ('#include "nv2a_int.h"', '#include "nv2a_int.h"\n' + include),
        ("""    return muldiv64(muldiv64(qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),
                             d->pramdac.core_clock_freq,
                             NANOSECONDS_PER_SECOND),
                    d->ptimer.denominator,
                    d->ptimer.numerator);""",
         """    uint64_t ticks = muldiv64(qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),
                              d->pramdac.core_clock_freq,
                              NANOSECONDS_PER_SECOND);
    if (hwx_clock.gpu) {
        ticks = hwx_ticks(ticks);
    }
    return muldiv64(ticks, d->ptimer.denominator, d->ptimer.numerator);"""),
    ])
    header.write_bytes(Path(__file__).with_name("clocks.h").read_bytes())
    for path, data in ((core, cpu), (reset, device), (timer, gpu)):
        path.write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    apply(parser.parse_args().root)
