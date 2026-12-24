#!/usr/bin/env python3
"""Verify local modules against a flat program and the unchanged historical output corpus."""
import argparse
import json
from pathlib import Path
import runpy
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PARENT = '389b0743c09bb169f1320b1238f0a51a35040644'
FRONTEND = 'cdc56ec9fc72af1b4868a1303ccca52a0b8e83482855848f1f76a50c24e3e3ce'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    suite=runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))
    run,command,sha=suite['run'],suite['command'],suite['sha']
    old=a.baseline.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp); previous=d/'old.json'
        suite['verify'](old,previous,PARENT,FRONTEND)
        r=json.loads(previous.read_bytes())
        inputs=ROOT/'examples/air-monitor/report.nproj'
        flat=d/'flat.nr';nb=d/'flat.nb';ref=d/'reference.nb'
        command(ROOT,'unpack',inputs,'--ownership','checked','-o',flat)
        command(ROOT,'pack',inputs,'--ownership','checked','-o',nb)
        command(old,'pack',flat,'--ownership','checked','-o',ref)
        if ref.read_bytes()!=nb.read_bytes():raise ValueError('linked wire format changed')
        levels={}
        for opt in ('0','2','3','s'):
            images=[]
            for tree,source in ((ROOT,inputs),(old,flat),(old,nb)):
                elf=d/'app'
                command(tree,'build',source,'-O'+opt,'--ownership','checked','-o',elf)
                if run(elf)!=b'18\n11\n':raise ValueError('sensor report diverged')
                images.append(elf.read_bytes())
            if len(set(images))!=1:raise ValueError('linked/flat backend mismatch')
            levels['-O'+opt]={'bytes':len(images[0]),'sha256':sha(images[0])}
        if command(ROOT,'run',inputs,'--backend','c','--ownership','checked')!=b'18\n11\n':
            raise ValueError('C backend diverged')
        tests=command(ROOT,'test',inputs,'--ownership','checked').decode().splitlines()
        if tests[-1]!='4/4 passed':raise ValueError(tests)
        secondary=inputs.with_name('calibrate.nproj')
        for flags in ((),('--backend','c')):
            if command(ROOT,'run',secondary,'--ownership','checked',*flags)!=b'3\n':
                raise ValueError('second consumer diverged')
        r['local_project']={'source':'examples/air-monitor/report.nproj','expected_output':[18,11],
            'named_modules':4,'second_consumer':{'source':'examples/air-monitor/calibrate.nproj','expected_output':[3]},
            'native_per_opt':levels,'packed_bytes':nb.stat().st_size,
            'packed_sha256':sha(nb.read_bytes()),'c_output_matches':True,'embedded_tests':tests}
    a.output.write_text(json.dumps(r,indent=2)+'\n')


if __name__=='__main__':main()
