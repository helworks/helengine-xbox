// GPU interface regression, not a PBR material implementation.
cbuffer TransformBuffer : register(b0) { row_major float4x4 worldViewProj; };
struct VertexInput { float3 position : POSITION; float3 normal : NORMAL; float2 uv : TEXCOORD0; };
struct PixelInput { float4 position : SV_POSITION; float3 world : TEXCOORD0; float3 normal : TEXCOORD1; float2 uv : TEXCOORD2; };
PixelInput VS(VertexInput input) {
    PixelInput output;
    output.position = mul(float4(input.position, 1.0f), worldViewProj);
    output.world = input.position * 0.125f;
    output.normal = input.normal;
    output.uv = input.uv;
    return output;
}
float4 PS(PixelInput input) : SV_Target {
    return float4(input.world + input.normal + float3(input.uv, 0.0f), 1.0f);
}
