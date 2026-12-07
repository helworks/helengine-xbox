#pragma once
#include "XboxShaderProgram.hpp"
#include <cstring>

namespace helengine::xbox {
// Explicit reserved authored profiles; generic shaders never select CPU lighting implicitly.
enum class XboxCpuLightingProfile { Disabled, Color, Textured };
inline XboxCpuLightingProfile ResolveCpuLightingProfile(const char* shaderId) {
    if (shaderId != nullptr && std::strcmp(shaderId, "shaders.rendering.XboxSimpleLitColor") == 0)
        return XboxCpuLightingProfile::Color;
    if (shaderId != nullptr && std::strcmp(shaderId, "shaders.rendering.XboxSimpleLitTextured") == 0)
        return XboxCpuLightingProfile::Textured;
    return XboxCpuLightingProfile::Disabled;
}

inline bool ValidateCpuLightingProfile(const XboxShaderProgram& program, XboxCpuLightingProfile profile, const char*& reason) {
    reason = "Xbox CPU-lighting profile requires its measured color/transform interface";
    if (profile != XboxCpuLightingProfile::Color && profile != XboxCpuLightingProfile::Textured) return false;
    XboxShaderArtifactView vertex{}, pixel{};
    if (!program.ReadVertexArtifact(vertex, reason) || !program.ReadPixelArtifact(pixel, reason)) return false;
    reason = "Xbox CPU-lighting profile requires its measured color/transform interface";
    if (!vertex.HasPhysicalInterface || !pixel.HasPhysicalInterface || vertex.ConstantBindingCount != 9 || pixel.ConstantBindingCount != 0)
        return false;
    bool rows[9] = {};
    for (uint32_t index = 0; index < vertex.ConstantBindingCount; ++index) {
        const uint8_t* binding = vertex.ConstantBindings + index * 72;
        const char* name = reinterpret_cast<const char*>(binding);
        const uint32_t row = ReadShaderWord(binding + 64);
        unsigned slot;
        if (std::strcmp(name, "TransformBuffer") == 0 && row < 4) slot = row;
        else if (std::strcmp(name, "BaseColorBuffer") == 0 && row == 0) slot = 4;
        else if (std::strcmp(name, "gl_HalfPixel") == 0 && row == 0) slot = 5;
        else if (std::strcmp(name, "Xbox_TextureExtent") == 0 && row == 0) slot = 6;
        else if (std::strcmp(name, "Xbox_ViewportScale") == 0 && row == 0) slot = 7;
        else if (std::strcmp(name, "Xbox_ViewportOffset") == 0 && row == 0) slot = 8;
        else return false;
        if (rows[slot]) return false;
        rows[slot] = true;
    }
    const bool textured = profile == XboxCpuLightingProfile::Textured;
    auto interface = [](const XboxShaderArtifactView& artifact, uint32_t kind, const char* semantic, uint32_t components) {
        unsigned matches = 0;
        for (uint32_t index = 0; index < artifact.ResourceBindingCount; ++index) {
            const uint8_t* record = artifact.ResourceBindings + index * 80;
            if (ReadShaderWord(record) == kind && std::strcmp(reinterpret_cast<const char*>(record + 4), semantic) == 0
                && ReadShaderWord(record + 72) == components) ++matches;
        }
        return matches == 1;
    };
    if (!interface(vertex, 4, "POSITION", 3) || !interface(vertex, 4, "COLOR0", 4)
        || !interface(vertex, 5, "POSITION", 4) || !interface(vertex, 5, "COLOR0", 4)
        || !interface(pixel, 6, "COLOR0", 4) || !interface(pixel, 7, "COLOR0", 4)) return false;
    unsigned vertexInputs = 0, vertexOutputs = 0, pixelInputs = 0, pixelOutputs = 0, textures = 0, samplers = 0;
    for (uint32_t index = 0; index < vertex.ResourceBindingCount; ++index) {
        const uint32_t kind = ReadShaderWord(vertex.ResourceBindings + index * 80);
        vertexInputs += kind == 4; vertexOutputs += kind == 5;
    }
    for (uint32_t index = 0; index < pixel.ResourceBindingCount; ++index) {
        const uint8_t* record = pixel.ResourceBindings + index * 80;
        const uint32_t kind = ReadShaderWord(record);
        pixelInputs += kind == 6; pixelOutputs += kind == 7;
        if (kind == 1 || kind == 2) {
            const char* expected = kind == 1 ? "DiffuseTexture" : "DiffuseTextureSampler";
            if (!textured || std::strcmp(reinterpret_cast<const char*>(record + 4), expected) != 0 || ReadShaderWord(record + 68) != 0)
                return false;
            textures += kind == 1; samplers += kind == 2;
        }
    }
    if (vertexInputs != (textured ? 3u : 2u) || vertexOutputs != (textured ? 3u : 2u)
        || pixelInputs != (textured ? 2u : 1u) || pixelOutputs != 1
        || textures != unsigned(textured) || samplers != unsigned(textured)) return false;
    if (textured && (!interface(vertex, 4, "TEXCOORD0", 2) || !interface(vertex, 5, "TEXCOORD0", 2)
        || !interface(pixel, 6, "TEXCOORD0", 2))) return false;
    reason = nullptr;
    return true;
}
}
