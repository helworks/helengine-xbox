"""Verify the Xbox scene pair, C# edit and exact Xbox CLI inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct

from retain import PAIR, REPO, SCENES, git, lease, sha, tree, prepare, require
from stage import SETTINGS, profile, MANAGED, REPLAY
from retain import check_manifest


def menu_route(blob):
    """Read the canonical little-endian menu payload embedded in the Xbox scene asset."""
    tag = prepare.string(b'DemoDisc.menu.MenuItemComponent, DemoDisc') + bytes(4)
    panels = {}
    for chunk in blob.split(tag)[1:]:
        size, = struct.unpack_from('<I', chunk)
        item = chunk[4:4+size]
        require(len(item) == size and item[:8] == b'\x02\x01  \x08\0\0\0', 'menu field layout')
        kind, = struct.unpack_from('<I', item, 8)
        values = []
        offset = 20
        for skip in (0, 0, 8):
            offset += skip
            length, = struct.unpack_from('<I', item, offset)
            offset += 4
            values.append(item[offset:offset+length].decode())
            offset += length
        require(offset == size, 'truncated menu item')
        name, panel, target = values
        panels.setdefault(panel, [name, kind, target])
    require(panels.get('main') == ['main-scenes', 1, 'scene-select'] and
            panels.get('scene-select') == ['scene-code-iteration', 2, 'harness-code']
            and prepare.string(b'Code Iteration') in blob, 'unexpected cooked route')
    return [panels['main'], panels['scene-select']]


def sources(root):
    """Recheck all source files while accounting for two known menu texture reimports."""
    record = json.loads((root/'prepared.json').read_bytes())
    after = prepare.sources.verify_sources(root/'A/game', root/'B/game')
    require(after['sources'] == record['pair']['sources'], 'Harness changed during staging')
    for variant in 'AB':
        tree, _, _ = prepare.sources._snapshot(root/variant/'game', variant)
        require((root/variant/'game'/SETTINGS).read_bytes()==profile(), 'wrong 2D codegen settings')
        tree[SETTINGS] = sha(prepare.PROJECT/SETTINGS)
        for stem in ('main_menu_background', 'helengine-logo'):
            name = f'assets/textures/menu/{stem}.png.hasset'
            tree[name] = sha(prepare.PROJECT/name)
        require(prepare.sources._tree_hash(tree) == record['pair']['treeSha256'][variant],
                'unexpected project edit')
        saved = PAIR/variant
        for name in (SETTINGS, prepare.MENU, prepare.RUNTIME, *prepare.sources.PINNED):
            require(sha(saved/name) == sha(root/variant/'game'/name), 'source evidence mismatch')
        require((saved/prepare.MENU).read_bytes() == prepare.route((prepare.PROJECT/prepare.MENU).read_bytes()),
                'unexpected menu route')
    replay = PAIR/'Replay'
    for name in ['assets/scenes/diagnostics/harness-replay.helen','assets/codebase/Harness/HarnessSceneComponent.cs',
                 'assets/codebase/Harness/HarnessState.cs']:
        require(sha(replay/name)==sha(prepare.PROJECT/name), 'unexpected direct Replay source change')
    return record['pair']


def validate_variant(variant):
    """Confirm both the intended scenario and the generated runtime scene catalog."""
    folder = PAIR/variant
    check_manifest(folder,variant)
    scene = REPLAY if variant=='Replay' else 'harness-code'
    expected = 4 if variant=='Replay' else 6
    blob = (folder/'assets/scenes/diagnostics'/(scene+'.helen')).read_bytes()
    key = prepare.string(b'Scenario')+struct.pack('<II',4,expected)
    require(blob.count(key)==1, 'unexpected Harness scenario')
    require((folder/'staged-content/cooked/scenes/diagnostics'/(scene+'.hasset')).is_file(), 'missing scenario')
    return expected


def retained_inputs():
    """Bind the cooked contents, generated C++ and profile to the input receipt."""
    variants = {}
    generated = {}
    for variant in ['A','B','Replay']:
        variants[variant] = dict(scenario=validate_variant(variant))
        for key in ['staged-content','generated-core','assets','settings']:
            files = tree(PAIR/variant/key)
            if key == 'generated-core':
                generated[variant] = files
            digest = sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
            variants[variant][key] = dict(files=len(files), sha256=digest)
    require(variants['A']['staged-content'] == variants['B']['staged-content'], 'different cooked trees')
    left, right = generated['A'], generated['B']
    require(left.keys() == right.keys(), 'different C++ trees')
    changed = sorted(n for n,h in left.items() if right[n] != h)
    header = 'HarnessSceneComponent.hpp'
    require(set(changed) - {'cpp-conversion-report.json', 'generated_windows_handoff.cmake'} == {header},
            'unexpected C++ changes')
    a, b = [(PAIR/v/'generated-core'/header).read_bytes() for v in 'AB']
    require(a.count(b'CodeGain = 3U;') == 1 and a.split(b'CodeGain = 3U;') == b.split(b'CodeGain = 5U;'),
            'wrong generated gameplay gain')
    route = menu_route((PAIR/'A/staged-content/cooked/scenes/demodiscmainmenu.hasset').read_bytes())
    require(variants['A']['settings']==variants['B']['settings']==variants['Replay']['settings'],'profile drift')
    options = (MANAGED/'options.txt').read_text().splitlines()
    require('codegen-use-exceptions=false' in options and
            'codegen-forced-disabled-features=debug_overlay;shaders' in options and
            any('HELENGINE_RUNTIME_NO_PAINTING' in line.split('=', 1)[1].split(';')
                for line in options if line.startswith('additional-preprocessor-symbols=')),
            'unexpected Xbox converter profile')
    require(all((PAIR/'Replay/generated-core'/name).read_bytes()==(PAIR/'A/generated-core'/name).read_bytes()
                for name in ['HarnessSceneComponent.cpp','HarnessSceneComponent.hpp','HarnessState.cpp','HarnessState.hpp']),
            'Replay must use unchanged A gameplay')
    return dict(variants=variants, generatedChanges=changed, route=route, profile=tree(MANAGED),
                omitPainting=True, renderer='xbox-standard', rendererPatch=sha(Path(__file__).with_name('render_text.py')),
                disabledFeatures=['debug_overlay','shaders'], replayStartup=REPLAY)


def verify(root):
    """Record the authoritative input hashes prior to independent native verification."""
    require(root.resolve(strict=True).parent == lease(), 'private project required')
    return dict(qualification=False, emulatorRun=False, scenes=SCENES.split(';'), startup='DemoDiscMainMenu',
                menu=['Rendering','Code Iteration'], sources=sources(root), **retained_inputs(),
                platform=git(REPO,'rev-parse','HEAD'), engine=git(REPO.parent/'helengine','rev-parse','HEAD'),
                demoDisc=git(prepare.PROJECT,'rev-parse','HEAD'),
                builder=sha(lease()/'managed/bin/helengine.xbox.builder/debug/helengine.xbox.builder.dll'),
                cli=sha(root/'A/cli/helengine.buildcli.dll'),
                converter=sha(root/'A/cli/codegen/cs2.cpp.dll'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, nargs='?', help='omit to recheck only the retained trees')
    args = parser.parse_args()
    result = verify(args.root) if args.root else retained_inputs()
    target = PAIR/'pair.json'
    if args.root is None:
        receipt = json.loads(target.read_bytes())
        require(all(receipt[key] == value for key, value in result.items()), 'receipt mismatch')
    else:
        with target.open('w', encoding='utf8') as stream:
            stream.write(json.dumps(result, indent=2, sort_keys=True)+'\n')
    print(json.dumps(result['variants']))
