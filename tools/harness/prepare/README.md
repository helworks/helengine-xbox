# Xbox Demo Disc inputs

Run from the Xbox repository on Windows. Set `HELWORKS_SWEET_TEMP` to an exclusive
Sweet Storage lease obtained via MCP and checked with `get_lease`. Use an empty
`builds/helengine-xbox/xbox/harness/{pair,managed}` destination on the first run.
The scripts use the sibling PS1 authored menu fixture and its published build CLI,
code generator and resident Roslyn worker, the engine checkout and the local
Demo Disc project. The Xbox builder is compiled from this checkout.

```powershell
$env:TEMP=$env:TMP=$env:TMPDIR=$env:DOTNET_CLI_HOME=$env:HELWORKS_SWEET_TEMP
$p='tools/harness/prepare'
$root = & "$p/new_pair.ps1"
foreach ($v in 'A','B','Replay') {
    python -B "$p/stage.py" $root $v
    if ($LASTEXITCODE) { throw "Failed staging $v" }
    python -B "$p/retain.py" $root $v
    if ($LASTEXITCODE) { throw "Failed retaining $v" }
}
$profile=(Resolve-Path "$root/A/cache/v2/*/b/xbox/Debug/debug").Path
python -B "$p/save_profile.py" $profile
python -B "$p/verify.py" $root
python -B "$p/verify.py"
python -B "$p/gameplay.py"
python -B "$p/test_gameplay.py"
python -B "$p/test_render_text.py"
```

A and B launch the reviewed menu route to Code Iteration. Their gameplay change is
`CodeGain` from 3 to 5. Replay launches the standalone scenario 4 using A gameplay
so menu input cannot contaminate button coverage. Each stage uses Xbox standard
graphics, keeps 2D text, disables shaders and debug overlay, and omits painting
because its recovery path requires exceptions. The profile is private to these
three project copies. A missing PowerShell 7 executable at native image launch
is tolerated only after Xbox content staging. Use the sibling iteration and disc
tools to compile and package. Raw stage logs are local and may include paths.

`pair/pair.json` records input identities only. Recheck with `verify.py` without
arguments. The isolated native worker applies `render_text.patch` to a copy of
the handwritten Xbox renderer in its source archive. This path uses the engine
glyph layout, Xbox sprite renderer and rounded texture cache for this 2D harness.
It assumes a single active renderer. Preserve the original generated files.
The hot worker validates both generated headers and runtime requirements on
each edit. Interface or feature changes require fresh staging.
