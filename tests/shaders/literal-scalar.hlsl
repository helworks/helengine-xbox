cbuffer TransformBuffer : register(b0) { float4x4 worldViewProj; };
struct VSInput { float3 position : POSITION; };
struct VSOutput { float4 position : SV_Position; };
VSOutput VSMain(VSInput input) {
    VSOutput output;
    output.position = mul(float4(input.position, 1.0f), worldViewProj);
    return output;
}
