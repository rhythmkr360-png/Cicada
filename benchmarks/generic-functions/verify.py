#!/usr/bin/env python3
"""Reproduce generic-function source/packed/native equivalence and historical controls."""
import argparse
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PARENT='e82739b2e0057bafec40948a5a6eb8bd3cfdbd6d'
FRONTEND='1415b8347365422b0b00bde8f8fbfe8bc4ed7f19a3a048d4b55ba21d1ee3763c'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    args=p.parse_args()
    sys.path.insert(0,str(ROOT))
    import niral as nr
    common=runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))
    cmd,run,sha=common['command'],common['run'],common['sha']
    sample=ROOT/'examples/generic-search.nr'
    source=sample.read_text()
    generic=nr.load(sample,ownership='checked')[0]
    hand=ROOT/'benchmarks/generic-functions/concrete.nr'
    plain=nr.load(hand,ownership='checked')[0]
    def no_trivia(s):
        return ''.join(t.val for t in nr.Parser(s).ts[:-1]).encode()
    start,end=generic[0].span
    authored=len(no_trivia(source[start:end]))
    concrete=len(no_trivia(hand.read_text()))
    if nr.pack(generic[:2])!=nr.pack(plain):raise ValueError('expanded binary differs')
    out=args.output.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);hist=d/'old.json'
        common['verify'](args.baseline,hist,PARENT,FRONTEND)
        receipt=json.loads(hist.read_bytes())
        exe=d/'search';manual=d/'plain.nr';nb=d/'packed.nb'
        manual.write_text(hand.read_text()+'\n'+nr.fmtfn(generic[-1]))
        cmd(ROOT,'pack',sample,'--ownership','checked','-o',nb)
        sample_outputs=[1,3,5,0,1,4];images={}
        for opt in ('0','1','2','3','s'):
            identical=[]
            for tree,path in ((ROOT,sample),(ROOT,nb),(args.baseline,manual)):
                cmd(tree,'build',path,'--ownership','checked','-O'+opt,'-o',exe)
                identical.append(exe.read_bytes())
                if list(map(int,run(exe).splitlines()))!=sample_outputs: raise ValueError('wrong output')
            if not identical[0]==identical[1]==identical[2]:raise ValueError('different image')
            images['-O'+opt]={'sha256':sha(identical[0]),'bytes':len(identical[0])}
        receipt['generic_lower_bound']={
            'semantic_source_utf8_bytes_excluding_whitespace_and_comments':{'template':authored,'two_concrete_functions':concrete},
            'source_byte_reduction_percent':round(100*(concrete-authored)/concrete,2),
            'identical_packed_two_function_bytes':len(nr.pack(plain)),'generic_only_packed_sha256':sha(nr.pack(plain)),
            'direct_parent_handwritten_equals_current_template_and_current_packed':images,
            'printed_insertion_indices':sample_outputs}
        with tempfile.NamedTemporaryFile(dir=out.parent,delete=False) as sink:
            sink.write((json.dumps(receipt,indent=2)+'\n').encode());tmpname=sink.name
        try:os.replace(tmpname,out)
        finally:
            if os.path.exists(tmpname):os.unlink(tmpname)
        print(json.dumps(receipt['generic_lower_bound'],indent=2))


if __name__=='__main__':
    main()
