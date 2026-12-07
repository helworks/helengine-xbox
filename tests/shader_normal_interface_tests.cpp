#include "platform/xbox/XboxMeshVertexAttributes.hpp"
#include "platform/xbox/XboxShaderProgram.hpp"
#include <cassert>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>

using namespace helengine::xbox;
static uint32_t registers[0x2000 / 4]{};
static void Burst(uint32_t* output, uint32_t method, unsigned count) {
    assert(method == NV097_SET_VERTEX_DATA_ARRAY_FORMAT && count == 16);
    *output = method | (count << 18);
}
static uint32_t* Single(uint32_t* output, uint32_t method, uint32_t value) {
    assert(method % 4 == 0 && method < sizeof(registers));
    registers[method / 4] = value;
    *output++ = method; *output++ = value; return output;
}
static uint32_t Field(unsigned attribute, uint32_t mask) {
    return (registers[(NV097_SET_VERTEX_DATA_ARRAY_FORMAT + attribute * 4) / 4] & mask) >> (__builtin_ffs(mask) - 1);
}
static void Vertex(void* counter, unsigned, const uint32_t*) { ++*static_cast<unsigned*>(counter); }
static void Pixel(void*, uint32_t method, uint32_t value) { assert(method < sizeof(registers)); registers[method / 4] = value; }
int main(int argc, char** argv) {
    assert(argc == 3);
    CubeVertex vertices[2]{};
    vertices[0].Position[0] = 1; vertices[0].Color[0] = 2;
    vertices[0].Normal[0] = 3; vertices[0].TexCoord[0] = 4;
    uint32_t commands[64]{};
    uint32_t* end = PushMeshVertexAttributes(commands, vertices, Burst, Single);
    // The first burst disables all 16 arrays before enabling exactly four.
    assert(commands[0] == (NV097_SET_VERTEX_DATA_ARRAY_FORMAT | (16u << 18)));
    for (unsigned i = 1; i <= 16; ++i) assert(commands[i] == NV097_SET_VERTEX_DATA_ARRAY_FORMAT_TYPE_F);
    assert(Field(2, NV097_SET_VERTEX_DATA_ARRAY_FORMAT_SIZE) == 3);
    assert(end - commands == 33); // 132 bytes, 16 additional bytes per mesh draw.
    const unsigned attributes[] = {0, 3, 2, 9}, widths[] = {3, 4, 3, 2}, offsets[] = {0, 12, 28, 40};
    for (unsigned i = 0; i < 4; ++i) {
        assert(Field(attributes[i], NV097_SET_VERTEX_DATA_ARRAY_FORMAT_SIZE) == widths[i]);
        assert(Field(attributes[i], NV097_SET_VERTEX_DATA_ARRAY_FORMAT_STRIDE) == sizeof(CubeVertex));
        assert(registers[(NV097_SET_VERTEX_DATA_ARRAY_OFFSET + attributes[i] * 4) / 4] ==
            ((reinterpret_cast<uintptr_t>(vertices) + offsets[i]) & 0x03ffffffu));
        assert(*reinterpret_cast<float*>(reinterpret_cast<uint8_t*>(vertices) + offsets[i]) == (i == 2 ? 3 : i == 3 ? 4 : i + 1));
    }
    std::vector<uint8_t> artifacts[2];
    for (unsigned i = 0; i < 2; ++i) {
        std::ifstream input(argv[i + 1], std::ios::binary); assert(input.good());
        artifacts[i].assign(std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>());
    }
    XboxShaderProgram program; const char* reason = nullptr;
    assert(program.Load(artifacts[0].data(), artifacts[0].size(), artifacts[1].data(), artifacts[1].size(), reason));
    unsigned instructions = 0;
    assert(program.Bind(Vertex, Pixel, &instructions, reason));
    assert(instructions > 0 && registers[NV097_SET_SHADER_OTHER_STAGE_INPUT / 4] == 0);
    const uint32_t expected = NV097_SET_SHADER_STAGE_PROGRAM_STAGE0_PASS_THROUGH |
        (NV097_SET_SHADER_STAGE_PROGRAM_STAGE1_PASS_THROUGH << 5) |
        (NV097_SET_SHADER_STAGE_PROGRAM_STAGE2_PASS_THROUGH << 10);
    assert(registers[NV097_SET_SHADER_STAGE_PROGRAM / 4] == expected);
    std::printf("Native mesh ABI: stride=%zu normal_offset=%zu push_bytes=%zu extra_vertex_bytes=0; real normal/varying shader bind passed.\n",
        sizeof(CubeVertex), offsetof(CubeVertex, Normal), static_cast<size_t>(end - commands) * 4);
}
