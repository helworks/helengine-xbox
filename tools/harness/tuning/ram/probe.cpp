// NXDK entry point, linked only into the private memory test image.
#include <stdint.h>
#ifndef HELWORKS_XBOX_RAM_TEST
#include <xboxkrnl/xboxkrnl.h>
#endif

extern "C" {
alignas(64) volatile uint32_t xbox_ram_report[16] = {0x31524258u, 0x214d3832u};
}

namespace {
constexpr uint32_t page = 4096;
constexpr uint32_t length = 16 * page;
constexpr uint32_t split = 64u << 20;
enum Field {
    Status = 2, Pages, Capacity, Low, High, Blocks, Words, Digest,
    Errors, Index, Expected, Actual, Query, Stage
};

bool allocation(void* ptr, uint32_t min, uint32_t max, Field field) {
    if (!ptr)
        return false;
    auto* bytes = static_cast<uint8_t*>(ptr);
    const auto start = MmGetPhysicalAddress(ptr);
    xbox_ram_report[field] = start;
    if (start < min || start > max - length || start % page != 0)
        return false;
    for (uint32_t i = page; i < length; i += page)
        if (MmGetPhysicalAddress(bytes + i) != start + i)
            return false;
    return true;
}

uint32_t pattern(uint32_t i) {
    return ((i + 1) * 0x9e3779b1u) ^ 0x613cfd17u;
}

void probe() {
    auto* out = xbox_ram_report;
    out[Status] = 1;
    out[Stage] = 1;
    MM_STATISTICS s = {};
    s.Length = sizeof(s);
    out[Query] = MmQueryStatistics(&s);
    out[Pages] = s.TotalPhysicalPages;
    out[Capacity] = s.TotalPhysicalPages / 256;
    if (out[Query] || (s.TotalPhysicalPages != split / page &&
                       s.TotalPhysicalPages != 2 * split / page)) {
        out[Status] = 4;
        return;
    }
    const bool expanded = s.TotalPhysicalPages == 2 * split / page;
    out[Stage] = 2;
    void* lo = MmAllocateContiguousMemoryEx(length, 1u << 20, split - 1, page, PAGE_READWRITE);
    void* hi = nullptr;
    bool ok = allocation(lo, 1u << 20, split, Low);
    if (ok && expanded) {
        out[Stage] = 3;
        hi = MmAllocateContiguousMemoryEx(length, split, 2 * split - 1, page, PAGE_READWRITE);
        ok = allocation(hi, split, 2 * split, High);
    }
    if (ok) {
        out[Stage] = 4;
        out[Blocks] = expanded ? 2 : 1;
        volatile uint32_t* blocks[] = {static_cast<uint32_t*>(lo), static_cast<uint32_t*>(hi)};
        constexpr uint32_t width = length / 4;
        const uint32_t count = width * out[Blocks];
        for (uint32_t i = 0; i < count; ++i)
            blocks[i / width][i % width] = pattern(i);
        uint32_t digest = 2166136261u;
        uint32_t errors = 0;
        for (uint32_t i = count; i-- > 0;) {
            const uint32_t value = blocks[i / width][i % width];
            if (value != pattern(i) && errors++ == 0) {
                out[Index] = i;
                out[Expected] = pattern(i);
                out[Actual] = value;
            }
            digest = (digest ^ value) * 16777619u;
        }
        out[Words] = count;
        out[Digest] = digest;
        out[Errors] = errors;
        ok = !errors;
    }
    if (hi)
        MmFreeContiguousMemory(hi);
    if (lo)
        MmFreeContiguousMemory(lo);
    out[Status] = ok ? (expanded ? 2 : 3) : 4;
}
}

#ifndef HELWORKS_XBOX_RAM_TEST
#define main xbox_game_main
#include "src/main.cpp"
#undef main
int main() {
    probe();
    return xbox_game_main();
}
#endif
