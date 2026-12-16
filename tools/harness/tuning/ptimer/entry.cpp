// Extra entry points for the diagnostic variant built by build.py --entry.
#ifndef HELWORKS_PTIMER_TEST
#include <windows.h>
#endif

namespace {
void measure_at(uint32_t stage) {
    auto* out = xbox_ptimer_report;
    if (out[2] >= 2)
        return;
    out[7] = stage;
    if (stage == 1 && (!VIDEOREG(NV_PTIMER_NUMERATOR) || !VIDEOREG(NV_PTIMER_DENOMINATOR)))
        return;
    for (unsigned i = 0; i < 13; ++i) {
        if (i)
            Sleep(16);
        sample_ptimer();
        if (out[2] >= 2)
            return;
    }
}

#ifndef HELWORKS_PTIMER_TEST
int initialize_video() {
    auto* out = xbox_ptimer_report;
    if (out[2] == 0)
        out[7] = 3;
    const int status = pb_init();
    if (status == 0)
        measure_at(2);
    else if (out[2] == 0)
        out[2] = 6;
    return status;
}
#endif
}

#ifndef HELWORKS_PTIMER_TEST
#define pb_init() initialize_video()
#include "src/platform/xbox/XboxVideo.cpp"
#undef pb_init

int xbox_game_main();
int main() {
    measure_at(1);
    return xbox_game_main();
}
#endif
