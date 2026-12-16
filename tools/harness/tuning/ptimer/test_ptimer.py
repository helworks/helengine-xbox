"""Compile the guest probe against synthetic MMIO with no emulator or hardware access."""
from pathlib import Path
import os
import subprocess
import unittest

from ptimer import compare, decode

SOURCE = r"""
#include <cstdio>
#include <cstdlib>
#include <stdint.h>
#define HELWORKS_PTIMER_TEST
enum { NV_PTIMER_NUMERATOR, NV_PTIMER_DENOMINATOR, NV_PTIMER_TIME_0, NV_PTIMER_TIME_1 };
unsigned mode, frame, reads, queries;
void Sleep(unsigned) { ++frame; queries = 0; }
uint64_t KeQueryPerformanceFrequency() { return 1000000; }
uint64_t KeQueryPerformanceCounter() { return 0xffff0000ull + frame * 20000 + queries++; }
uint32_t VIDEOREG(int reg) {
    uint64_t time = ((1ull << 56) - 1000000 + uint64_t(frame)*625000*mode) & ((1ull << 56)-1);
    switch (reg) {
        case NV_PTIMER_NUMERATOR: return mode ? 56968 : 0;
        case NV_PTIMER_DENOMINATOR: return 7629;
        case NV_PTIMER_TIME_0: return uint32_t(time << 5);
        default: return uint32_t(time >> 27) ^ (mode == 9 ? ++reads : (reads++ == 0));
    }
}
#include <probe.cpp>
#include <entry.cpp>
int main(int, char** argv) {
    mode = atoi(argv[1]);
    if (argv[2]) {
        measure_at(1);
        if (!mode) {
            mode = 1;
            measure_at(2);
        }
    } else for (frame=0; frame<20; ++frame) {
        queries = 0;
        sample_ptimer();
    }
    for (uint32_t value : xbox_ptimer_report) fwrite(&value,4,1,stdout);
}
"""


class Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lease = Path(os.environ['HELWORKS_SWEET_TEMP']).resolve(strict=True)
        if lease.parent != Path('/mnt/c/sweet-temp'):
            raise ValueError('expected a private Sweet Storage lease under WSL')
        cls.exe = lease/'ptimer-test'
        subprocess.run(['c++','-std=c++17','-Wall','-Werror','-O2','-I',Path(__file__).resolve().parent,
                        '-x','c++','-','-o',cls.exe],input=SOURCE.encode(),check=True,
                       env=dict(os.environ,TMPDIR=str(lease)))

    def capture(self, mode):
        return subprocess.check_output([self.exe, str(mode)])

    def test_retry_and_wrap(self):
        base = decode(self.capture(1))
        self.assertEqual(base['samples'][0]['attempt'], 2)
        self.assertAlmostEqual(base['timerHz'], 31250000, delta=500)
        for ratio in (8,80):
            measured = compare(base, decode(self.capture(ratio)), ratio*100)
            self.assertAlmostEqual(measured, ratio)
        with self.assertRaises(ValueError):
            compare(base, base, 800)

    def test_incoherent_and_invalid(self):
        for mode in (0,9):
            with self.assertRaises(ValueError):
                decode(self.capture(mode))

    def test_entry(self):
        def read(mode):
            return decode(subprocess.check_output([self.exe, str(mode), 'entry']), entry=True)

        base = read(1)
        self.assertEqual(base['stage'], 1)
        self.assertAlmostEqual(compare(base, read(80), 8000), 80)
        self.assertEqual(read(0)['stage'], 2)
        with self.assertRaises(ValueError):
            compare(read(0), read(8), 800)

    def test_modified(self):
        for index in (0, 8, 16, 28, 32, 36, 40, 48, 69):
            raw = bytearray(self.capture(1))
            raw[index] ^= 1
            with self.assertRaises(ValueError):
                decode(raw)


if __name__ == '__main__':
    unittest.main()
