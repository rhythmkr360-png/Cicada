"""Exercise modules as a programmer/AI would, including two genuinely separate consumers."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

import niral as nr
from niral_project import Project, global_id

ROOT=Path(__file__).resolve().parents[1]
EXAMPLE=ROOT/'examples/air-monitor'
LINUX=platform.system()=='Linux' and platform.machine() in ('x86_64','AMD64')


class Modules(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d=Path(self.tmp.name)/'sources'
        shutil.copytree(EXAMPLE,self.d)
        self.project=self.d/'report.nproj'

    def json(self,p):return json.loads((self.d/p).read_bytes())
    def write(self,p,obj):
        (self.d/p).write_text(json.dumps(obj),encoding='utf-8')
    def loaded(self):return Project(nr,self.project)
    def check(self,mode='manual'):return self.loaded().linked(mode)
    def change(self,mods):
        d=self.json('report.nproj');mods(d['modules']);self.write('report.nproj',d)
    def cmd(self,*args,ok=True):
        p=subprocess.run([sys.executable,str(ROOT/'niral.py'),args[0],str(self.project),*map(str,args[1:])],
                         capture_output=True,timeout=20)
        self.assertEqual(p.returncode,0 if ok else 2,p.stderr.decode())
        return p.stdout.decode() if ok else p.stderr.decode()

    @unittest.skipUnless(LINUX,'direct Linux x64 native target')
    def test_source_native_and_four_distinct_embedded_tests(self):
        self.assertEqual(self.cmd('run','--ownership','checked'),'18\n11\n')
        self.assertEqual(self.cmd('test','--ownership','checked').splitlines()[-1],'4/4 passed')
        self.assertEqual(self.cmd('run','-O0'),'18\n11\n')

    def test_diamond_resolves_one_definition_no_global_id_aliases(self):
        p=self.loaded();fs=p.linked('checked');rows=nr.make_index(fs)
        shared=p.select('math.nonnegative')
        self.assertEqual(shared,global_id(3,1))
        self.assertEqual(len(fs),11)
        self.assertEqual(rows[shared]['called_by'],[global_id(1,2),global_id(2,2),global_id(3,3)])
        self.assertNotEqual(p.select('trends.@2'),p.select('levels.@2'))
        self.assertEqual(rows[0]['calls'],[global_id(1,1),global_id(2,1)])

    def test_second_manifest_reuses_shared_contract_unchanged(self):
        self.project=self.d/'calibration.nproj'
        (self.d/'check.nr').write_text('@0()i{!@9(-12);!@9(4);^0;}')
        self.write(self.project,{'format':1,'modules':{'calibration':{'id':0,'file':'check.nr',
            'imports':{'9':'math.nonnegative'}},'math':'lib/math.nmod'}})
        self.assertEqual(self.loaded().select('math.nonnegative'),global_id(3,1))
        if LINUX:self.assertEqual(self.cmd('run'),'0\n4\n')
        self.assertEqual(len(self.check()),3)

    def test_order_independent_stable_ids_on_addition(self):
        data=nr.pack(self.check());conf=self.json('report.nproj')
        conf['modules']=dict(reversed(list(conf['modules'].items())))
        self.write(self.project,conf)
        self.assertEqual(data,nr.pack(self.check()))
        a=self.loaded().select('levels.mean')
        (self.d/'unused.nr').write_text('@4()i=17')
        self.change(lambda m:m.update({'extra':{'id':21,'file':'unused.nr'}}))
        self.assertEqual(a,self.loaded().select('levels.mean'))
        self.assertIn(global_id(21,4),{f.id for f in self.check()})

    def test_local_packed_unit_and_linked_wire_roundtrip(self):
        u=self.loaded().units['levels'];src=nr.pack(list(u.fs.values()))
        (self.d/'lib/levels.nb').write_bytes(src)
        o=self.json('lib/levels.nmod');o['file']='levels.nb'
        before=nr.pack(self.check('checked'));self.write('lib/levels.nmod',o)
        p=self.loaded()
        self.assertIsNone(p.units['levels'].src)
        self.assertEqual(nr.pack(p.linked('checked')),before)
        out=self.d/'out.nb';self.cmd('pack','-o',out,'--ownership','checked')
        self.assertTrue(out.read_bytes().startswith(nr.MAGIC));self.assertEqual(out.read_bytes(),before)
        self.assertEqual(nr.pack(nr.load(out,ownership='checked')[0]),before)
        fs,source=nr.load(self.project,ownership='checked');self.assertIsNone(source)
        self.assertEqual(nr.pack(fs),before)

    def test_namespace_and_local_id_boundaries(self):
        self.change(lambda m:m.update({'trends':{'id':32767,'file':'lib/trends.nr','exports':{'maxRise':1},
            'imports':{'10':'math.nonnegative'}}}))
        with (self.d/'lib/trends.nr').open('a') as f:f.write('\n@65535()i=88')
        fs=self.check();self.assertIn(nr.MAX_ID,{f.id for f in fs})
        self.assertIn(nr.MAX_ID,{f.id for f in nr.Reader(nr.pack(fs)).program()})
        with (self.d/'lib/trends.nr').open('a') as f:f.write('\n@65536()i=88')
        with self.assertRaisesRegex(nr.Error,'local ID'):self.check()

    def test_library_local_zero_is_not_global_entry(self):
        (self.d/'lib/math.nr').write_text('@0(i)i=$0+1 &3=@0(1)==2')
        self.write('lib/math.nmod',{'id':3,'file':'math.nr','exports':{'nonnegative':0}})
        fs=self.check()
        self.assertIn(global_id(3,0),{f.id for f in fs})

    def test_unresolved_private_and_non_transitive(self):
        (self.d/'report.nr').write_text('@0()i=@65537(I(1))')
        with self.assertRaisesRegex(nr.Error,'report: unresolved @65537'):self.check()
        (self.d/'report.nr').write_text('@0()i=@10(I(1))')
        self.change(lambda m:m['report']['imports'].update({'9':'levels.secret'}))
        with self.assertRaisesRegex(nr.Error,'not a public export'):self.check()
        self.change(lambda m:m['report']['imports'].update({'9':'ghost.secret'}))
        with self.assertRaisesRegex(nr.Error,'unknown imported module'):self.check()

    def test_local_alias_namespace_file_duplicate_diagnostics(self):
        initial=self.project.read_bytes()
        for edit,reason in ((lambda m:m['report']['imports'].update({'1':'levels.mean'}),'collides'),
                            (lambda m:m.update({'dup':{'id':1,'file':'report.nr'}}),'duplicate namespace'),
                            (lambda m:m.update({'extra':{'id':5,'file':'report.nr'}}),'duplicate module file'),
                            (lambda m:m.update({'extra':'lib/math.nmod'}),'duplicate module file')):
            with self.subTest(reason=reason):
                self.project.write_bytes(initial);self.change(edit)
                with self.assertRaisesRegex(nr.Error,reason):self.check()
        self.project.write_bytes(initial)
        with (self.d/'lib/math.nr').open('a') as f:f.write('\n@1()i=6')
        with self.assertRaisesRegex(nr.Error,'duplicate local ID'):self.check()

    def test_cycles_and_missing_files(self):
        self.write('lib/math.nmod',{'id':3,'file':'math.nr','exports':{'nonnegative':1},
                                     'imports':{'9':'trends.maxRise'}})
        with self.assertRaisesRegex(nr.Error,'import cycle: .*math.*trends'):self.check()
        (self.d/'lib/math.nmod').unlink()
        with self.assertRaisesRegex(nr.Error,'math.nmod:'):self.check()

    def test_format_strict_including_duplicate_json_keys(self):
        initial=self.project.read_bytes()
        for bad in ('{"format":1,"format":1,"modules":{}}','{"format":true,"modules":{}}',
                    '{"formt":1,"modules":{}}','{"format":1,"modules":[]}'):
            self.project.write_text(bad)
            with self.assertRaises(nr.Error):self.loaded()
        self.project.write_bytes(initial)
        for key,value in [('id',True),('id',32768),('imports',{'01':'math.nonnegative'}),
                          ('exports',{'bad name':1}),('exports',{'bad':3}),
                          ('exports',{'bad':8642}),('unknown',5)]:
            conf={'id':3,'file':'math.nr','exports':{'nonnegative':1}};conf[key]=value
            self.write('lib/math.nmod',conf)
            with self.assertRaises(nr.Error):self.loaded()

    def test_rejects_parent_absolute_nonfile_and_directory_symlinks(self):
        base=self.project.read_bytes()
        for path in ('../other.nr','/tmp/x.nr','lib/../report.nr','./report.nr','lib//math.nr',
                     'C:/x.nr','a\\x.nr','https://example.com/x.nr'):
            self.project.write_bytes(base)
            self.change(lambda m:m['report'].update({'file':path}))
            with self.assertRaisesRegex(nr.Error,'invalid local relative'):self.loaded()
        self.project.write_bytes(base)
        try:(self.d/'alias').symlink_to(self.d/'lib',target_is_directory=True)
        except OSError:self.skipTest('symlinks unavailable')
        self.change(lambda m:m.update({'math':'alias/math.nmod'}))
        with self.assertRaisesRegex(nr.Error,'symlink in module path'):self.loaded()
        self.project.write_bytes(base)
        (self.d/'lib/math.nr').unlink();(self.d/'lib/math.nr').symlink_to(self.d/'lib/levels.nr')
        with self.assertRaisesRegex(nr.Error,'symlink in module path'):self.loaded()

    def test_rejects_directory_inputs_and_hardlink_duplicates(self):
        d=self.d/'dir.nr';d.mkdir()
        self.change(lambda m:m['report'].update({'file':'dir.nr'}))
        with self.assertRaisesRegex(nr.Error,'regular file'):self.loaded()
        self.change(lambda m:m['report'].update({'file':'report.nr'}))
        try:os.link(self.d/'lib/math.nr',self.d/'same.nr')
        except OSError:self.skipTest('hardlinks unavailable')
        self.change(lambda m:m.update({'other':{'id':10,'file':'same.nr'}}))
        with self.assertRaisesRegex(nr.Error,'duplicate module file'):self.loaded()

    def test_tooling_local_and_linked_graph_and_patch_digest(self):
        target='levels.@2';view=json.loads(self.cmd('inspect',target,'--deps'))
        f=next(row for row in view if row['origin']['qualified']==target)
        self.assertEqual(f['origin']['imports'],{'10':'math.nonnegative'})
        self.assertEqual(f['origin']['descriptor'],'lib/levels.nmod')
        self.assertIn('@10',f['origin']['local_source']);self.assertIn('@196609',f['source'])
        context=json.loads(self.cmd('edit-context',target,'--runnable'))
        self.assertIn('report.&3',[self.loaded().origin(t['id'])['qualified'] for t in context['affected_tests']])
        self.assertEqual(context['target_sha256'],f['sha256'])
        nr.Checker(nr.Parser(self.cmd('edit-context',target,'--runnable','--tiny')).program()).check('checked')
        search=json.loads(self.cmd('index','--query','levels.mean','--limit','1'))
        self.assertEqual(search['symbols'][0]['origin']['exports'],['mean'])
        non_target={f:f.read_bytes() for f in self.d.rglob('*') if f.is_file() and f.name!='levels.nr'}
        out=json.loads(self.cmd('patch',target,'--expect',f['sha256'],'--expr','@10($0)+1','--ownership','checked'))
        self.assertEqual(out['previous'],f['sha256']);self.assertNotEqual(out['sha256'],f['sha256'])
        self.assertIn('@2(i)i=@10($0)+1',(self.d/'lib/levels.nr').read_text())
        self.assertIn('digest mismatch',self.cmd('patch',target,'--expect',f['sha256'],'--expr','8',ok=False))
        self.assertEqual(non_target,{f:f.read_bytes() for f in non_target})
        if LINUX:self.assertEqual(self.cmd('run'),'19\n11\n')

    def test_patch_packed_unit_and_reject_cross_module_type_break(self):
        u=self.loaded().units['levels']
        data=nr.pack(list(u.fs.values()));out=self.d/'lib/levels.nb';out.write_bytes(data)
        o=self.json('lib/levels.nmod');o['file']='levels.nb';self.write('lib/levels.nmod',o)
        before=out.read_bytes()
        self.assertIn('type mismatch',self.cmd('patch','levels.mean','--definition','@1(I)b=T',ok=False))
        self.assertEqual(out.read_bytes(),before)
        self.assertIn('matching stable ID',self.cmd('patch','levels.mean','--definition','@65537(I)i=8',ok=False))
        self.cmd('patch','levels.mean','--definition','@1(I)i=17','--ownership','checked')
        self.assertNotEqual(out.read_bytes(),before)
        self.assertEqual((self.d/'lib/levels.nr').read_bytes(),(EXAMPLE/'lib/levels.nr').read_bytes())
        if LINUX:self.assertEqual(self.cmd('run'),'17\n11\n')

    def test_whole_graph_checks_cross_module_mutable_alias_and_can_repair(self):
        (self.d/'report.nr').write_text('@0()i{$0:=I(1);@9($0,$0);f($0);^0;}')
        (self.d/'proxy.nr').write_text('@1(II)i=@9($0,$1)')
        (self.d/'write.nr').write_text('@1(II)i{$0[0]=1;^$1[0];}')
        mods={'report':{'id':0,'file':'report.nr','imports':{'9':'proxy.copy'}},
              'proxy':{'id':1,'file':'proxy.nr','exports':{'copy':1},'imports':{'9':'write.copy'}},
              'write':{'id':2,'file':'write.nr','exports':{'copy':1}}}
        self.write(self.project,{'format':1,'modules':mods});self.check()
        self.assertIn('overlapping borrows',self.cmd('check','--ownership','checked',ok=False))
        self.cmd('patch','write.copy','--definition','@1(II)i=$0[0]+$1[0]','--ownership','checked')
        self.assertIn('checked ownership',self.cmd('check','--ownership','checked'))

    def test_parallel_map_literal_ids_relocated_but_ordinary_values_untouched(self):
        (self.d/'report.nr').write_text('@0()i{$0:=x0(16);x21(7,$0,2,1,7);!x7($0,0);x4($0);^0;}')
        (self.d/'worker.nr').write_text('@1(ii)i=$1+$0')
        mods={'report':{'id':0,'file':'report.nr','imports':{'7':'worker.work'}},
              'worker':{'id':3,'file':'worker.nr','exports':{'work':1}}}
        self.write(self.project,{'format':1,'modules':mods})
        rows=nr.make_index(self.check());self.assertEqual(rows[0]['calls'],[global_id(3,1)])
        fmt=nr.fmtfn(next(f for f in self.check() if f.id==0))
        self.assertIn('x21(196609,$0,2,1,7)',fmt)
        if LINUX:self.assertEqual(self.cmd('run'),'1\n')
        (self.d/'report.nr').write_text('@0()i{$0:=x0(16);x21(88,$0,2,1,7);x4($0);^0;}')
        with self.assertRaisesRegex(nr.Error,'unresolved @88'):self.check()

    def test_x22_x23_and_named_gpu_kernel(self):
        (self.d/'worker.nr').write_text('@2(iii)i=$0+$1+$2')
        mods={'report':{'id':0,'file':'report.nr','imports':{'7':'worker.sum'}},
              'worker':{'id':4,'file':'worker.nr','exports':{'sum':2}}}
        self.write(self.project,{'format':1,'modules':mods})
        for op in (22,23):
            (self.d/'report.nr').write_text('@0()i{$0:=x0(16);$1:=x0(16);'
                f'x{op}(7,$0,$1,1,7,1);!x7($1,0);x4($0);x4($1);^0;}}')
            self.assertEqual(nr.make_index(self.check())[0]['calls'],[global_id(4,2)])
            if LINUX:self.assertEqual(self.cmd('run'),'7\n')
        out=self.d/'output.glsl'
        self.cmd('gpu-kernel','worker.sum','--format','glsl','-o',out)
        qualified=out.read_bytes()
        self.cmd('gpu-kernel',str(global_id(4,2)),'--format','glsl','-o',out)
        self.assertGreater(len(qualified),100)
        self.assertEqual(out.read_bytes(),qualified)

    def test_output_cannot_overwrite_any_input_and_no_mixed_lib(self):
        for path in (self.project,self.d/'lib/levels.nmod',self.d/'lib/math.nr'):
            original=path.read_bytes()
            self.assertIn('overwrite input',self.cmd('pack','-o',path,ok=False))
            self.assertEqual(path.read_bytes(),original)
        self.assertIn('do not add --lib',self.cmd('check','--lib',self.d/'report.nr',ok=False))


if __name__=='__main__':unittest.main()
