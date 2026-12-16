// Compile in a private SDK slot as the replacement XboxVideo translation unit.
#include <stdint.h>
#ifndef HELWORKS_PTIMER_TEST
#include <hal/video.h>
#include <pbkit/pbkit.h>
#include <pbkit/outer.h>
#include <xboxkrnl/xboxkrnl.h>
#endif

extern "C" {
alignas(64) volatile uint32_t xbox_ptimer_report[48] = {0x54504258u, 0x21524d49u};
}

namespace {
void sample_ptimer() {
    auto* report = xbox_ptimer_report;
    if (report[2] >= 2)
        return;
    const uint32_t frame = report[3] + 1;
    report[3] = frame;
    if ((frame - 1) % 4)
        return;
    const uint32_t index = report[4];
    if (index >= 4)
        return;
    report[2] = 1;
    const uint64_t hz = KeQueryPerformanceFrequency();
    const uint32_t num = VIDEOREG(NV_PTIMER_NUMERATOR);
    const uint32_t den = VIDEOREG(NV_PTIMER_DENOMINATOR);
    if (!hz || !num || !den) {
        report[2] = 3;
        return;
    }
    if (index == 0) {
        report[5] = hz;
        report[6] = hz >> 32;
    }
    if (hz != (uint64_t(report[6]) << 32 | report[5])) {
        report[2] = 4;
        return;
    }
    for (uint32_t attempt = 1; attempt <= 8; ++attempt) {
        const uint64_t before = KeQueryPerformanceCounter();
        const uint32_t high = VIDEOREG(NV_PTIMER_TIME_1);
        const uint32_t low = VIDEOREG(NV_PTIMER_TIME_0);
        const uint32_t check = VIDEOREG(NV_PTIMER_TIME_1);
        const uint64_t after = KeQueryPerformanceCounter();
        if (high != check)
            continue;
        auto* dst = report + 8 + index * 10;
        dst[0] = frame;
        dst[1] = num;
        dst[2] = den;
        dst[3] = high;
        dst[4] = low;
        dst[5] = before;
        dst[6] = before >> 32;
        dst[7] = after;
        dst[8] = after >> 32;
        dst[9] = attempt;
        report[4] = index + 1;
        if (index == 3)
            report[2] = 2;
        return;
    }
    report[2] = 5;
}
}

#ifndef HELWORKS_PTIMER_TEST
#define pb_wait_for_vbl() do { pb_wait_for_vbl(); sample_ptimer(); } while (false)
#include "src/platform/xbox/XboxVideo.cpp"
#undef pb_wait_for_vbl
#endif
