using helengine.xbox.shaderprobe;

/// <summary>Requires compiler-owned literal rows to retain values and reject colliding assignments.</summary>
internal static class VertexLiteralTests {
    /// <summary>Requires real Cg output to survive native artifact publication with exact float bits.</summary>
    internal static void RunNative(string repository) {
        var result = new XboxShaderToolchainCompiler().Compile(repository,
            Path.Combine(repository, "tests/shaders/literal-colour.hlsl"), "VSMain", true);
        byte[] bytes = result.Binary;
        int offset = checked(128 + (int)BitConverter.ToUInt32(bytes, 12) * 4 + (int)BitConverter.ToUInt32(bytes, 120) * 72);
        if (BitConverter.ToUInt32(bytes, 4) != 6 || BitConverter.ToUInt32(bytes, 124) != 5 || bytes.Length != offset + 400 ||
            BitConverter.ToUInt32(bytes, offset) != 3 || BitConverter.ToUInt32(bytes, offset + 68) != 5)
            throw new Exception("Real Cg literal register was not published in the artifact: " + result.JobRoot);
        float[] expected = [.25f, .5f, .75f, .875f];
        for (int index = 0; index < 4; index++)
            if (BitConverter.ToSingle(bytes, offset + 4 + index * 4) != expected[index])
                throw new Exception("Real Cg literal component changed during serialization.");
        Console.WriteLine("Real Cg literal artifact retained register5 and all four exact values: " + result.JobRoot);
        RunScalarNative(repository);
    }
    /// <summary>Compiles a real scalar Cg row, verifies native payload bits and executes the emitted homogeneous-position instructions.</summary>
    private static void RunScalarNative(string repository) {
        var result = new XboxShaderToolchainCompiler().Compile(repository,
            Path.Combine(repository, "tests/shaders/literal-scalar.hlsl"), "VSMain", true);
        var literal = result.VertexLiterals.Single();
        if (!literal.Values.SequenceEqual(new[] { 1f, 0f, 0f, 0f }))
            throw new Exception("Actual scalar Cg row has unexpected values.");
        int offset = checked(128 + (int)BitConverter.ToUInt32(result.Binary, 12) * 4 + (int)BitConverter.ToUInt32(result.Binary, 120) * 72);
        if (BitConverter.ToUInt32(result.Binary, offset) != 3 ||
            BitConverter.ToUInt32(result.Binary, offset + 68) != literal.Register)
            throw new Exception("Scalar literal did not survive native artifact publication.");
        for (int lane = 0; lane < 4; lane++)
            if (BitConverter.ToSingle(result.Binary, offset + 4 + lane * 4) != literal.Values[lane])
                throw new Exception("Scalar literal bits changed during native serialization.");
        Vp20ReferenceInterpreter machine = new();
        for (int register = 0; register < 96; register++) machine.Set("c[" + register + "]", 0, 0, 0, 0);
        foreach (var binding in result.VertexConstants.Where(value => value.Name == "TransformBuffer")) {
            float[] row = new float[4];
            row[binding.Row] = 1;
            machine.Set("c[" + binding.Register + "]", row);
        }
        machine.Set("c[94]", 1, 1, 1, 0);
        machine.Set("c[95]", 0, 0, 0, 0);
        machine.Set("c[" + literal.Register + "]", literal.Values.ToArray());
        machine.Set("v[0]", 2, 3, 4, 0);
        machine.Execute(File.ReadAllText(Path.Combine(result.JobRoot, "shader.asm")));
        if (!machine.Get("o[HPOS]").SequenceEqual(new[] { 2f, 3f, 4f, 1f }))
            throw new Exception("Compiled scalar literal changed homogeneous position W or XYZ.");
        Console.WriteLine("Real scalar Cg row survived native payload and homogeneous-position execution: " + result.JobRoot);
    }

    /// <summary>Uses the literal row observed in the pinned Cg output, plus malformed boundaries.</summary>
    internal static void Run() {
        const string uniforms = "#var float4 Transform : : c[0] : -1 : 1\n"
            + "#var float4 Xbox_ViewportScale : C94 : c[94] : -1 : 1\n"
            + "#var float4 Xbox_ViewportOffset : C95 : c[95] : -1 : 1\n";
        IReadOnlyList<XboxVertexConstantBinding> bindings = XboxVertexConstantBinding.Read(uniforms);
        var values = XboxVertexLiteralConstant.Read("#const c[5] = 0.25 0.5 0.75 0.875\n", bindings);
        if (values.Count != 1 || values[0].Register != 5 ||
            !values[0].Values.SequenceEqual(new[] { .25f, .5f, .75f, .875f }))
            throw new Exception("Cg literal values were lost.");
        // Actual Cg vp20 output for float4(input.position, 1) declares only x.
        var scalar = XboxVertexLiteralConstant.Read("#const c[5] = 1\nMOV R1.w, c[5].x;\n", bindings);
        if (!scalar.Single().Values.SequenceEqual(new[] { 1f, 0f, 0f, 0f }))
            throw new Exception("Used scalar component was not retained in the physical float4 row.");
        var pair = XboxVertexLiteralConstant.Read("#const c[5] = 1 2\nMOV R1.xy, c[5].xy;\n", bindings);
        if (!pair.Single().Values.SequenceEqual(new[] { 1f, 2f, 0f, 0f }))
            throw new Exception("Explicit short-vector components changed.");
        foreach (string invalid in new[] {
            "#const c[0] = 1 2 3 4", "#const c[93] = 1 2 3 4", "#const c[96] = 1 2 3 4",
            "#const c[5] = 1 2 3", "#const c[5] = 1 2 3 4 5", "#const c[5] = NaN 2 3 4",
            "#const c[5] = 1e999 2 3 4", "#const c[5] = 1 2 3 4\n#const c[5] = 5 6 7 8",
            "#const c[bad] = 1 2 3 4",
            "#const c[5] = 1\nMOV R0, c[5];",
            "#const c[5] = 1\nMOV R0, c[5].y;",
            "#const c[5] = 1\nMOV R0, c[5].x;\nMOV R1, c[5].w;",
            "#const c[5] = 1\nMOV R0, c[5].x;\nMOV R1, c[A0.x];",
            "#const c[5] = 1\nMOV R0, c[5].x;\nMOV R1, c[5].bad;"
        }) {
            try { XboxVertexLiteralConstant.Read(invalid, bindings); }
            catch (InvalidOperationException error) when (error.Message.Contains("XBOX_SHADER_LITERAL")) { continue; }
            throw new Exception("Invalid Cg literal assignment was accepted: " + invalid);
        }
        Console.WriteLine("Cg literal constants preserve finite values and reject reserved/colliding registers.");
    }
}
