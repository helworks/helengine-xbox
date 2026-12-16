"""Reproduce the r1 diagnostic only, on an isolated 0027 checkout."""
import hashlib
import sys
from pathlib import Path


def patch(src):
    if hashlib.sha256(src).hexdigest() != "509386b066b1f4d252ba88dd5c94e850f2794d5ddcbba6e2b7f3ac9df5c17a9c":
        raise ValueError("unexpected hw/pci/pci.c")
    code = src.decode()

    def before(anchor, addition):
        nonlocal code
        if code.count(anchor) != 1:
            raise ValueError(anchor)
        code = code.replace(anchor, addition + anchor)

    before("static const VMStateDescription vmstate_pcibus", r"""
static void xbox_trace_bus(PCIBus *bus, const char *phase)
{
    if (bus->nirq != 12) {
        return;
    }
    fprintf(stderr, "XBIRQ %s", phase);
    for (int i = 0; i < bus->nirq; i++) {
        fprintf(stderr, " %d", bus->irq_count[i]);
    }
    fprintf(stderr, "\n");
}

static int xbox_bus_save(void *opaque)
{
    xbox_trace_bus(opaque, "save");
    return 0;
}

static int xbox_bus_load(void *opaque, int version_id)
{
    xbox_trace_bus(opaque, "load");
    return 0;
}

""")
    before('    .name = "PCIBUS",', '    .pre_save = xbox_bus_save,\n    .post_load = xbox_bus_load,\n')
    before("        assert(bus->irq_count[i] == 0);", r"""        if (i == 0) {
            xbox_trace_bus(bus, "reset-end");
        }
""")
    before("    pci_device_deassert_intx(dev);", r"""    if (dev->irq_state) {
        fprintf(stderr, "XBIRQ reset %s pins=%x disabled=%d\n",
                object_get_typename(OBJECT(dev)), (unsigned)dev->irq_state, pci_irq_disabled(dev));
    }
""")
    before("        pci_set_irq_state(s, i, irq_state[i]);", r"""        if (irq_state[i] || pci_irq_state(s, i)) {
            fprintf(stderr, "XBIRQ load %s pin=%d from=%d to=%u disabled=%d\n",
                    object_get_typename(OBJECT(s)), i, pci_irq_state(s, i),
                    (unsigned)irq_state[i], pci_irq_disabled(s));
        }
""")
    before("        qemu_put_be32(f, pci_irq_state(s, i));", r"""        if (pci_irq_state(s, i)) {
            fprintf(stderr, "XBIRQ save %s pin=%d disabled=%d\n",
                    object_get_typename(OBJECT(s)), i, pci_irq_disabled(s));
        }
""")
    before("    bus->set_irq(bus->irq_opaque, irq_num, bus->irq_count[irq_num] != 0);", r"""    if (bus->nirq == 12 && (bus->irq_count[irq_num] < 0 ||
                           bus->irq_count[irq_num] > 1 || !runstate_is_running())) {
        fprintf(stderr, "XBIRQ delta line=%d change=%d count=%d\n",
                irq_num, change, bus->irq_count[irq_num]);
    }
""")
    return code.encode()


if __name__ == "__main__":
    target = Path(sys.argv[1]) / "hw/pci/pci.c"
    target.write_bytes(patch(target.read_bytes()))
