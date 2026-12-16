"""Apply the snapshot-only vblank fix to an isolated xemu 0027 checkout."""
import hashlib
from pathlib import Path
import sys


ORIGINAL = "f9ccf543f4d21c34cb36f929fe518c1aa81e88ef16b0b4b567ddb270bace6907"
BEFORE = b"""    NV2AState *s = NV2A_DEVICE(obj);
    nv2a_reset(s);
"""
AFTER = b"""    NV2AState *s = NV2A_DEVICE(obj);
    /*
     * A forward restore may advance the virtual clock past the old
     * vblank deadline before NV2A is decoded. Do not let the outgoing
     * timer assert INTx on top of the restored PCI bus IRQ count.
     * vmstate_nv2a_vblank owns the incoming deadline and phase.
     */
    if (type == RESET_TYPE_SNAPSHOT_LOAD) {
        timer_del(s->vblank_timer);
    }
    nv2a_reset(s);
"""


def patch(src):
    if hashlib.sha256(src).hexdigest() != ORIGINAL or src.count(BEFORE) != 1:
        raise ValueError("unexpected hw/xbox/nv2a/nv2a.c")
    return src.replace(BEFORE, AFTER)


if __name__ == "__main__":
    target = Path(sys.argv[1]) / "hw/xbox/nv2a/nv2a.c"
    target.write_bytes(patch(target.read_bytes()))
