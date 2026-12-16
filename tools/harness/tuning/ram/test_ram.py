"""Offline checks with native C selection and a synthetic Xbox kernel allocator."""
from pathlib import Path
import os
import subprocess
import unittest

import apply
from verify import verify

HERE = Path(__file__).resolve().parent

HOST = r"""
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define g_getenv getenv
#define g_printerr(...) fprintf(stderr, __VA_ARGS__)
#define memory_region_size(arg) (arg)
static int select_ram(void) {
    int mem = 128;
""" + apply.SELECT + r"""
    return mem;
}
int main(int argc, char **argv) {
    struct { uint64_t ram_size; } instance = { (uint64_t)select_ram() << 20 }, *machine = &instance;
    uint64_t ram = argc > 1 ? strtoull(argv[1], NULL, 10) : machine->ram_size;
""" + apply.REPORT + r"""
    printf("%" PRIu64, machine->ram_size);
}
"""

GUEST = r"""
#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <cassert>
#define PAGE_READWRITE 4
#define HELWORKS_XBOX_RAM_TEST
struct MM_STATISTICS { uint32_t Length, TotalPhysicalPages; };
unsigned mode, freed;
alignas(4096) uint32_t memory[2][16384];
int MmQueryStatistics(MM_STATISTICS* s) {
    assert(s->Length == sizeof(*s));
    s->TotalPhysicalPages = mode == 64 ? 16384 : 32768;
    return mode == 1 ? -1 : 0;
}
void* MmAllocateContiguousMemoryEx(unsigned n, unsigned start, unsigned end, unsigned a, unsigned p) {
    assert(n == 65536 && a == 4096 && p == PAGE_READWRITE);
    if (start == (1u << 20)) {
        assert(end + 1 == 64u << 20);
        return memory[0];
    }
    assert(start == (64u << 20) && end + 1 == (128u << 20));
    return mode == 2 ? nullptr : memory[1];
}
uintptr_t MmGetPhysicalAddress(void* ptr) {
    auto diff = uintptr_t(ptr) - uintptr_t(memory);
    if (diff < 65536) return (1u << 20) + diff;
    if (mode == 3 && diff == 65536 + 4096) return 0;
    if (mode == 4) return 128u << 20;
    return (64u << 20) + diff - 65536;
}
void MmFreeContiguousMemory(void* p) {
    assert(p == memory[0] || p == memory[1]);
    unsigned bit = p == memory[0] ? 1 : 2;
    assert(!(freed & bit));
    freed |= bit;
}
#include "probe.cpp"
int main(int, char** argv) {
    mode = atoi(argv[1]);
    probe();
    assert(freed == (mode == 1 ? 0u : mode == 2 || mode == 64 ? 1u : 3u));
    if (mode < 64) {
        assert(xbox_ram_report[Status] == 4);
        for (auto& block : memory)
            for (auto word : block) assert(word == 0);
    }
    for (uint32_t value : xbox_ram_report) fwrite(&value, 4, 1, stdout);
}
"""


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(os.environ['HELWORKS_SWEET_TEMP']).resolve(strict=True)
        if folder.parent != Path('/mnt/c/sweet-temp'):
            raise ValueError('run in WSL with a Sweet Storage reservation')
        os.environ['TMPDIR'] = str(folder)
        cls.host, cls.guest = folder/'xbox_host', folder/'xbox_probe'
        for compiler, mode, code, target in [('cc', 'c', HOST, cls.host), ('c++', 'c++', GUEST, cls.guest)]:
            subprocess.run([compiler, '-Wall', '-Werror', '-O2', '-I', HERE, '-x', mode, '-', '-o', target],
                           input=code.encode(), check=True)

    def test_select_and_readback(self):
        for value in (None, '64', '128', '', '064', '256', '128 ', '64M'):
            env = os.environ.copy()
            env.pop('HELWORKS_XBOX_RAM', None)
            if value is not None:
                env['HELWORKS_XBOX_RAM'] = value
            result = subprocess.run([self.host], env=env, capture_output=True)
            if value not in (None, '64', '128'):
                self.assertNotEqual(result.returncode, 0)
                continue
            result.check_returncode()
            self.assertEqual(int(result.stdout), int(value or '128') << 20)
            if value:
                self.assertIn(b'"bytes":' + result.stdout, result.stderr)
                self.assertNotEqual(subprocess.run([self.host, '100'], env=env, capture_output=True).returncode, 0)
            else:
                self.assertFalse(result.stderr)

    def test_probe(self):
        for mib in (64, 128):
            raw = subprocess.check_output([self.guest, str(mib)])
            verify(raw, mib)
            with self.assertRaises(ValueError):
                verify(raw, 192-mib)
            for offset in (0, 8, 12, 20, 24, 36, 40, 60):
                changed = bytearray(raw)
                changed[offset] ^= 1
                with self.assertRaises(ValueError):
                    verify(changed, mib)

    def test_bad_statistics_allocation_mapping_or_limit(self):
        for mode in range(1, 5):
            raw = subprocess.check_output([self.guest, str(mode)])
            with self.assertRaises(ValueError):
                verify(raw, 128)


if __name__ == '__main__':
    unittest.main()
