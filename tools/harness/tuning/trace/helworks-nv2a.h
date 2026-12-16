#ifndef HELWORKS_NV2A_H
#define HELWORKS_NV2A_H

/* Linux xemu, after nv2a_int.h. The enabled flag is fixed before PFIFO starts. */
#include <pthread.h>

typedef struct HwNvCounts {
    unsigned long long dispatches, words, kelvin, arrays, vertices, indices;
    unsigned long long inline_words, merged, draws, clears, flips, blits, unhandled;
} HwNvCounts;

extern bool hw_nv_enabled;
extern pthread_mutex_t hw_nv_mutex;
extern HwNvCounts hw_nv_pending;

#ifndef HELWORKS_NV2A_WRITER
/* Count once per pgraph_method return, including batched handlers. */
static inline void hw_nv_dispatch(uint32_t cls, unsigned method, uint32_t parameter,
                                  unsigned words, bool handled)
{
    HwNvCounts *c = &hw_nv_pending;
    pthread_mutex_lock(&hw_nv_mutex);
    c->dispatches++;
    c->words += words;
    if (!handled) {
        c->unhandled++;
    } else if (cls == NV_KELVIN_PRIMITIVE) {
        c->kelvin++;
        switch (method) {
        case NV097_DRAW_ARRAYS:
            c->arrays++;
            c->vertices += GET_MASK(parameter, NV097_DRAW_ARRAYS_COUNT) + 1;
            c->merged += words == 5;
            break;
        case NV097_ARRAY_ELEMENT16:
            c->indices += 2ULL * words;
            break;
        case NV097_ARRAY_ELEMENT32:
            c->indices += words;
            break;
        case NV097_INLINE_ARRAY:
            c->inline_words += words;
            break;
        case NV097_CLEAR_SURFACE:
            c->clears++;
            break;
        case NV097_FLIP_INCREMENT_WRITE:
            c->flips++;
            break;
        }
    } else if (cls == NV_IMAGE_BLIT && method == NV09F_SIZE &&
               (parameter & 0xffff) && (parameter >> 16)) {
        c->blits++;
    }
    pthread_mutex_unlock(&hw_nv_mutex);
}

/* Observe only valid END calls after the renderer returns. */
static inline void hw_nv_draw(void)
{
    pthread_mutex_lock(&hw_nv_mutex);
    hw_nv_pending.draws++;
    pthread_mutex_unlock(&hw_nv_mutex);
}

#else
bool hw_nv_enabled;
pthread_mutex_t hw_nv_mutex = PTHREAD_MUTEX_INITIALIZER;
HwNvCounts hw_nv_pending;

static FILE *hw_nv_file;
static unsigned long long hw_nv_frames;
static HwNvCounts hw_nv_totals;

/* The exit seal covers completed frame records only. */
static void hw_nv_finish(void)
{
    if (hw_nv_file) {
        fprintf(hw_nv_file, "{\"event\":\"end\",\"frames\":%llu,"
                "\"dispatches\":%llu,\"words\":%llu,\"draws\":%llu}\n",
                hw_nv_frames, hw_nv_totals.dispatches, hw_nv_totals.words,
                hw_nv_totals.draws);
        if (fclose(hw_nv_file)) {
            fprintf(stderr, "HELWORKS_XBOX_TRACE close error\n");
        }
        hw_nv_file = NULL;
    }
}

/* One process per run. Never replace an existing trace. */
static void hw_nv_init(void)
{
    const char *path = getenv("HELWORKS_XBOX_TRACE");
    if (!path || !*path || hw_nv_enabled) {
        return;
    }
    if (*path != '/' || !(hw_nv_file = fopen(path, "wxe"))) {
        fprintf(stderr, "HELWORKS_XBOX_TRACE requires a new absolute file\n");
        return;
    }
    fputs("{\"event\":\"start\",\"schema\":\"helworks.xbox.nv2a.v1\"}\n", hw_nv_file);
    if (atexit(hw_nv_finish)) {
        fprintf(stderr, "HELWORKS_XBOX_TRACE cannot register exit handler\n");
        fclose(hw_nv_file);
        hw_nv_file = NULL;
        return;
    }
    hw_nv_enabled = true;
}

/* The lock covers only the snapshot. No GPU lock is taken on the vCPU. */
static void hw_nv_frame(long long ns)
{
    HwNvCounts c;
    if (!hw_nv_file) {
        return;
    }
    if (hw_nv_frames >= 100000) {
        fputs("{\"event\":\"limit\"}\n", hw_nv_file);
        fclose(hw_nv_file);
        hw_nv_file = NULL;
        fprintf(stderr, "HELWORKS_XBOX_TRACE frame limit\n");
        return;
    }
    pthread_mutex_lock(&hw_nv_mutex);
    c = hw_nv_pending;
    memset(&hw_nv_pending, 0, sizeof(hw_nv_pending));
    pthread_mutex_unlock(&hw_nv_mutex);
    hw_nv_totals.dispatches += c.dispatches;
    hw_nv_totals.words += c.words;
    hw_nv_totals.draws += c.draws;
    fprintf(hw_nv_file, "{\"event\":\"frame\",\"frame\":%llu,\"virtualNs\":%lld,"
            "\"dispatches\":%llu,\"words\":%llu,\"kelvin\":%llu,"
            "\"arrays\":%llu,\"vertices\":%llu,\"indices\":%llu,"
            "\"inlineWords\":%llu,\"merged\":%llu,\"draws\":%llu,"
            "\"clears\":%llu,\"flips\":%llu,\"blits\":%llu,\"unhandled\":%llu,"
            "\"totalDispatches\":%llu,\"totalWords\":%llu,\"totalDraws\":%llu}\n",
            ++hw_nv_frames, ns, c.dispatches, c.words, c.kelvin, c.arrays,
            c.vertices, c.indices, c.inline_words, c.merged, c.draws, c.clears,
            c.flips, c.blits, c.unhandled, hw_nv_totals.dispatches,
            hw_nv_totals.words, hw_nv_totals.draws);
    if (fflush(hw_nv_file) || ferror(hw_nv_file)) {
        fprintf(stderr, "HELWORKS_XBOX_TRACE write error\n");
        fclose(hw_nv_file);
        hw_nv_file = NULL;
    }
}
#endif
#endif
