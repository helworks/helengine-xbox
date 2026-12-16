#include "clocks.h"
#include <assert.h>
#include <limits.h>

HelworksClockProfile hwx_clock;

int main(int argc, char **argv)
{
    hwx_configure(argc > 1 ? atoi(argv[1]) : 0, argc > 2, argc > 3);
    if (hwx_clock.cpu) {
        hwx_executed(10000);
        assert(hwx_ticks(10000) == hwx_clock.gpu * 100ULL);
    }

    const int64_t deadlines[] = { 0, 1, 7, 999, 16666667, INT32_MAX };
    for (unsigned pct = 100; pct <= 8000; ++pct) {
        char text[8];
        snprintf(text, sizeof(text), "%u", pct);
        assert(hwx_percent(text) == pct);
        hwx_clock.cpu = pct;
        hwx_clock.gpu = pct;
        hwx_clock.reads = 4;
        assert(hwx_ticks(UINT64_C(100000000000000000)) ==
               UINT64_C(1000000000000000) * pct);
        assert(hwx_time(INT64_MAX) == INT64_MAX / pct * 100 +
               INT64_MAX % pct * 100 / pct);
        for (unsigned shift = 0; shift <= 3; ++shift) {
            for (size_t i = 0; i < sizeof(deadlines) / sizeof(*deadlines); ++i) {
                int64_t ns = deadlines[i];
                int64_t n = hwx_budget(ns, shift);
                assert(hwx_time(n << shift) >= ns);
                assert(!n || hwx_time((n - 1) << shift) < ns);
                if (pct == 100) {
                    assert(n == (ns + (1 << shift) - 1) >> shift);
                }
            }
        }
    }
    return 0;
}
