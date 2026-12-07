using System.Buffers.Binary;
using System.Text;

namespace helengine.xbox.shaderprobe;

/// <summary>Records a compiler-confirmed semantic and its NV2A attribute or varying route.</summary>
public sealed class XboxShaderInterfaceBinding {
    /// <summary>Gets record kind: 4 VS input, 5 VS output, 6 PS input, 7 PS output.</summary>
    public int Kind { get; init; }
    /// <summary>Gets the canonical POSITION, COLOR0 or TEXCOORD0 semantic.</summary>
    public string Semantic { get; init; }
    /// <summary>Gets the NV2A attribute/varying route, or zero for the pixel colour target.</summary>
    public int Register { get; init; }
    /// <summary>Gets the number of float components in the active interface element.</summary>
    public int Components { get; init; }

    /// <summary>Reads final Cg interface assignments and checks the pinned translator's bounded ABI.</summary>
    public static IReadOnlyList<XboxShaderInterfaceBinding> Read(string assembly, bool vertex) {
        ArgumentNullException.ThrowIfNull(assembly);
        List<XboxShaderInterfaceBinding> result = [];
        HashSet<string> occupied = new(StringComparer.Ordinal);
        string prefix = vertex ? "#var " : "//var ";
        foreach (string line in assembly.Split('\n')) {
            string text = line.Trim();
            if (!text.StartsWith(prefix, StringComparison.Ordinal)) continue;
            string[] fields = text[prefix.Length..].Split(':', StringSplitOptions.TrimEntries);
            if (fields.Length != 5) throw Invalid(text);
            bool input = fields[1].StartsWith("$vin.", StringComparison.Ordinal);
            bool output = fields[1].StartsWith("$vout.", StringComparison.Ordinal);
            if (!input && !output) continue;
            if (fields[4] == "0") continue;
            if (fields[4] != "1") throw Invalid(text);
            string semantic = fields[1][(input ? 5 : 6)..];
            int components = fields[0].StartsWith("float2 ", StringComparison.Ordinal) ? 2 : fields[0].StartsWith("float3 ", StringComparison.Ordinal) ? 3 : fields[0].StartsWith("float4 ", StringComparison.Ordinal) ? 4 : 0;
            int kind = vertex ? (input ? 4 : 5) : (input ? 6 : 7);
            if (!Route(kind, semantic, components, out string location, out int register) ||
                fields[2] != location || !occupied.Add(kind + ":" + semantic)) throw Invalid(text);
            result.Add(new XboxShaderInterfaceBinding { Kind = kind, Semantic = semantic, Register = register, Components = components });
        }
        if (!result.Any(item => item.Kind == (vertex ? 5 : 7) && item.Semantic == (vertex ? "POSITION" : "COLOR0")))
            throw Invalid("Missing required stage output.");
        return result.OrderBy(item => item.Kind).ThenBy(item => item.Register).ToList().AsReadOnly();
    }

    /// <summary>Rejects missing or incompatible routes before publishing a selected pair.</summary>
    public static void ValidatePair(IReadOnlyList<XboxShaderInterfaceBinding> vertex, IReadOnlyList<XboxShaderInterfaceBinding> pixel) {
        ArgumentNullException.ThrowIfNull(vertex);
        ArgumentNullException.ThrowIfNull(pixel);
        foreach (XboxShaderInterfaceBinding input in pixel.Where(item => item.Kind == 6)) {
            if (!vertex.Any(output => output.Kind == 5 && output.Semantic == input.Semantic &&
                output.Register == input.Register && output.Components == input.Components))
                throw Invalid("Pixel input has no matching vertex route: " + input.Semantic);
        }
    }

    /// <summary>Checks physical pair metadata in native-validated compiler artifacts before packaging.</summary>
    public static void ValidateArtifacts(byte[] vertex, byte[] pixel) {
        ValidatePair(ReadArtifact(vertex, true), ReadArtifact(pixel, false));
    }

