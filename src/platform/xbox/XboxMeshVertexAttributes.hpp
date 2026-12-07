#pragma once
#include "XboxCubeMesh.hpp"
#include <cstddef>
#include <cstdint>
#include <pbkit/nv_regs.h>

namespace helengine::xbox {
/// Emits the mesh ABI once; caller owns the push buffer and all GPU allocations.
template<class PushBurst, class PushSingle>
uint32_t* PushMeshVertexAttributes(uint32_t* p, const CubeVertex* vertices, PushBurst burst, PushSingle single) {
    static_assert(sizeof(CubeVertex) == 48 && offsetof(CubeVertex, Normal) == 28);
    struct Attribute { unsigned Index; unsigned Width; size_t Offset; };
    const Attribute attributes[] = {
        {0, 3, offsetof(CubeVertex, Position)},
        {3, 4, offsetof(CubeVertex, Color)},
        {2, 3, offsetof(CubeVertex, Normal)},
        {9, 2, offsetof(CubeVertex, TexCoord)}
    };
    burst(p++, NV097_SET_VERTEX_DATA_ARRAY_FORMAT, 16);
    for (unsigned attribute = 0; attribute < 16; ++attribute) *(p++) = NV097_SET_VERTEX_DATA_ARRAY_FORMAT_TYPE_F;
    for (const Attribute& attribute : attributes) {
        const uint32_t format = NV097_SET_VERTEX_DATA_ARRAY_FORMAT_TYPE_F |
            ((attribute.Width << (__builtin_ffs(NV097_SET_VERTEX_DATA_ARRAY_FORMAT_SIZE) - 1)) & NV097_SET_VERTEX_DATA_ARRAY_FORMAT_SIZE) |
            ((sizeof(CubeVertex) << (__builtin_ffs(NV097_SET_VERTEX_DATA_ARRAY_FORMAT_STRIDE) - 1)) & NV097_SET_VERTEX_DATA_ARRAY_FORMAT_STRIDE);
        p = single(p, NV097_SET_VERTEX_DATA_ARRAY_FORMAT + attribute.Index * 4, format);
        p = single(p, NV097_SET_VERTEX_DATA_ARRAY_OFFSET + attribute.Index * 4,
            static_cast<uint32_t>(reinterpret_cast<uintptr_t>(vertices) + attribute.Offset) & 0x03ffffffu);
    }
    return p;
}
}
