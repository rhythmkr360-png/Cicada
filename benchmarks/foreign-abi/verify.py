#!/usr/bin/env python3
"""Recheck the ABI, legacy images, both shaders and bootstrap against the exact parent."""
import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PARENT = '8abbc937d6f564d5abbf7267fe040635461c5148'
FRONTEND = '9bf1526e849897b8524544c47c19201f672e53e30493119fd3d4dee07390a25e'
PERMIT = 'libm.so.6:hypot(dd)d'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path, help='checkout of the direct parent')
    parser.add_argument('--output', required=True, type=Path)
    a = parser.parse_args()
    if not shutil.which('cc'):
        parser.error('requires a C compiler for the independent ABI fixture (not for Niral builds)')
    sys.path.insert(0, str(ROOT))
    common = runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))
    command, run, sha = common['command'], common['run'], common['sha']
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        old = d/'historical.json'
        common['verify'](a.baseline, old, PARENT, FRONTEND)
        record = json.loads(old.read_bytes())
        tests = unittest.defaultTestLoader.discover(str(ROOT/'tests'), 'test_foreign_abi.py')
        tr = unittest.TextTestRunner(verbosity=1).run(tests)
        if not tr.wasSuccessful() or tr.skipped:
            raise RuntimeError('all ABI tests must run and pass (Linux x86-64/glibc, cc required)')
        sample = ROOT/'examples/foreign-hypot.nr'
        packed = d/'survey.nb'
        command(ROOT, 'pack', sample, '-o', packed)
        want = b'5\n13\n18\n'
        receipt = {'independent_abi_tests':tr.testsRun, 'skipped_abi_tests':len(tr.skipped),
                   'cc':run('cc','--version').decode().splitlines()[0],
                   'foreign_declaration':PERMIT,'packed_sha256':sha(packed.read_bytes()),
                   'output':want.decode().splitlines(),'native_text_and_packed':{}}
        for level in ('0','1','2','3','s'):
            exe = d/'survey'
            images = []
            for source in (sample, packed):
                command(ROOT, 'build', source, '-O'+level, '-o', exe, '--allow-ffi', PERMIT)
                images.append(exe.read_bytes())
                if run(exe) != want:
                    raise ValueError('system hypot result mismatch')
            if images[0] != images[1]:
                raise ValueError('source/packed executable mismatch')
            receipt['native_text_and_packed']['-O'+level] = {'bytes':len(images[0]), 'sha256':sha(images[0])}
        receipt['embedded_tests'] = command(ROOT, 'test', packed, '--allow-ffi', PERMIT).decode().splitlines()[-1]
        record['scalar_c_interop'] = receipt
        payload = (json.dumps(record,indent=2)+'\n').encode()
        # Publish only after the entire receipt has succeeded.
        out = a.output.resolve()
        with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as f:
            f.write(payload)
            tmpname=f.name
        try:
            os.replace(tmpname,out)
        finally:
            if os.path.exists(tmpname):os.unlink(tmpname)


if __name__ == '__main__':
    main()
