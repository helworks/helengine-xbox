"""Apply the optional memory selector to an isolated xemu 0027 source tree."""
import argparse
from pathlib import Path

SELECT = r'''
    const char *hw_ram = g_getenv("HELWORKS_XBOX_RAM");
    if (hw_ram) {
        if (!strcmp(hw_ram, "64")) {
            mem = 64;
        } else if (!strcmp(hw_ram, "128")) {
            mem = 128;
        } else {
            g_printerr("HELWORKS_XBOX_RAM requires 64 or 128\n");
            exit(EXIT_FAILURE);
        }
    }
'''

REPORT = r'''
    const char *hw_ram = g_getenv("HELWORKS_XBOX_RAM");
    if (hw_ram) {
        unsigned int requested = !strcmp(hw_ram, "128") ? 128u : 64u;
        uint64_t actual = memory_region_size(ram);
        if ((strcmp(hw_ram, "64") && strcmp(hw_ram, "128")) ||
            actual != machine->ram_size || actual != ((uint64_t)requested << 20)) {
            g_printerr("HELWORKS_XBOX_RAM unexpected machine size\n");
            exit(EXIT_FAILURE);
        }
        g_printerr("HELWORKS_XBOX_RAM {\"event\":\"active\",\"mib\":%u,"
                   "\"bytes\":%" PRIu64 "}\n", requested, actual);
    }
'''


def insert(path, anchor, extra):
    """Insert only at the verified native memory setup site, without rewriting other options."""
    if path.resolve(strict=True) != path:
        raise ValueError(f'linked xemu source: {path}')
    data = path.read_text(encoding='utf8')
    if data.count(anchor) != 1 or 'HELWORKS_XBOX_RAM' in data:
        raise ValueError(f'unexpected xemu source or already patched: {path}')
    return data.replace(anchor, anchor + extra)


def apply(root):
    """Preserve native TOML selection by default and validate the effective RAM region on opt-in."""
    root = Path(root).resolve(strict=True)
    spec = (root/'config_spec.yml').read_text(encoding='utf8')
    if "  mem_limit:\n    type: enum\n    values: ['64', '128']" not in spec:
        raise ValueError('unexpected native xemu memory settings')
    vl = root/'system/vl.c'
    xbox = root/'hw/xbox/xbox.c'
    launch = insert(vl, '    int mem = ((int)g_config.sys.mem_limit + 1) * 64;\n', SELECT)
    mapped = insert(xbox, '    memory_region_add_subregion(system_memory, 0, ram);\n', REPORT)
    vl.write_bytes(launch.encode())
    xbox.write_bytes(mapped.encode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('xemu', type=Path)
    apply(parser.parse_args().xemu)
