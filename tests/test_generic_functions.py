"""One-source parametric function families: AST identity, runtime and editing contracts."""
import bisect
import hashlib
import json
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

import niral as nr

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'niral.py'
EX=ROOT/'examples/generic-search.nr'
REF=ROOT/'benchmarks/generic-functions/concrete.nr'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64')


def checked(text, mode='manual'):
    fs=nr.Parser(text).program()
    nr.Checker(fs).check(mode)
    return fs


def cli(*args, code=0):
    p=subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,timeout=40)
    if p.returncode!=code: raise AssertionError((args,p.returncode,p.stderr,p.stdout))
    return p


class Templates(unittest.TestCase):
    def test_handwritten_wire_identity_and_fresh_annotations(self):
        fs=checked(EX.read_text(),'checked')
        plain=checked(REF.read_text(),'checked')
        self.assertEqual(nr.pack(fs[:2]), nr.pack(plain))
        self.assertEqual([nr.sig(f) for f in fs[:2]], ['@21(Ii)i','@22(Dd)i'])
        decks=[list(nr.walk(f.body)) for f in fs[:2]]
        self.assertTrue(set(map(id,decks[0])).isdisjoint(map(id,decks[1])))
        self.assertEqual([next(x.typ for x in d if x.op=='element') for d in decks],['i','d'])
        back,_=nr.parse_bytes(nr.pack(fs));self.assertEqual(nr.pack(back),nr.pack(fs))
        self.assertTrue(all(not f.generic for f in back))
        self.assertEqual(nr.pack(checked('@1(ii)i=$0+$1')).hex(),'4e524c0101011105114041')

    def test_substitution_only_in_type_positions_and_self_calls(self):
        fs=checked('@<i:91,d:7,b:39>(ti)r(ti){$2:t=t($0);$3:a=a(1);$3[0]=$2;'
                   '?$1>0{f($3);^self($0,$1-1);}$4:=r(ti)($3[0],$1);f($3);^$4;}','checked')
        for f,t in zip(fs,'idb'):
            src=nr.fmtfn(f)
            self.assertEqual(f.ret,'r('+t+'i)')
            self.assertIn(':'+t.upper()+'='+t.upper()+'(1)',src)
            self.assertIn(f'@{f.id}($0,$1-1)',src)
            self.assertIn('r('+t+'i)(',src)
        st=checked('@<i:1,d:2>(t)i="t a r(ti) self(4) @"')
        self.assertEqual([f.body.a[0] for f in st],['t a r(ti) self(4) @']*2)

    def test_all_listed_variants_checked_even_without_callers(self):
        with self.assertRaisesRegex(nr.Error,r'@22 \(generic t=b\).*ordered comparison'):
            checked('@<i:21,b:22>(tt)b=$0<$1 @0()i=0')
        with self.assertRaisesRegex(nr.Error,r'@2 \(generic t=d\).*invalid operand'):
            checked('@<i:1,d:2>(tt)t=$0%$1')
        with self.assertRaisesRegex(nr.Error,'type mismatch'):
            checked('@<i:1,d:2>(t)t=$0 @0()i=@1(1.0)')
        with self.assertRaisesRegex(nr.Error,'unknown or non-callable'):
            checked('@<i:1,d:2>(t)t=$0 @0()i=@3(4)')

    def test_aliases_limits_scope_and_conflicts(self):
        bad=[('@<>(t)t=$0','element type'),('@<i:0>(t)t=$0','canonical'),
             ('@<d:01>(t)t=$0','canonical'),('@<i:2147483648>(t)t=$0','out of range'),
             ('@<D:1>(t)t=$0','element type'),('@<i:1,i:2>(t)t=$0','duplicate generic element'),
             ('@<i:1,b:1>(t)t=$0','duplicate generic alias'),
             ('@<i:1,d:2>(t)t=$0 &2=T','duplicate ID'),
             ('@<i:1>(t)t=$0 @<i:1>(t)t=$0','duplicate ID'),
             ('@1(t)t=$0','outside a template'),('@1(i)i=t($0)','outside a template'),
             ('@1(i)i=a(1)','outside a template'),('@1(i)i=self($0)','outside a generic'),
             ('@<i:1>(ii)i=$0+$1','signature must use'),
             ('@<i:1>(t)t=extern("libz.so.1","echo")','foreign declarations'),
             ('@<i:1>(t)t=$0 @2(t)i=0','outside a template')]
        for s,msg in bad:
            with self.subTest(s=s),self.assertRaisesRegex(nr.Error,msg):checked(s)
        self.assertEqual(checked('@<i:2147483647>(t)t=$0')[0].id,2147483647)

    def test_immutability_and_ownership_are_not_bypassed(self):
        for s in ('@<i:1,d:2>(a)a=$0','@<i:1,d:2>(a)i{f($0);^0;}'):
            checked(s)
            with self.assertRaisesRegex(nr.Error,'borrowed parameter'):checked(s,'checked')
        good='@<i:1,d:2>(ti)a{$2:a=a(1);$2[0]=$0;^$2;}'
        checked(good+' @0()i{$0:=@2(2.5,0);!$0[0];f($0);^0;}','checked')

    def test_scoped_recursive_calls_and_public_alias_order(self):
        a=checked('@<i:9,d:2>(ti)t{?$1>0{^self($0,$1-1);}^$0;}')
        b=checked('@<d:2,i:9>(ti)t{?$1>0{^self($0,$1-1);}^$0;}')
        self.assertEqual({f.id:nr.digest(f) for f in a},{f.id:nr.digest(f) for f in b})
        self.assertEqual([nr.make_index(a)[i]['calls'] for i in (9,2)],[[9],[2]])


