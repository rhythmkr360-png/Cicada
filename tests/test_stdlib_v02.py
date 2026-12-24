"""Project-authored imports, versioned generic std and independent boundary oracles."""
import itertools
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

import niral as nr
from niral_project import Project

ROOT=Path(__file__).resolve().parents[1]
MIN=-(1<<63)
MAX=(1<<63)-1
LINUX=sys.platform.startswith('linux') and __import__('platform').machine().lower() in ('amd64','x86_64')


class StdV02(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name)
        shutil.copytree(ROOT/'packages/std-v2',self.d/'std')
        self.app=self.d/'app.nr'
        self.project=self.d/'app.nproj'
        self.project.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.nr'}},
                'packages':{'std':{'path':'std/std.npkg','version':'0.2.0'}}}))
        self.app.write_text(':names\n:use seq;\n:use num;\n@0()i=0\n')
        self.cli('lock')

    def cli(self,cmd,*args,ok=True):
        p=subprocess.run([sys.executable,str(ROOT/'niral.py'),cmd,str(self.project),'--ownership','checked',*map(str,args)],
                         capture_output=True,timeout=45)
        self.assertEqual(p.returncode,0 if ok else 2,p.stderr.decode())
        return (p.stdout if ok else p.stderr).decode()

    def change(self,path,edit):
        p=self.d/path;obj=json.loads(p.read_bytes());edit(obj);p.write_text(json.dumps(obj))

    def program(self,body,prefix=':names\n:use seq;\n:use num;\n'):
        self.app.write_text(prefix+body+'\n')

    def test_source_import_graph_generics_and_named_patch(self):
        self.program('@<i:1,d:2>:find(a1:a,key:t)i=seq.first.t(a1,key)\n@0()i{v:=I(1);v[0]=2;!find.i(v,2);f(v);^0;}')
        p=Project(nr,self.project);fs=p.linked('checked')
        calls=nr.make_index(fs)
        self.assertEqual(calls[1]['calls'],[p.names['seq.first_i']])
        self.assertEqual(calls[2]['calls'],[p.names['seq.first_d']])
        row=json.loads(self.cli('inspect','app.find.i'))[0]
        self.assertEqual(row['origin']['source_import_ids'],{'seq.first.i':p.names['seq.first_i']})
        self.assertIn('seq.first.t',row['origin']['named_source'])
        old_lock=self.project.with_suffix('.nlock').read_bytes()
        self.cli('patch','app.find.i','--definition','@<i:1,d:2>:find(a1:a,key:t)i=seq.bound.t(a1,key,F)')
        self.assertEqual(old_lock,self.project.with_suffix('.nlock').read_bytes())
        p=Project(nr,self.project);calls=nr.make_index(p.linked('checked'))
        self.assertEqual(calls[1]['calls'],[p.names['seq.bound_i']])
        self.assertEqual(calls[2]['calls'],[p.names['seq.bound_d']])
        self.cli('pack','-o',self.d/'app.nb')
        self.assertEqual((self.d/'app.nb').read_bytes(),nr.pack(p.linked('checked')))

    def test_flat_source_cannot_authorize_modules(self):
        with self.assertRaisesRegex(nr.Error,'require an .nproj'):
            nr.Parser(':names\n:use seq;\n@0()i=0').program()
        self.program('@0()i=seq.bound.i(I(0),0,F)',prefix=':names\n')
        self.assertIn('family selector',self.cli('check',ok=False))

    def test_explicit_use_unknown_duplicate_or_alias_collision(self):
        for prefix,msg in [(':names\n:use nowhere;\n','unknown imported'),
                           (':names\n:use seq;\n:use seq;\n','duplicate :use'),
                           (':names\n:use app;\n','cycle')]:
            self.program('@0()i=0',prefix)
            self.assertIn(msg,self.cli('check',ok=False))
        self.program('@1:seq(v:i)i=v\n@0()i=0')
        self.assertIn('shadows :use',self.cli('check',ok=False))

    def test_reject_missing_private_and_wrong_type_specializations(self):
        for body,error in [
            ('@0()i=seq.unknown()', 'not a public export'),
            ('@0()i=seq.bound.b(B(0),T,F)', 'not a public export'),
            ('@0()i=seq.bound.d(I(0),0,F)', 'type mismatch'),
            ('@0()i=num.max.t(1,2)', 'family selector'),
        ]:
            self.program(body)
            self.assertIn(error,self.cli('check',ok=False))
        self.change('std/seq.nmod',lambda o:o['exports'].pop('bound_i'))
        self.program('@0()i=seq.bound.i(I(0),0,F)')
        self.assertIn('not a public export',self.cli('lock',ok=False))

    def test_dependency_lock_and_module_visibility_without_numeric_aliases(self):
        path=self.d/'std/seq.nr';raw=path.read_bytes()
        path.write_bytes(raw+b'\n# changes\n')
        self.assertIn('package lock mismatch',self.cli('check',ok=False))
        path.write_bytes(raw)
        path.write_text(path.read_text().replace(':names',':names\n:use app;',1))
        self.assertIn('dependency not declared',self.cli('lock',ok=False))
        path.write_bytes(raw)
        self.change('app.nproj',lambda o:o['modules']['app'].update(imports={'10':'num.max_i'}))
        self.program('@0()i=@10(4,seq.count.i(I(0),4))')
        self.assertIn('borrow requires a named array',self.cli('check',ok=False))
        self.program('@0()i{v:=I(0);result:=@10(4,seq.count.i(v,4));f(v);^result-4;}')
        self.cli('check')

    def test_source_import_write_borrow_checked(self):
        # Two parameters are aliases through imported writer calls transitively.
        self.program('@1(aa:I,bb:I)i{seq.fill.i(aa,0);^l(bb);}\n@0()i{v:=I(0);@1(v,v);f(v);^0;}')
        self.assertIn('overlapping borrows',self.cli('check',ok=False))
        self.program('@0()i{v:=I(2);out:=seq.copy.i(v);f(v);^0;}')
        self.assertIn('live',self.cli('check',ok=False))

    def test_v01_version_files_and_locks_preserved(self):
        for file in ('arrays.nr','arrays.nmod','numbers.nr','numbers.nmod'):
            self.assertEqual((ROOT/'packages/std'/file).read_bytes(),(ROOT/'packages/std-v2'/file).read_bytes())
        original=ROOT/'packages/report.nproj'
        fs=Project(nr,original).linked('checked')
        self.assertTrue(fs)
        self.assertEqual(Project(nr,original).packages.pins['std']['version'],'0.1.0')

    @unittest.skipUnless(LINUX,'Linux x64 native tests')
    def test_generic_slices_fills_min_max_and_sums_against_independent_reference(self):
        rng=random.Random(401);body=[];want=[]
        for ty in ('i','d','b'):
            for n in (0,1,5,11):
                values=[rng.randrange(-7,8) for _ in range(n)]
                start_values=[(MIN,MAX),(-3,-2),(0,n),(1,n+2),(n+1,n),(MAX,MAX)]
                init={'i':lambda x:str(x),'d':lambda x:repr(x/4),'b':lambda x:'T' if x%2 else 'F'}[ty]
                body+=['{',f'v:={ty.upper()}({n});']
                body += [f'v[{j}]={init(x)};' for j,x in enumerate(values)]
                for start,end in start_values:
                    body += ['{',f'out:=seq.slice.{ty}(v,{start},{end});!l(out);','j:=0;~j<l(out){!i(out[j]'+('*4.0' if ty=='d' else '')+');j+=1;}f(out);','}']
                    clipped=values[max(0,start):max(0,end)]
                    want += [len(clipped),*[x%2 if ty=='b' else x for x in clipped]]
                if ty!='b':
                    factor='*4.0' if ty=='d' else ''
                    body += [f'!i(seq.min.{ty}(v,{init(19)}){factor});!i(seq.max.{ty}(v,{init(19)}){factor});!i(seq.sum.{ty}(v){factor});']
                    want += [min(values,default=19),max(values,default=19),sum(values)]
                body += [f'out:=seq.copy.{ty}(v);seq.fill.{ty}(out,{init(3)});j:=0;~j<l(out){{!i(out[j]'+('*4.0' if ty=='d' else '')+');j+=1;}f(out);f(v);','}']
                want += [1 if ty=='b' else 3]*n
        self.program('@0()i{'+''.join(body)+'^0;}')
        self.assertEqual(list(map(int,self.cli('run').splitlines())),want)
        self.assertEqual(len(want),291)

    @unittest.skipUnless(LINUX,'Linux x64 native tests')
    def test_checked_add_and_ordered_sum_against_exact_python(self):
        values=[MIN,MIN+1,-2,-1,0,1,2,MAX-1,MAX]
        body=[];want=[]
        for x,y in itertools.product(values,repeat=2):
            total=x+y;ok=MIN<=total<=MAX
            body.append('{'+f'out:=num.checked_add({x},{y});!i(out[0]);!out[1];f(out);'+'}')
            want.extend([int(ok),total if ok else 0])
        cases=[[],[MIN,MAX],[MAX,1,-1],[MIN,-1,1],[MAX,-MAX,MAX],[-1,1,2]]
        rng=random.Random(303)
        cases += [[rng.choice(values) for _ in range(n)] for n in range(1,9) for _ in range(4)]
        for seq in cases:
            total=0;ok=True
            for v in seq:
                total+=v
                if not MIN<=total<=MAX:ok=False;break
            body.append('{'+f'v:=I({len(seq)});'+''.join(f'v[{j}]={v};' for j,v in enumerate(seq))+'out:=num.checked_sum(v);!i(out[0]);!out[1];f(out);f(v);}')
            want.extend([int(ok),total if ok else 0])
        self.program('@0()i{'+''.join(body)+'^0;}')
        self.assertEqual(list(map(int,self.cli('run').splitlines())),want)
        self.assertEqual(len(want),238)

    @unittest.skipUnless(LINUX,'Linux x64 native tests')
    def test_independent_application_native_and_embedded_source_library_tests(self):
        self.project=ROOT/'packages/sequence.nproj'
        self.assertEqual(self.cli('run'),'2\n1\n10\n6\n17\n')
        self.assertEqual(self.cli('test').splitlines()[-1],'13/13 passed')


if __name__=='__main__':unittest.main()
