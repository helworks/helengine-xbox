"""Run the official Windows build CLI on an isolated, routed A/B project."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

REPO = Path(__file__).resolve().parents[3]
BUILDS = REPO.parent/'builds'
PAIR = BUILDS/'helengine-xbox/xbox/harness/pair'
SCENES = 'DemoDiscMainMenu;harness-code'
SETTINGS = 'settings/platform.xbox.json'
MANAGED = PAIR.parent/'managed'
REPLAY = 'harness-replay'


def profile():
    """Keep 2D text for the menu and diagnostics with the standard native renderer."""
    data = json.loads((Path('C:/dev/helprojs/demodisc')/SETTINGS).read_bytes())
    data['graphics']['selectedGraphicsProfileId'] = 'xbox-standard'
    data['codegen']['selectedOptionValues']['codegen-forced-disabled-features'] = 'debug_overlay;shaders'
    data['codegen']['selectedOptionValues']['additional-preprocessor-symbols'] = 'HELENGINE_RUNTIME_NO_PAINTING'
    return json.dumps(data,indent=2).encode()



def lease():
    """Confine all intermediate CLI inputs and outputs to this agent's verified lease."""
    root = Path(os.environ['HELWORKS_SWEET_TEMP'])
    if root.parent != Path('C:/sweet-temp') or root.resolve(strict=True) != root:
        raise ValueError('expected verified Sweet Storage lease')
    return root


def run(root, variant):
    """Build a routed Demo Disc variant using the official Xbox builder and XISO packager."""
    base = lease()
    if root.resolve(strict=True).parent != base:
        raise ValueError('expected a project inside the private lease')
    prepared = json.loads((root/'prepared.json').read_bytes())
    if prepared['scenes'] != SCENES:
        raise ValueError('unexpected scene pair')
    work = root/variant
    if variant=='Replay' and not (work/'game').exists():
        import sys
        sys.path.insert(0,str(REPO.parent/'helengine-ps1/tools/harness/ps1-code/menu-route'))
        import prepare
        (work/'game').mkdir(parents=True)
        for key in sorted(prepare.sources.DIRECTORIES | {prepare.sources.PROJECT}):
            prepare.copy_tree(prepare.PROJECT/key, work/'game'/key)
    (work/'game'/SETTINGS).write_bytes(profile())
    scenes = REPLAY if variant=='Replay' else SCENES
    project = work/'game/project.heproj'
    version = json.loads(project.read_bytes())['requiredEngineVersion']
    registry = work/'registry'
    registry.mkdir(exist_ok=True)
    builder = base/'managed/bin/helengine.xbox.builder/debug/helengine.xbox.builder.dll'
    setting = dict(engineVersion=version, platformId='xbox', displayName='Original Xbox',
                   builderAssemblyPath=str(builder.resolve(strict=True)), playerSourceRootPath=str(REPO),
                   generatedCoreCppRootPath='', pluginManifestPath='')
    (registry/'platforms.json').write_text(json.dumps(dict(platforms=[setting])), encoding='utf8')
    cli = work/'cli'
    if not cli.exists():
        shutil.copytree(BUILDS/'helengine-ps1/ps1/cd/managed/bin/helengine.buildcli/debug', cli,
                        ignore=shutil.ignore_patterns('codegen'))
        shutil.copytree(BUILDS/'helengine-ps1/code-loop/managed/bin/helengine.buildcli/debug/codegen', cli/'codegen')
    env = dict(os.environ, TEMP=str(base), TMP=str(base), TMPDIR=str(base), DOTNET_CLI_HOME=str(base),
               HELENGINE_ENGINE_USER_SETTINGS_ROOT=str(registry),
               HELENGINE_SOURCE_ROOT=str(REPO.parent/'helengine'), HELENGINE_XBOX_REPOSITORY_ROOT=str(REPO),
               HELENGINE_XBOX_EXPERIMENTAL_SHADER_RUNTIME='0', HelEngineOmitPainting='true',
               HELENGINE_BUILD_WORKSPACE_ROOT=str(work/'workspace'),
               HELENGINE_BUILD_CACHE_ROOT=str(work/'cache'), HELENGINE_BUILD_CONFIGURATION='Debug',
               HELENGINE_BUILD_PROFILE='debug', MSBUILDDISABLENODEREUSE='1', DOTNET_CLI_USE_MSBUILD_SERVER='0',
               DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_PROCESSOR_COUNT='4', UseArtifactsOutput='true',
               UseSharedCompilation='false', ArtifactsPath=str(work/'artifacts'), NuGetAudit='false',
               RestoreSources=str(Path.home()/'.nuget/packages'), NUGET_PACKAGES=str(Path.home()/'.nuget/packages'),
               PYTHONDONTWRITEBYTECODE='1')
    command = ['dotnet', cli/'helengine.buildcli.dll', '--default-font-source', 'C:/Windows/Fonts/arial.ttf',
               '--project', project, '--scenes='+scenes, '--build', 'xbox', '--build-profile', 'debug',
               '--output', work/'output']
    log = work/'build.log'
    with log.open('wb') as stream:
        result = subprocess.run(command, env=env, cwd=REPO, stdout=stream, stderr=subprocess.STDOUT)
    if result.returncode:
        tail = log.read_text(errors='replace')[-2200:]
        if ("An error occurred trying to start process 'pwsh'" not in tail
                or '[build] Build Native Image 0/1' not in tail or shutil.which('pwsh')):
            raise RuntimeError(tail)
        print('Xbox content staged. pwsh unavailable. Build the XBE and XISO separately.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('variant', choices=['A','B','Replay'])
    args = parser.parse_args()
    run(args.root, args.variant)
