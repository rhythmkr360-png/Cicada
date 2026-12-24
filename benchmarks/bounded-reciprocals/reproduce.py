#!/usr/bin/env python3
"""Reproduce the unchanged-source native audit from the public checkout alone."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

# Use the same independent oracle and paired harness as the retained
# historical verification. No previous checkout or pinned binary is needed.
from verify import HERE, ROOT, PHOTO_SHA, FORMER_AUDIT_SHA, oracle, lineout, sha, run, cli, time_pair


def native_evidence(d,source,expected,args=(),pixels=None):
    def check(exe):
        if pixels is not None:args[-1].unlink(missing_ok=True)
        if run(exe,*args)!=expected:raise ValueError(f'{exe.name}: unexpected output')
        if pixels is not None and args[-1].read_bytes()!=pixels:
            raise ValueError(f'{exe.name}: pixel mismatch')
    exes={k:d/k for k in ('parent','new')}
    wire=d/'input.nb';packed=d/'packed'
    cli(ROOT,'pack',source,'-o',wire)
    for name,flags in [('parent',('--no-bounded-reciprocals',)),('new',())]:
        cli(ROOT,'build',source,'-O3',*flags,'-o',exes[name]);check(exes[name])
        cli(ROOT,'build',wire,'-O3',*flags,'-o',packed);check(packed)
        if packed.read_bytes()!=exes[name].read_bytes():
            raise ValueError('source/packed executable mismatch')
    result={'source_sha256':sha(source.read_bytes()),'stdout':expected.decode().splitlines(),
            'stdout_sha256':sha(expected),'packed_sha256':sha(wire.read_bytes()),
            'executables':{name:{'sha256':sha(exe.read_bytes()),'bytes':exe.stat().st_size} for name,exe in exes.items()},
            'optimizer':json.loads(cli(ROOT,'opt-report',source,'-O3'))}
    return exes,result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',type=Path,default=Path('public-benchmark-results.json'))
    ap.add_argument('--runs',type=int,default=60)
    ap.add_argument('--cpus',type=int,nargs='+',help='allowed logical CPUs; by default choose the lowest allowed ID')
    ap.add_argument('--verify-only',action='store_true',help='build and check exact outputs; do not time')
    ap.add_argument('--rust',action='store_true',help='compile the included Rust comparison using installed rustc')
    ap.add_argument('--llmlang-compiler',type=Path,help='optional installed llm-clang executable; compile included LLMLang source')
    ap.add_argument('--photo',type=Path,help='optional exact historical NASA Blue Marble JPEG')
    ap.add_argument('--tokens',action='store_true',help='optionally count both public tokenizer vocabularies via tiktoken')
    o=ap.parse_args()
    if platform.system()!='Linux' or platform.machine().lower() not in ('x86_64','amd64'):
        ap.error('this end-to-end comparison requires Linux x86-64')
    if o.runs<1:ap.error('--runs must be positive')
    allowed=os.sched_getaffinity(0);cpus=o.cpus or [min(allowed)]
    if not set(cpus)<=allowed:ap.error(f'choose CPUs from {sorted(allowed)}')
    report={'scope':'Public same-source current compiler versus current compiler with bounded reciprocals disabled; optional independent comparator builds.',
            'baseline_label':'parent = current -O3 --no-bounded-reciprocals (not a separate previous checkout)',
            'host':platform.platform(),'compiler':cli(ROOT,'--version').decode().strip(),
            'verify_only':o.verify_only,'cpus':cpus,'runs':0 if o.verify_only else o.runs,
            'competitors':{}}
    with tempfile.TemporaryDirectory(prefix='cicada-audit-') as tmp:
        d=Path(tmp)
        fx=HERE/'fixed-audit.cicada';repeat=HERE/'repeated-audit.cicada'
        _,report['fixed']=native_evidence(d,fx,oracle(1))
        exes,report['repeated']=native_evidence(d,repeat,oracle(256))
        report['repeated']['matches_preserved_historical_ablation_hash']=report['repeated']['executables']['parent']['sha256']==FORMER_AUDIT_SHA
        if o.rust:
            rust=shutil.which('rustc')
            if not rust:ap.error('--rust requires installed rustc')
            dst=d/'rust';src=HERE/'repeated-audit.rs'
            run(rust,'-C','opt-level=3','-C','overflow-checks=off',src,'-o',dst)
            if run(dst)!=oracle(256):raise ValueError('Rust comparison output differs')
            exes['rust']=dst;report['competitors']['rust']={'version':run(rust,'--version').decode().strip(),
                'flags':'-C opt-level=3 -C overflow-checks=off','source_sha256':sha(src.read_bytes()),'binary_sha256':sha(dst.read_bytes())}
        if o.llmlang_compiler:
            compiler=o.llmlang_compiler.resolve()
            dst=d/'llmlang';src=HERE/'repeated-audit.llm'
            run(compiler,src,'-O3','-o',dst)
            if run(dst)!=oracle(256):raise ValueError('LLMLang comparison output differs')
            version=subprocess.run([compiler,'--version'],capture_output=True,text=True,timeout=20)
            exes['llmlang']=dst;report['competitors']['llmlang']={'version':(version.stdout or version.stderr).strip()[:400],
                'flags':'-O3','source_sha256':sha(src.read_bytes()),'binary_sha256':sha(dst.read_bytes()),'compiler_sha256':sha(compiler.read_bytes())}
        if not o.verify_only:report['repeated']['paired_timing']=time_pair(exes,oracle(256),cpus,o.runs)
        if o.photo:
            from PIL import Image
            if sha(o.photo.read_bytes())!=PHOTO_SHA:raise ValueError('NASA input differs from the preserved fixture hash')
            image=Image.open(o.photo).convert('L')
            if image.size!=(1024,574):raise ValueError('invalid fixture dimensions')
            values=image.tobytes()
            raw=d/'gray';mask=d/'mask';raw.write_bytes(values)
            pixels=bytes(255*(v>(((j//1024)%29*37+(j%1024)%37)*491%1073)*256//1073) for j,v in enumerate(values))
            expected=lineout([sum(pixels)])
            exes,report['dither']=native_evidence(d,HERE/'ordered-dither.cicada',expected,(raw,mask),pixels)
            report['dither'].update({'photo_sha256':PHOTO_SHA,'pixels_exact':len(pixels),'pixel_sha256':sha(pixels)})
            if not o.verify_only:report['dither']['paired_timing']=time_pair(exes,expected,cpus,o.runs,(raw,mask),pixels)
        if o.tokens:
            import tiktoken
            files=[fx,repeat,HERE/'repeated-audit.rs',HERE/'repeated-audit.llm',HERE/'ordered-dither.cicada']
            report['raw_source_tokens']={p.name:{v:len(tiktoken.get_encoding(v).encode(p.read_text()))
                for v in ('o200k_base','cl100k_base')} for p in files}
    o.output.write_text(json.dumps(report,indent=2)+'\n')
    print('Exact audit outputs checked; report:',o.output)

if __name__=='__main__':main()