class Editing(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        self.src=self.d/'lib.nr';self.template='@<i:21,d:22>(t)t=$0'
        self.src.write_text('# t and a\n'+self.template+'\n&30=@21(3)==3\n&31=@22(2.5)==2.5\n')

    def test_family_patch_rechecks_siblings_and_uses_group_digest(self):
        before=self.src.read_bytes()
        report=json.loads(cli('edit-context',self.src,'21').stdout)
        g=report['generic']
        self.assertEqual((g['ids'],g['affected_tests'],g['definition']),([21,22],[30,31],self.template))
        self.assertEqual(g['source_sha256'],hashlib.sha256(self.template.encode()).hexdigest())
        for options in [('--expr','$0'),('--definition','@21(i)i=$0'),
                        ('--definition','@<d:22,i:21>(t)t=$0'),
                        ('--expect',report['target_sha256'],'--definition',self.template),
                        ('--definition','@<i:21,d:22>(t)t=$0%$0')]:
            cli('patch',self.src,21,*options,code=2);self.assertEqual(self.src.read_bytes(),before)
        replacement='@<i:21,d:22>(t)t=$0+t(0)'
        out=json.loads(cli('patch',self.src,22,'--expect',g['source_sha256'],'--definition',replacement).stdout)
        self.assertEqual(out['ids'],[21,22]);self.assertEqual(self.src.read_bytes(),before.replace(self.template.encode(),replacement.encode()))
        self.assertEqual(json.loads(cli('edit-context',self.src,21).stdout)['generic']['source_sha256'],out['template_sha256'])
        self.assertIn(b'shared generic',cli('edit-context',self.src,22,'--tiny').stdout)

    def test_packed_edits_independent_and_library_context_from_correct_file(self):
        dst=self.d/'lib.nb';cli('pack',self.src,'-o',dst)
        before={f.id:nr.digest(f) for f in nr.load(dst)[0]}
        cli('patch',dst,21,'--expr','$0+1')
        after={f.id:nr.digest(f) for f in nr.load(dst)[0]}
        self.assertNotEqual(before[21],after[21]);self.assertEqual(before[22],after[22])
        caller=self.d/'app.nr';caller.write_text('@0()i=@21(0)')
        report=json.loads(cli('edit-context',caller,22,'--lib',self.src).stdout)
        self.assertEqual(report['generic']['definition'],self.template)

    def test_module_exports_linked_family_patch_and_private_ids(self):
        app=self.d/'app.nr';app.write_text('@0()i=@12(4) &2=@13(0.25)==0.25')
        path=self.d/'p.nproj'
        lib={'id':2,'file':'lib.nr','exports':{'integer':21,'real':22}}
        root={'id':0,'file':'app.nr','imports':{'12':'lib.integer','13':'lib.real'}}
        path.write_text(json.dumps({'format':1,'modules':{'root':root,'lib':lib}}))
        r=json.loads(cli('edit-context',path,'lib.real').stdout)
        base=2<<16
        self.assertEqual(r['generic']['ids'],[base+21,base+22]);self.assertEqual(r['generic']['affected_tests'],[2,base+30,base+31])
        self.assertEqual(r['generic']['definition'],self.template);self.assertEqual(r['origin']['file'],'lib.nr')
        old=app.read_bytes()
        result=json.loads(cli('patch',path,'lib.real','--definition',self.template+'+t(0)','--expect',r['generic']['source_sha256'],'--ownership','checked').stdout)
        self.assertEqual(result['ids'],[base+21,base+22]);self.assertEqual(app.read_bytes(),old)
        del lib['exports']['real'];path.write_text(json.dumps({'format':1,'modules':{'root':root,'lib':lib}}))
        self.assertIn(b'not a public export',cli('check',path,code=2).stderr)


@unittest.skipUnless(HOST,'native Linux x86-64')
class Executables(unittest.TestCase):
    def test_generated_machine_images_and_c_equal_separate_handwritten_functions(self):
        fs=checked(EX.read_text(),'checked')
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);concrete=d/'plain.nr';concrete.write_text(REF.read_text()+'\n'+nr.fmtfn(fs[-1]))
            nb=d/'packed.nb';cli('pack',EX,'--ownership','checked','-o',nb)
            for level in ('0','1','2','3','s'):
                images=[]
                for input_ in (EX,concrete,nb):
                    exe=d/'out';cli('build',input_,'--ownership','checked','-O'+level,'-o',exe)
                    images.append(exe.read_bytes())
                    self.assertEqual(subprocess.check_output([exe]),b'1\n3\n5\n0\n1\n4\n')
                self.assertEqual(images[0],images[1]);self.assertEqual(images[0],images[2])
            self.assertEqual(nr.Generator(fs).generate(),nr.Generator(nr.load(concrete)[0]).generate())
            if shutil.which('cc'):
                self.assertEqual(cli('run',EX,'--ownership','checked','--backend','c').stdout,b'1\n3\n5\n0\n1\n4\n')

    def test_independent_bisect_oracle_and_empty_inputs(self):
        rng=random.Random(381)
        # Duplicates, empty arrays, singletons and signed/exact fractional keys.
        cases=[]
        for typ,fid in [('i',21),('d',22)]:
            for size in (0,1,2,17,63):
                vals=sorted(rng.randrange(-7,9) for _ in range(size))
                conv=(lambda x:x) if typ=='i' else (lambda x:x/4.0)
                data=list(map(conv,vals)); keys=list(map(conv,range(-10,12)))
                prefix=f'$0:={typ.upper()}({size});'+''.join(f'$0[{j}]={v};' for j,v in enumerate(data))
                cases.append(('{'+prefix+''.join(f'!@{fid}($0,{k});' for k in keys)+'f($0);}',[bisect.bisect_left(data,k) for k in keys]))
        template=EX.read_text().split('@0()i')[0]
        with tempfile.TemporaryDirectory() as t:
            file=Path(t)/'queries.nr';file.write_text(template+'@0()i{'+''.join(s for s,_ in cases)+'^0;}')
            expected=[v for _,results in cases for v in results]
            for flags in [('-O0',),('-O3',)]+([('--backend','c')] if shutil.which('cc') else []):
                result=cli('run',file,'--ownership','checked',*flags)
                self.assertEqual(list(map(int,result.stdout.splitlines())),expected)