    /// <summary>Bounds and decodes interface records; GPU instruction validation remains the native extractor's responsibility.</summary>
    private static IReadOnlyList<XboxShaderInterfaceBinding> ReadArtifact(byte[] bytes, bool vertex) {
        ArgumentNullException.ThrowIfNull(bytes);
        if (bytes.Length < 128 || Word(bytes, 0) != 0x31535848 || Word(bytes, 4) != 6 ||
            Word(bytes, 8) != (vertex ? 1u : 2u) || Word(bytes, 16) != 2)
            throw Invalid("Invalid physical-interface artifact header.");
        uint words = Word(bytes, 12), constants = Word(bytes, 120), resources = Word(bytes, 124);
        if (words == 0 || words > 544 || constants > (vertex ? 96u : 2u) || resources == 0 || resources > 102 ||
            bytes.Length != 128L + words * 4L + constants * 72L + resources * 80L)
            throw Invalid("Invalid physical-interface artifact length.");
        uint checksum = 2166136261;
        for (int index = 128; index < bytes.Length; ++index) checksum = unchecked((checksum ^ bytes[index]) * 16777619);
        if (checksum != Word(bytes, 20)) throw Invalid("Physical-interface artifact checksum mismatch.");
        List<XboxShaderInterfaceBinding> result = [];
        HashSet<string> occupied = new(StringComparer.Ordinal);
        int start = checked(128 + (int)words * 4 + (int)constants * 72);
        for (int index = 0; index < resources; ++index) {
            int offset = start + index * 80;
            uint kind = Word(bytes, offset);
            if (kind < 4) {
                if (vertex ? kind != 3 : kind != 1 && kind != 2) throw Invalid("Foreign resource kind.");
                continue;
            }
            if (vertex ? kind != 4 && kind != 5 : kind != 6 && kind != 7)
                throw Invalid("Foreign interface stage.");
            ReadOnlySpan<byte> name = bytes.AsSpan(offset + 4, 64);
            int length = name.IndexOf((byte)0);
            if (length <= 0 || name[length..].IndexOfAnyExcept((byte)0) >= 0)
                throw Invalid("Invalid semantic padding.");
            string semantic = Encoding.ASCII.GetString(name[..length]);
            uint width = Word(bytes, offset + 72);
            if (width > 4) throw Invalid("Invalid physical interface width.");
            int components = (int)width;
            if (!Route((int)kind, semantic, components, out _, out int register) ||
                Word(bytes, offset + 68) != register || Word(bytes, offset + 76) != 0 ||
                !occupied.Add(kind + ":" + semantic)) throw Invalid("Invalid physical interface assignment.");
            result.Add(new XboxShaderInterfaceBinding { Kind = (int)kind, Semantic = semantic, Register = register, Components = components });
        }
        if (!result.Any(item => item.Kind == (vertex ? 5 : 7) && item.Semantic == (vertex ? "POSITION" : "COLOR0")))
            throw Invalid("Missing required stage output.");
        return result.AsReadOnly();
    }

    /// <summary>Maps only measured mesh attributes and raw TEX0–2 routes; sampling remains separately bounded.</summary>
    private static bool Route(int kind, string semantic, int components, out string location, out int register) {
        location = ""; register = 0;
        if (semantic == "POSITION" && (kind == 4 && components is 3 or 4 || kind == 5 && components == 4)) {
            location = kind == 4 ? "ATTR0" : "HPOS"; return true;
        }
        if (semantic == "NORMAL" && kind == 4 && components == 3) { location = "ATTR2"; register = 2; return true; }
        if (semantic == "COLOR0" && components == 4 && kind is >= 4 and <= 7) {
            location = kind == 4 ? "ATTR3" : kind == 5 ? "COL0" : kind == 6 ? "COLOR0" : "COLOR";
            register = kind == 7 ? 0 : 3; return true;
        }
        int index = semantic switch { "TEXCOORD0" => 0, "TEXCOORD1" => 1, "TEXCOORD2" => 2, _ => -1 };
        if (index < 0 || kind == 7 || components is < 2 or > 4 ||
            kind == 4 && (index != 0 || components is not (2 or 4))) return false;
        // Preserve the legacy float2 TEX0 UV ABI; add only the measured
        // standard world(float3), normal(float3), UV(float2) varying contract.
        if (kind != 4 && (index == 0 && components is not (2 or 3) ||
            index == 1 && components != 3 || index == 2 && components != 2)) return false;
        register = 9 + index;
        location = kind == 5 ? "TEX" + index : "TEXCOORD" + index;
        return kind is >= 4 and <= 6;
    }

    /// <summary>Reads a bounded little-endian artifact field.</summary>
    private static uint Word(byte[] bytes, int offset) => BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(offset, 4));

    /// <summary>Provides a stable diagnostic for unsupported or conflicting physical assignments.</summary>
    static InvalidOperationException Invalid(string detail) => new("XBOX_SHADER_INTERFACE: " + detail);
}
