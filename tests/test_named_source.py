"""Named source resolution: stable numeric ASTs, scope, project linking and patching."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

import niral as nr

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'niral.py'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')

def checked(s,ownership='manual'):
    fs=nr.Parser(s).program()
    nr.Checker(fs).check(ownership)
    return fs

def cli(*args,code=0):
    p=subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,timeout=30)
    if p.returncode!=code:raise AssertionError((args,p.returncode,p.stdout,p.stderr))
    return p


class NamedFrontend(unittest.TestCase):
    def test_opt_in_and_packed_identity(self):
        named=':names\n@1:add(a:i,b:i)i=a+b @0()i{val:=add(2,3);val+=4;!val;^0;}'
        old='@1(ii)i=$0+$1 @0()i{$0:=@1(2,3);$0=$0+4;!$0;^0;}'
        f=checked(named);plain=checked(old)
        self.assertEqual(nr.pack(f),nr.pack(plain))
        self.assertEqual(nr.make_index(f)[1]['named']['alias'],'add')
        unpacked=nr.parse_bytes(nr.pack(f))[0]
        self.assertTrue(all(not x.named for x in unpacked))
        self.assertEqual(nr.pack(checked('@1(ii)i=$0+$1')).hex(),'4e524c0101011105114041')
        self.assertEqual(nr.pack(checked('# :names only a comment\n@1(ii)i=$0+$1')).hex(),'4e524c0101011105114041')
        with self.assertRaises(nr.Error):checked('@1:add(a:i)i=a')

    def test_forward_recursion_and_scoped_generic_calls(self):
        s=':names\n@<i:31,d:32,b:33>:box(v:t)a{out:=a(1);out[0]=identity.t(v);^out;} '+          '@<i:21,d:22,b:23>:identity(v:t)t=v '+          '@8:fib(n:i)i{?n<2{^n;}^fib(n-1)+fib(n-2);} '+          '@0()i{out:=box.b(T);!out[0];f(out);!fib(8);^0;}'
        fs=checked(s,'checked');idx=nr.make_index(fs)
        self.assertEqual([idx[i]['calls'] for i in (31,32,33)],[[21],[22],[23]])
        self.assertEqual(idx[8]['calls'],[8]);self.assertEqual(idx[0]['calls'],[8,33])
        self.assertEqual(nr.pack(fs),nr.pack(checked('\n'.join(nr.fmtfn(f) for f in fs),'checked')))

    def test_scope_no_shadow_and_nonleaking_locals(self):
        fs=checked(':names @1:choose(flag:b)i{?flag{x:=4;^x;}:{x:=5;^x;}}')
        self.assertIn('$1:=4',nr.fmtfn(fs[0]));self.assertIn('$2:=5',nr.fmtfn(fs[0]))
        bad=[(':names @1(n:i)i{n:=2;^n;}','already declared'),
             (':names @1()i{?T{v:=2;}^v;}','unknown local name v'),
             (':names @1()i{v:=v+1;^v;}','unknown local name v'),
             (':names @1(v:i,v:i)i=v','already declared'),
             (':names @1()i{z=7;^z;}','unknown local name z'),
             (':names @1()i{z+=1;^0;}','unknown local name z'),
             (':names @1(v:i)i=$0','numeric slots')]
        for source,why in bad:
            with self.subTest(source=source),self.assertRaisesRegex(nr.Error,why):checked(source)

    def test_alias_errors_and_family_selector(self):
        cases=[
            (':names @1:foo(v:i)i=v @2:foo(v:i)i=v','duplicate function alias'),
            (':names @1:l(v:i)i=v','reserved function alias'),
            (':names @1:x12(v:i)i=v','reserved function alias'),
            (':names @1(v:i)i=other(v)','unknown function alias'),
            (':names @<i:1,d:2>:foo(v:t)t=v @3(v:i)i=foo(v)','needs a concrete'),
            (':names @<i:1,d:2>:foo(v:t)t=v @3(v:i)i=foo.b(v)','not a declared'),
            (':names @1:foo(v:i)i=v @2(v:i)i=foo.i(v)','not a declared'),
            (':names @<i:1,d:2>:foo(v:t)t=v @3(v:i)i=foo.t(v)','family selector'),
            (':names @1:foo(v:i)i=v @2(v:d)i=foo(v)','type mismatch'),
            (':names @<i:1,b:2>:foo(v:t)t=v @<i:3,d:4>:bar(v:t)t=foo.t(v)','not a declared'),
            (':names @1:foo(v:i)i=v @1:bar(v:i)i=v','duplicate ID'),
        ]
        for source,why in cases:
            with self.subTest(source=source),self.assertRaisesRegex(nr.Error,why):checked(source)

    def test_records_runtime_and_borrow_rules_not_bypassed(self):
        s=':names @1:value(record:r(id))d=record[1] @0()i{rval:=r(id)(4,2.5);!value(rval);f(rval);^x10();}'
        old='@1(r(id))d=$0[1] @0()i{$0:=r(id)(4,2.5);!@1($0);f($0);^x10();}'
        self.assertEqual(nr.pack(checked(s,'checked')),nr.pack(checked(old,'checked')))
        with self.assertRaisesRegex(nr.Error,'borrowed parameter'):
            checked(':names @1:drop(v:I)i{f(v);^0;}','checked')
        with self.assertRaisesRegex(nr.Error,'type mismatch'):
            checked(':names @1(v:i)i{v+=2.5;^v;}')
        with self.assertRaises(nr.Error):checked(':names @1(v:I)i{v[0]+=2;^0;}')

    @unittest.skipUnless(HOST,'native Linux x86-64')
    def test_compound_assign_single_rhs_evaluation(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'a.nr'
            p.write_text(':names @1:tick()i{!9;^2;} @0()i{x:=1;x+=tick();x*=3;x-=1;x/=2;x%=3;!x;^0;}')
            for flags in (('-O0',),('-O3',)):
                self.assertEqual(cli('run',p,*flags).stdout,b'9\n1\n')


class NamedTools(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)

    def test_named_index_and_full_shared_patch(self):
        p=self.d/'main.nr'
        template='@<i:1,d:2>:identity(v:t)t=v'
        p.write_text(':names\n'+template+'\n&3=identity.i(7)==7\n&4=identity.d(2.5)==2.5\n')
        row=json.loads(cli('inspect',p,'identity.d').stdout)[0]
        self.assertEqual(row['id'],2);self.assertEqual(row['named']['alias'],'identity.d')
        report=json.loads(cli('edit-context',p,'identity.i').stdout)
        self.assertEqual(report['named']['definition'],template)
        self.assertEqual(report['generic']['affected_tests'],[3,4])
        q=json.loads(cli('index',p,'--query','identity').stdout)
        self.assertEqual({v['id'] for v in q['symbols']},{1,2})
        old=p.read_bytes();digest=report['named']['source_sha256']
        for args in (('--expr','v'),('--definition',template.replace('identity','other')),
                     ('--definition',template+' @99()i=0'),
                     ('--definition',template.replace('i:1,d:2','d:2,i:1')),
                     ('--definition',template+'%v'),
                     ('--expect','stale','--definition',template)):
            cli('patch',p,'identity.d',*args,code=2)
            self.assertEqual(p.read_bytes(),old)
        new=template+'+t(0)'
        result=json.loads(cli('patch',p,'identity.d','--definition',new,'--expect',digest).stdout)
        self.assertEqual(result['ids'],[1,2])
        self.assertEqual(p.read_bytes(),old.replace(template.encode(),new.encode()))
        if HOST:self.assertIn(b'2/2 passed',cli('test',p).stdout)

    def test_project_qualified_alias_and_numeric_imports(self):
        lib=self.d/'lib.nr';main=self.d/'app.nr';manifest=self.d/'p.nproj'
        lib.write_text(':names\n@1:doubleValue(v:i)i=v+v\n')
        main.write_text(':names\n@0()i{!@9(3);^0;}\n')
        manifest.write_text(json.dumps({'format':1,'modules':{
            'lib':{'id':3,'file':'lib.nr','exports':{'twice':1}},
            'app':{'id':0,'file':'app.nr','imports':{'9':'lib.twice'}}}}))
        info=json.loads(cli('edit-context',manifest,'lib.doubleValue').stdout)
        self.assertIn('@1:doubleValue',info['origin']['named_source'])
        before=main.read_bytes()
        row=json.loads(cli('patch',manifest,'lib.doubleValue','--expect',info['named']['source_sha256'],
                           '--definition','@1:doubleValue(v:i)i=v*2').stdout)
        self.assertEqual(row['ids'],[(3<<16)+1]);self.assertEqual(main.read_bytes(),before)
        if HOST:self.assertEqual(cli('run',manifest).stdout,b'6\n')
        main.write_text(':names @0()i=doubleValue(3)')
        self.assertIn(b'unknown function alias',cli('check',manifest,code=2).stderr)

    def test_library_alias_ambiguity_and_source_origin(self):
        p=self.d/'main.nr';a=self.d/'a.nr';b=self.d/'b.nr'
        p.write_text('@0()i=0');a.write_text(':names @1:foo(v:i)i=v');b.write_text(':names @2:foo(v:i)i=v')
        report=json.loads(cli('edit-context',p,'foo','--lib',a).stdout)
        self.assertEqual(report['named']['definition'],'@1:foo(v:i)i=v')
        self.assertIn(b'ambiguous source alias',cli('inspect',p,'foo','--lib',a,'--lib',b,code=2).stderr)
