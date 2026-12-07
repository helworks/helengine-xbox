using System.Globalization;
using System.Text.RegularExpressions;

namespace helengine.xbox.shaderprobe;

/// <summary>Preserves one immutable Cg-owned float4 constant register.</summary>
public sealed class XboxVertexLiteralConstant {
    /// <summary>Gets the physical vp20 register receiving the literal.</summary>
    public int Register { get; init; }
    /// <summary>Gets the four finite values in compiler-emitted component order.</summary>
    public IReadOnlyList<float> Values { get; init; }

    /// <summary>Reads literal metadata without modifying generated Cg or assembly.</summary>
    public static IReadOnlyList<XboxVertexLiteralConstant> Read(string assembly, IReadOnlyList<XboxVertexConstantBinding> uniforms) {
        ArgumentNullException.ThrowIfNull(assembly);
        ArgumentNullException.ThrowIfNull(uniforms);
        HashSet<int> occupied = new(uniforms.Select(binding => binding.Register));
        List<XboxVertexLiteralConstant> result = [];
        foreach (string line in assembly.Split('\n')) {
            string text = line.Trim();
            if (!text.StartsWith("#const", StringComparison.Ordinal)) continue;
            Match match = Regex.Match(text, @"^#const\s+c\[([0-9]+)\]\s*=\s*(.*)$", RegexOptions.CultureInvariant);
            if (!match.Success || !int.TryParse(match.Groups[1].Value, NumberStyles.None, CultureInfo.InvariantCulture, out int register) ||
                register >= 93 || !occupied.Add(register)) throw Invalid(text);
            string[] components = match.Groups[2].Value.Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
            if (components.Length is < 1 or > 4) throw Invalid(text);
            float[] values = new float[4];
            for (int index = 0; index < components.Length; index++) {
                if (!float.TryParse(components[index], NumberStyles.Float, CultureInfo.InvariantCulture, out values[index]) ||
                    !float.IsFinite(values[index])) throw Invalid(text);
            }
            if (components.Length < 4) ValidateShortConstantUses(assembly, register, components.Length);
            result.Add(new XboxVertexLiteralConstant { Register = register, Values = Array.AsReadOnly(values) });
        }
        return result.OrderBy(item => item.Register).ToList().AsReadOnly();
    }

    /// <summary>Allows short Cg metadata only when every observable source component is explicitly declared.</summary>
    private static void ValidateShortConstantUses(string assembly, int register, int components) {
        bool used = false;
        foreach (string line in assembly.Split('\n')) {
            string instruction = line.Trim();
            if (instruction.Length == 0 || instruction.StartsWith('#') || instruction.StartsWith('!')) continue;
            foreach (Match reference in Regex.Matches(instruction, @"\bc\[([^\]]*)\](?:\.([A-Za-z0-9_]+))?", RegexOptions.CultureInvariant)) {
                // Indirect addressing could observe a padded lane in this row.
                if (!int.TryParse(reference.Groups[1].Value, NumberStyles.None, CultureInfo.InvariantCulture, out int referenced))
                    throw Invalid("Short literal cannot prove an indirect constant read: " + instruction);
                if (referenced != register) continue;
                string swizzle = reference.Groups[2].Value;
                if (!reference.Groups[2].Success || swizzle.Length is < 1 or > 4 ||
                    swizzle.Any(component => "xyzw".IndexOf(component) is int index && (index < 0 || index >= components)))
                    throw Invalid("Short literal reads an undeclared component: " + instruction);
                used = true;
            }
        }
        if (!used) throw Invalid("Short literal has no explicit component use: c[" + register + "]");
    }

    /// <summary>Rejects malformed, reserved or overlapping register assignments.</summary>
    static InvalidOperationException Invalid(string detail) => new("XBOX_SHADER_LITERAL: " + detail);
}
