#ifndef HELWORKS_XBOX_CLOCKS_H
#define HELWORKS_XBOX_CLOCKS_H

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct HelworksClockProfile {
    unsigned cpu;
    unsigned gpu;
    unsigned shift;
    uint64_t updates;
    uint64_t reads;
} HelworksClockProfile;

extern HelworksClockProfile hwx_clock;

static inline void hwx_invalid(void)
{
    fputs("HELWORKS_XBOX_CLOCKS {\"phase\":\"invalid\"}\n", stderr);
    exit(EXIT_FAILURE);
}

static inline unsigned hwx_percent(const char *text)
{
    unsigned value = 0;
    if (!text) {
        return 100;
    }
    if (*text == '0') {
        hwx_invalid();
    }
    for (; *text; text++) {
        if (*text < '0' || *text > '9') {
            hwx_invalid();
        }
        value = value * 10 + (*text - '0');
        if (value > 8000) {
            hwx_invalid();
        }
    }
    if (value < 100) {
        hwx_invalid();
    }
    return value;
}

/* A single sample describes one domain. Its two inputs are absolute values. */
static inline void hwx_report(const char *phase, uint64_t samples,
                              uint64_t base, uint64_t adjusted)
{
    fprintf(stderr, "HELWORKS_XBOX_CLOCKS {\"phase\":\"%s\",\"cpu\":%u,"
            "\"gpu\":%u,\"shift\":%u,\"samples\":%llu,"
            "\"base\":%llu,\"adjusted\":%llu}\n",
            phase, hwx_clock.cpu, hwx_clock.gpu, hwx_clock.shift,
            (unsigned long long)samples, (unsigned long long)base,
            (unsigned long long)adjusted);
    fflush(stderr);
}

/* Called after the fixed icount settings are known, before CPUs start. */
static inline void hwx_configure(long shift, int sleep_on, int align_on)
{
    const char *cpu = getenv("HELWORKS_XBOX_CPU");
    const char *gpu = getenv("HELWORKS_XBOX_GPU");
    if (!cpu && !gpu) {
        return;
    }
    if (shift < 0 || shift > 3 || sleep_on || align_on) {
        hwx_invalid();
    }
    hwx_clock.cpu = hwx_percent(cpu);
    hwx_clock.gpu = hwx_percent(gpu);
    hwx_clock.shift = shift;
    hwx_report("config", 0, 0, 0);
}

/* Scale the full count so sub-nanosecond instructions retain their fraction. */
static inline int64_t hwx_time(int64_t base)
{
    return (int64_t)((__int128_t)base * 100 / hwx_clock.cpu);
}

/* icount_get_limit caps the input at INT32_MAX ns. */
static inline int64_t hwx_budget(int64_t ns, unsigned shift)
{
    int64_t divisor = 100LL << shift;
    return (ns * hwx_clock.cpu + divisor - 1) / divisor;
}

/* Called under the icount writer lock after positive execution. */
static inline void hwx_executed(uint64_t raw)
{
    uint64_t n = ++hwx_clock.updates;
    if (!(n & (n - 1))) {
        int64_t base = raw << hwx_clock.shift;
        hwx_report("cpu", n, base, hwx_time(base));
    }
}

/* Scale core ticks before PTIMER applies the guest-programmed divider. */
static inline uint64_t hwx_ticks(uint64_t base)
{
    uint64_t adjusted = (__uint128_t)base * hwx_clock.gpu / 100;
    uint64_t n = ++hwx_clock.reads;
    if (!(n & (n - 1))) {
        hwx_report("ptimer", n, base, adjusted);
    }
    return adjusted;
}

#endif
