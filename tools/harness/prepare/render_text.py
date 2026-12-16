"""Enable native glyphs and cached rounded sprites only in the isolated Xbox harness worker."""


def patch(original):
    """Adapt the handwritten renderer in memory. Leave the generated Core and checkout untouched."""
    text = original.decode().replace('\r\n','\n')
    if text.count('    RecordUnsupported("text");')!=1 or text.count('    RecordUnsupported("rounded rect");')!=1:
        raise ValueError('unexpected XboxRenderManager2D source')
    text = text.replace('#include "TextureAsset.hpp"', '''#include "TextureAsset.hpp"
#if !defined(HELENGINE_XBOX_HAS_SHADER_RUNTIME)
#include "IRoundedRectDrawable2D.hpp"
#include "ITextDrawable2D.hpp"
#include "RenderCommandListBuilder2D.hpp"
#include "RenderList2D.hpp"
#include "XboxRoundedTextureCache.hpp"
#include <cstring>
#endif''')
    # Use the engine's layout and command generator. Atlas UVs and tint use the
    # native debug badge submission path, which is independent of shader assets.
    a = text.index('        XboxSpriteInput input{};',text.index('void XboxRenderManager2D::DrawDebugBuildIndicator'))
    b = text.index('        if (TryBuildXboxSpriteQuad',a)
    glyph = '''    if (!renderer_ || !text || text->get_Text().empty()) return;
    ::RenderList2D queue(1);
    queue.Add(text);
    ::RenderCommandListBuilder2D builder;
    auto* commands = builder.Build(&queue);
    ::float4 clip(0,0,renderer_->Width(),renderer_->Height());
    for (int32_t i=0; i<commands->get_Count(); ++i) {
        const auto kind = commands->GetCommandType(i);
        if (kind == ::RenderCommand2DType::ClipPush) {
            clip = commands->GetClipPushRect(commands->GetClipPushPayloadIndex(i));
            continue;
        }
        if (kind == ::RenderCommand2DType::ClipPop) continue;
        if (kind != ::RenderCommand2DType::GlyphQuad) {
            RecordUnsupported("unexpected text command");
            break;
        }
        const auto p = commands->GetGlyphQuadPayloadIndex(i);
        auto* texture = dynamic_cast<XboxRuntimeTexture*>(commands->GetGlyphQuadTexture(p));
        if (!texture || texture->IsDisposedNative()) {
            RecordUnsupported("missing glyph atlas");
            break;
        }
        const auto bounds = commands->GetGlyphQuadBounds(p);
        const auto source = commands->GetGlyphQuadSourceRect(p);
        const auto tint = commands->GetGlyphQuadColor(p);
''' + text[a:b] + '''        if (input.Width<=0 || input.Height<=0 || !input.Tint[3]) continue;
        const float left = std::fmax(input.X, static_cast<float>(clip.X));
        const float top = std::fmax(input.Y, static_cast<float>(clip.Y));
        const float right = std::fmin(input.X+input.Width, static_cast<float>(clip.X)+static_cast<float>(clip.Z));
        const float bottom = std::fmin(input.Y+input.Height, static_cast<float>(clip.Y)+static_cast<float>(clip.W));
        if (left>=right || top>=bottom) continue;
        input.SourceX += (left-input.X)*input.SourceWidth/input.Width;
        input.SourceY += (top-input.Y)*input.SourceHeight/input.Height;
        input.SourceWidth *= (right-left)/input.Width;
        input.SourceHeight *= (bottom-top)/input.Height;
        input.X=left; input.Y=top; input.Width=right-left; input.Height=bottom-top;
        if (TryBuildXboxSpriteQuad(input,quad)!=XboxSpriteStatus::Ok || !renderer_->DrawSprite(quad,*texture)) {
            RecordUnsupported("glyph submission failed");
            break;
        }
    }
    builder.Dispose();
    queue.Dispose();
    ++textLastFrame_;'''
    text = text.replace('    (void)text;\n    RecordUnsupported("text");',glyph)
    # Preserve the native style normalization, coverage rasterizer, lifetime and cache limits.
    text = text.replace('class SpriteQueueVisitor final', '''#if !defined(HELENGINE_XBOX_HAS_SHADER_RUNTIME)
XboxRoundedTextureCache<XboxRuntimeTexture>* harnessRounded = nullptr;
#endif
class SpriteQueueVisitor final''')
    text = text.replace('    SpriteQueueVisitor visitor;', '''#if !defined(HELENGINE_XBOX_HAS_SHADER_RUNTIME)
    if (!harnessRounded) harnessRounded = new XboxRoundedTextureCache<XboxRuntimeTexture>();
    harnessRounded->BeginFrame();
#endif
    SpriteQueueVisitor visitor;''')
    a = text.index('    const auto size = shape->get_Size();')
    b = text.index('    ::Batch2DRun run(',a)
    rounded = '''    if (!shape || !renderer_ || !harnessRounded) return;
    auto* owner = shape->get_Parent();
    if (!owner || !owner->get_IsHierarchyEnabled()) return;
''' + text[a:b].replace('roundedCache_.Get','harnessRounded->Get') + '''    XboxSpriteInput input{};
    input.X = static_cast<float>(position.X); input.Y = static_cast<float>(position.Y);
    input.Width = static_cast<float>(size.X); input.Height = static_cast<float>(size.Y);
    input.RotationRadians = static_cast<float>(shape->get_Rotation());
    input.SourceWidth = input.SourceHeight = 1;
    input.RealTextureWidth = texture->Layout().RealWidth;
    input.RealTextureHeight = texture->Layout().RealHeight;
    input.StoredTextureWidth = texture->Layout().StorageWidth;
    input.StoredTextureHeight = texture->Layout().StorageHeight;
    input.Tint[0] = input.Tint[1] = input.Tint[2] = input.Tint[3] = 255;
    XboxSpriteQuad quad{};
    if (TryBuildXboxSpriteQuad(input,quad)!=XboxSpriteStatus::Ok || !renderer_->DrawSprite(quad,*texture))
        RecordUnsupported("rounded submission failed");
    else ++roundedLastFrame_;'''
    text = text.replace('    (void)shape;\n    RecordUnsupported("rounded rect");',rounded)
    text = text.replace('    shaderSource_ = nullptr;\n#endif','''    shaderSource_ = nullptr;
#else
    delete harnessRounded;
    harnessRounded = nullptr;
#endif''')
    required = ('#include "RenderList2D.hpp"', 'harnessRounded->BeginFrame();', 'delete harnessRounded;',
                'harnessRounded->Get(', 'builder.Build(&queue)', 'queue.Dispose();')
    if any(text.count(key) != 1 for key in required):
        raise ValueError('incomplete Xbox harness renderer adaptation')
    return text.encode()
