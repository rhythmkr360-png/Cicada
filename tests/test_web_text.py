"""Cicada source packages, exact text contracts, cross-target and immutable outputs."""
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'cicada.py'
NATIVE=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
WRAPPERS='''
@8:atScalar(a:I,lo,hi)i=text.scalar(a,lo,hi)
@9:scalarCount(a:I,lo,hi)i=text.scalars(a,lo,hi)
@5:fixedValue(a:I,lo,hi,p)i=text.fixed(a,lo,hi,p)
@6:records(a:I,o:I,p,min,max,cap)i=text.fixedLines(a,o,p,min,max,cap)
@7:copyBytes(a:I,lo,hi,o:I,at)i=text.copy(a,lo,hi,o,at)
'''

class WebText(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        shutil.copytree(ROOT/'packages/text', self.d/'text')
        self.app=self.d/'app.cicada';self.app.write_bytes((ROOT/'packages/apps/text-inspect.cicada').read_bytes())
        self.proj=self.d/'app.nproj';self.proj.write_bytes((ROOT/'packages/text-inspect.nproj').read_bytes().replace(b'apps/text-inspect.cicada',b'app.cicada'))
        self.out=self.d/'out.wasm';self.cli('lock',self.proj,'--ownership','checked')
    def cli(self,*args,ok=True):
        q=subprocess.run([sys.executable,CLI,*args],capture_output=True,timeout=55)
        self.assertEqual(q.returncode,0 if ok else 2,(q.stdout,q.stderr));return q
    def wasm(self,*flags,ok=True,out=None):
        return self.cli('wasm',self.proj,'--web-compact',*flags,'-o',out or self.out,ok=ok)
    def test_project_lock_visibility_immutability_and_subset(self):
        self.out.write_bytes(b'keep')
        for flags in [(),('--export','scalar'),('--export','text.scalars'),('--export','@'+str((16125<<16)|4)),('--ui-prelude','--web-ui','--export','longestLine')]:
            self.wasm(*flags,ok=False);self.assertEqual(self.out.read_bytes(),b'keep')
        for f in [self.proj,self.proj.with_suffix('.nlock'),self.app,self.d/'text/text.cicada',self.d/'text/text.nmod',self.d/'text/text.npkg']:
            before=f.read_bytes();self.wasm('--export','longestLine',out=f,ok=False);self.assertEqual(f.read_bytes(),before)
        alias=self.d/'output-link';alias.symlink_to(self.app);before=self.app.read_bytes()
        self.wasm('--export','longestLine',out=alias,ok=False);self.assertEqual(self.app.read_bytes(),before)
        lock=self.proj.with_suffix('.nlock');locked=lock.read_bytes()
        for mode in ('symlink','hardlink'):
            lock.unlink()
            if mode=='symlink':lock.symlink_to(self.app)
            else:os.link(self.app,lock)
            self.cli('lock',self.proj,'--target','wasm',ok=False)
            self.assertEqual(self.app.read_bytes(),before)
            lock.unlink();lock.write_bytes(locked)
        pkg=self.d/'text/text.cicada';original=pkg.read_bytes();pkg.write_bytes(original+b'\n')
        self.wasm('--export','longestLine',ok=False);self.assertEqual(self.out.read_bytes(),b'keep')
        self.cli('lock',self.proj,'--target','wasm');self.wasm('--export','longestLine')
        obj=json.loads(self.proj.read_bytes());obj['modules']['leak']={'id':1,'file':'unused.cicada'}
        self.proj.write_text(json.dumps(obj));(self.d/'unused.cicada').write_text(':names @1:hidden()i=extern("libm.so.6","cos")')
        # Unreachable disallowed imports do not evade whole-project checks.
        self.out.write_bytes(b'keep');self.wasm('--export','longestLine',ok=False);self.assertEqual(self.out.read_bytes(),b'keep')
    def test_ui_lock_does_not_grant_imports_or_modify_other_inputs(self):
        ui=self.d/'ui.cicada';ui.write_text(':names @1:num(id:i)d=extern("cicada.ui","get_number")')
        obj=json.loads(self.proj.read_bytes());obj['modules']['ui']={'id':2,'file':'ui.cicada','exports':{'num':1}}
        self.proj.write_text(json.dumps(obj));self.app.write_text(':names :use ui; @1:init()i=i(ui.num(1)) @2:event(id,k)i=0')
        self.cli('lock',self.proj,'--target','wasm');self.cli('lock',self.proj,ok=False)
        self.wasm('--export','init',ok=False)
        self.cli('wasm',self.proj,'--web-ui','--web-arrays','--export','init','--export','event','-o',self.out,ok=False)
        self.wasm('--web-ui','--export','init','--export','event',ok=False) # compact UI needs at least one array
        # Package contains borrowed arrays: target must be permitted explicitly.
        self.app.write_text(':names :use ui; @1:init(a:I)i=i(ui.num(1)) @2:event(id,k,a:I)i=0')
        self.wasm('--web-ui','--export','init','--export','event')
        before=self.proj.with_suffix('.nlock').read_bytes()
        ui.write_text(ui.read_text().replace('get_number','unknown'))
        self.cli('lock',self.proj,'--target','wasm',ok=False)
        legacy=subprocess.run([sys.executable,ROOT/'niral.py','lock',self.proj,'--target','wasm'],capture_output=True,timeout=30)
        self.assertEqual(legacy.returncode,2,legacy.stderr);self.assertNotIn(b'Traceback',legacy.stderr)
        self.assertEqual(self.proj.with_suffix('.nlock').read_bytes(),before)
    @unittest.skipUnless(shutil.which('node'),'Node required')
    def test_real_wasm_utf8_fixed_point_and_plain_text(self):
        self.app.write_text(self.app.read_text()+WRAPPERS)
        names=('longestLine','plainOutline','atScalar','scalarCount','fixedValue','records','copyBytes')
        flags=[flag for name in names for flag in ('--export',name)]
        for mode in [(),('--web-opt-ranges','--web-layout','plainOutline=u8,u8','--web-layout','fixedValue=u8')]:
            self.wasm(*flags,*mode)
            subprocess.run(['node',ROOT/'tests/text_bytes_check.mjs',self.out],check=True,timeout=25)
    @unittest.skipUnless(shutil.which('node'),'Node required')
    def test_only_used_wasm_imports_and_root_exports(self):
        self.cli('wasm',ROOT/'web-frame-budget.nproj','--web-ui','--web-compact','--export','init','--export','event','-o',self.out)
        script="const m=new WebAssembly.Module(require('fs').readFileSync(process.argv[1]));console.log(JSON.stringify([WebAssembly.Module.exports(m).map(x=>x.name),WebAssembly.Module.imports(m).map(x=>x.module+'.'+x.name)]))"
        exp,imp=json.loads(subprocess.check_output(['node','-e',script,self.out]))
        self.assertEqual(set(exp),{'init','event','cicada.memory'});self.assertIn('cicada.ui.get_number',imp)
        self.assertNotIn('cicada.ui.state_b',imp);self.assertTrue(all(x.startswith('cicada.ui.') for x in imp))
    def test_checked_copy_rejects_an_aliased_array(self):
        self.app.write_text(':names :use text; @1:test(a:I)i=text.copy(a,0,3,a,1)')
        self.assertIn(b'overlapping borrows',self.cli('check',self.proj,'--ownership','checked',ok=False).stderr)
        self.assertIn(b'overlapping borrows',self.wasm('--export','test',ok=False).stderr)

    @unittest.skipUnless(NATIVE,'native Linux x86-64 required')
    def test_native_exact_fixed_and_prefix_contract(self):
        cases=[('9223372036854775807',0,9223372036854775807),('9223372036854775808',0,-1),
               ('9.223372036854775807',18,9223372036854775807),('9.223372036854775808',18,-1),
               ('0.001',3,1),('16.667',3,16667),('1e3',3,-1),('１',3,-1)]
        src=self.app.read_text();calls=[];want=[]
        for ix,(s,places,v) in enumerate(cases):
            b=s.encode();fn='precision'+str(ix)
            src+=f'@{20+ix}:{fn}()i{{using a:=I({len(b)});'+''.join(f'a[{i}]={c};' for i,c in enumerate(b))+f'^text.fixed(a,0,l(a),{places});}}\n'
            calls.append('!'+fn+'();');want.append(v)
        b='\ufeff1.0\r\n2\n3'.encode()
        src+='@0()i{'+''.join(calls)+f'using a:=I({len(b)});using o:=I(3);'+''.join(f'a[{i}]={c};' for i,c in enumerate(b))
        src+='o[2]=91;!text.fixedLines(a,o,2,0,1000,2);for i in l(o){!o[i];}^0;}'
        self.app.write_text(src);want.extend([-2,100,200,91])
        for opt in ('-O0','-O3'):
            dst=self.d/('fixed'+opt)
            self.cli('build',self.proj,'--ownership','checked',opt,'-o',dst)
            self.assertEqual(list(map(int,subprocess.check_output([dst],timeout=10).splitlines())),want)

    @unittest.skipUnless(NATIVE,'native Linux x86-64 required')
    def test_native_o0_and_o3_on_same_outline_source_and_text_package(self):
        # Compare every byte, including unchanged tail on capacity/UTF-8 failures.
        cases=['\ufeff# Title\r\n\r\n> 字 — ₹50 🐍 e\u0301\r\nRoom #7, 2 * 3.\nLast line','\ufeff\ufeff# keep','# title\r','\n','',b'\xf4\x90\x80\x80']
        src=self.app.read_text()
        funcs=[];wanted=[]
        import re
        for ix,v in enumerate(cases):
            data=v.encode() if isinstance(v,str) else v
            cooked=None if isinstance(v,bytes) else re.sub(r'^(?:#{1,6} |> )','',v.removeprefix('\ufeff').replace('\r\n','\n').replace('\r','\n'),flags=re.M).encode()
            fn='case'+str(ix)
            decl=f'@{ix+20}:{fn}()i{{using a:=I({len(data)});using o:=I({len(data)+2});'
            decl+=''.join(f'a[{i}]={b};' for i,b in enumerate(data))
            decl+='for i in l(o){o[i]=91;}!longestLine(a);!plainOutline(a,o);for i in l(o){!o[i];}^0;}'
            src+=decl+'\n';funcs.append(fn)
            longest=-1 if isinstance(v,bytes) else max(map(len,re.split(r'\r\n|[\r\n]',v.removeprefix('\ufeff'))))
            wanted.extend([longest,len(cooked) if cooked is not None else -1,*list(cooked or b''),*([91]*(len(data)+2-len(cooked or b'')))])
        self.app.write_text(src+'@0()i{'+''.join(fn+'();' for fn in funcs)+'^0;}')
        for opt in ('-O0','-O3'):
            dst=self.d/('run'+opt)
            self.cli('build',self.proj,'--ownership','checked',opt,'-o',dst)
            got=subprocess.check_output([dst],timeout=10).decode().splitlines()
            self.assertEqual(list(map(int,got)),wanted)

if __name__=='__main__':unittest.main()
