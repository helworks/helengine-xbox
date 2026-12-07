#pragma once

// GPU rendering for the native Xbox probe: persistent vertex storage, vertex
// program / register-combiner setup, unlit render state and indexed
// submission through pbkit. Owns no presentation state (see XboxVideo).

#include "XboxBootHost.hpp"
#include "XboxCubeMesh.hpp"
#include "XboxMath.hpp"
#include "XboxSpriteGeometry.hpp"
#include "XboxBatch2DSubmission.hpp"

namespace helengine::xbox {

class XboxRuntimeTexture;
class XboxShaderProgram;
class XboxShaderMaterial;

struct RendererCounters {
    unsigned Allocations = 0; // GPU-visible allocations performed
    unsigned Releases = 0;    // GPU-visible allocations released
    unsigned DrawCalls = 0;   // indexed submissions issued
    unsigned Triangles = 0;   // triangles submitted (cumulative)
    unsigned GeometrySynchronizations = 0;
    unsigned GeometrySynchronizationFailures = 0;
    unsigned GeometryWaitMilliseconds = 0;
    unsigned GeometryMaxWaitMilliseconds = 0;
};

class XboxRasterRenderer {
public:
    // Allocates GPU-visible vertex storage once, uploads the vertex program and
    // combiner setup, and computes the fixed camera/projection for the given
    // back-buffer extent. Returns false on any detected failure.
    bool Initialize(unsigned width, unsigned height);

    // Submits the probe geometry for one frame between XboxVideo::BeginFrame
    // and XboxVideo::EndFrame. Performs no allocation.
    bool Draw(ProbeMode mode);

    // Explicit compiled-program path; does not select a fallback on failure.
    // The matrix register comes from the validated shader binding layout.
    bool BindCompiledShader(const XboxShaderProgram& program, const Matrix4& clip, int matrixRegister,
                            unsigned textureWidth, unsigned textureHeight);
    // Uses per-material values and compiler-resolved rows; no assumed matrix register.
    bool BindCompiledMaterial(const XboxShaderMaterial& material, const Matrix4& clip,
                              unsigned textureWidth, unsigned textureHeight);

    // Pushes the shared unlit render state once per authored frame. The
    // authored path draws a variable number of meshes, so state is separated
    // from submission rather than pushed per draw as the probe does.
    bool BeginAuthoredFrame();
    // Opt-in CPU-lit frames must finish prior vertex reads before any shared-model mutation.
    // Uses the same bounded five-second GPU-idle policy as XboxVideo::Drain.
    bool SynchronizeAuthoredGeometry();

    // Submits one authored mesh with its own clip matrix and GPU-visible
    // vertex array. The array must be the same interleaved layout the probe
    // uses and must stay resident until the GPU has consumed the frame.
    // Performs no allocation. Must follow BeginAuthoredFrame.
    bool DrawAuthored(const Matrix4& clip,
                      const CubeVertex* gpuVertices,
                      unsigned vertexCount,
                      const unsigned short* indices,
                      unsigned indexCount,
                      const XboxShaderMaterial* material = nullptr,
                      const XboxRuntimeTexture* texture = nullptr);

    // Begins the ordered 2D overlay pass after Core's 3D draws.
    bool BeginSpritePass();
    /// Starts a final full-target pass in the reserved tail, preserving in-flight scene vertices.
    bool BeginDebugBuildIndicatorPass();
    /// Submits an untextured quad through the ordinary sprite vertex path and unlit combiner.
    bool DrawSolidSprite(const XboxSpriteQuad& quad);
    bool DrawSprite(const XboxSpriteQuad& quad, const XboxRuntimeTexture& texture);
    bool DrawCompiledBatch(const XboxBatch2DSubmission& batch, const XboxShaderMaterial& material,
                           const Matrix4& projection, const XboxRuntimeTexture& texture,
                           unsigned viewportX, unsigned viewportY, unsigned viewportWidth, unsigned viewportHeight);
    unsigned Width() const { return static_cast<unsigned>(viewportScale_[0] * 2); }
    unsigned Height() const { return static_cast<unsigned>(-viewportScale_[1] * 2); }

    // Releases GPU-visible storage. Call only after the GPU has been drained.
    void Shutdown();

    RendererCounters Counters() const { return counters_; }

    /// Reports scene quads already queued so a rejected batch retains its actual frame budget.
    unsigned QueuedSpriteQuads() const { return spriteCount_; }
    /// Reports the active scene arena or reserved final-pass tail capacity.
    unsigned SpriteQuadCapacity() const { return spriteCapacity_; }

private:
    bool UploadPrograms();
    bool UploadVertexProgram(const uint32_t* program, unsigned instructionCount);
    void PushUnlitCombiner();
    void PushSpriteCombiner();
    bool BuildTransforms(unsigned width, unsigned height);
    void PushRenderState();
    void PushConstants(const Matrix4& clip);
    void PushVertexAttributes(const CubeVertex* base);
    void PushSpriteVertexAttributes(const XboxSpriteVertex* base);
    void PushIndexedTriangles(const unsigned short* indices, unsigned indexCount);

    bool initialized_ = false;
    CubeVertex* gpuVertices_ = nullptr; // write-combined contiguous memory; never read back
    XboxSpriteVertex* gpuSpriteVertices_ = nullptr;
    unsigned spriteCount_ = 0;
    /// Bounds the active scene arena or its six-quad final-pass tail.
    unsigned spriteCapacity_ = 0;
    bool spritePassActive_ = false;
#if defined(HELENGINE_XBOX_HAS_GENERATED_CORE)
    bool spriteCapacityReported_ = false;
#endif
    unsigned gpuVertexCount_ = 0;
    unsigned cubeFirstVertex_ = 0;
    unsigned triangleFirstVertex_ = 0;
    CubeGeometry cube_{};               // ordinary CPU memory; indices are emitted into the push buffer
    unsigned short cubeDrawOrder_[CubeGeometry::IndexCount]{};
    unsigned short triangleIndices_[3]{};
    Matrix4 cubeClip_{};
    Matrix4 triangleClip_{};
    float viewportScale_[4]{};
    float viewportOffset_[4]{};
    RendererCounters counters_{};
};

} // namespace helengine::xbox
