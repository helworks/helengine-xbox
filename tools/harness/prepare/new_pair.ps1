# Create the private project pair and compile only the managed Xbox builder.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..\..").Path
$lease = (Resolve-Path -LiteralPath $env:HELWORKS_SWEET_TEMP).Path
if ((Split-Path -Parent $lease) -ne 'C:\sweet-temp' -or
    ((Get-Item -LiteralPath $lease).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'Supply the verified Sweet Storage lease.'
}
$env:TEMP=$env:TMP=$env:TMPDIR=$env:DOTNET_CLI_HOME=$lease
$env:NUGET_PACKAGES="$HOME\.nuget\packages"
$env:DOTNET_CLI_TELEMETRY_OPTOUT='1'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE='false'
$env:DOTNET_PROCESSOR_COUNT='4'
$env:MSBUILDDISABLENODEREUSE='1'
$env:DOTNET_CLI_USE_MSBUILD_SERVER='0'
$env:PYTHONDONTWRITEBYTECODE='1'
$project = python -B "$root\..\helengine-ps1\tools\harness\ps1-code\menu-route\prepare.py"
if ($LASTEXITCODE) { throw 'Demo Disc pair preparation failed' }
dotnet build "$root\builder\helengine.xbox.builder.csproj" --artifacts-path "$lease\managed" -m:3 -p:UseSharedCompilation=false -p:NuGetAudit=false --source $env:NUGET_PACKAGES -v:q *> "$lease\build-managed.log"
if ($LASTEXITCODE) { throw 'Xbox managed builder failed' }
Write-Output $project
