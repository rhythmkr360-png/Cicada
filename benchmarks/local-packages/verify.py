#!/usr/bin/env python3
"""Verify exact locks, two package consumers and no codegen drift on a pinned compiler."""
import argparse
import json
from pathlib import Path
import runpy
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PARENT = '8caa85bbbd97114c0ffe23660aba8e6d71193aed'
FRONTEND = 'aaef4ccc92504e94f49879a27c8ca7cb01eee9f6ecdbccafa0cafb53cc27087c'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baseline', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    old = args.baseline.resolve()
    suite = runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))
    run, command, sha = suite['run'], suite['command'], suite['sha']
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        historical = d/'historical.json'
        suite['verify'](old, historical, PARENT, FRONTEND)
        result = json.loads(historical.read_bytes())
        workspace = d/'relocated'
        shutil.copytree(ROOT/'packages', workspace)
        result['local_packages'] = {}
        for name, output in [('report', b'2\n3\n80\n91\n'), ('lookup', b'1\n3\n4\n-1\n')]:
            project = workspace/(name+'.nproj')
            lock = project.with_suffix('.nlock')
            raw = lock.read_bytes()
            lock.unlink()
            checked = ('--ownership', 'checked')
            command(ROOT, 'lock', project, *checked)
            if lock.read_bytes() != raw:
                raise ValueError(f'{name}: lock differs after relocation/regeneration')
            flat = d/'flat.nr'
            packed = d/'packed.nb'
            command(ROOT, 'unpack', project, *checked, '-o', flat)
            command(ROOT, 'pack', project, *checked, '-o', packed)
            old_nb = d/'old.nb'
            command(old, 'pack', flat, *checked, '-o', old_nb)
            if packed.read_bytes() != old_nb.read_bytes():
                raise ValueError(f'{name}: packed representation changed')
            images = {}
            for opt in ('0', '2', '3', 's'):
                exe = d/'consumer'
                artifacts = []
                for tree, src in ((ROOT,project),(old,flat),(old,packed)):
                    command(tree, 'build', src, *checked, '-O'+opt, '-o', exe)
                    artifacts.append(exe.read_bytes())
                    if run(exe) != output:
                        raise ValueError(f'{name}: native output mismatch, -O{opt}')
                if len(set(artifacts)) != 1:
                    raise ValueError(f'{name}: native code mismatch, -O{opt}')
                images['-O'+opt] = {'bytes':len(artifacts[0]), 'sha256':sha(artifacts[0])}
            if command(ROOT, 'run', project, *checked, '--backend', 'c') != output:
                raise ValueError(f'{name}: C output mismatch')
            embedded = command(ROOT, 'test', project, *checked).decode().splitlines()[-1]
            if embedded != '8/8 passed':
                raise ValueError(f'{name}: {embedded}')
            result['local_packages'][name] = {
                'output': output.decode().splitlines(),
                'relocated_regenerated_lock_sha256': sha(raw),
                'pinned_package_count': len(json.loads(raw)['packages']),
                'pinned_files': sum(len(p['files']) for p in json.loads(raw)['packages'].values()),
                'checked_native_per_opt': images,
                'checked_reference_c_matches': True,
                'embedded_tests': embedded,
                'flattened_packed_sha256': sha(packed.read_bytes()),
            }
        args.output.write_text(json.dumps(result, indent=2)+'\n')
        print('Two pinned libraries, two relocated native/C applications, four optimization levels; all exact.')


if __name__ == '__main__':
    main()
