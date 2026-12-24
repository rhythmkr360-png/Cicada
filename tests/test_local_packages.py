"""Local package reproducibility, ownership boundaries, and independent library-output tests."""
import bisect
import hashlib
import json
import os
import platform
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

import niral as nr
from niral_project import Project


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT/'packages'
LINUX = sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64')


class LocalPackages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)/'work'
        shutil.copytree(EXAMPLE, self.d)
        self.src = self.d/'report.nproj'
        self.lock = self.d/'report.nlock'

    def update(self, name, edit):
        path = self.d/name
        obj = json.loads(path.read_bytes())
        edit(obj)
        path.write_text(json.dumps(obj), encoding='utf-8')

    def project(self, refresh=False):
        return Project(nr, self.src, refresh_lock=refresh)

    def assert_rejected(self, message, refresh=False):
        with self.assertRaisesRegex(nr.Error, message):
            self.project(refresh)

    def cli(self, cmd, *args, project=None, status=0):
        r = subprocess.run([sys.executable, str(ROOT/'niral.py'), cmd, str(project or self.src),
                            *map(str,args)], capture_output=True, timeout=45)
        self.assertEqual(r.returncode, status, r.stderr.decode())
        return (r.stdout if status==0 else r.stderr).decode()

    def test_lock_lists_the_exact_dependency_snapshot(self):
        expected_paths = {
            'std/std.npkg','std/arrays.nmod','std/arrays.nr','std/numbers.nmod','std/numbers.nr',
            'telemetry/telemetry.npkg','telemetry/readings.nmod','telemetry/readings.nr'}
        p = self.project()
        self.assertEqual(set(p.packages.pins), {'std','telemetry'})
        inventory = p.packages.expected()
        files = {k:v for spec in inventory['packages'].values() for k,v in spec['files'].items()}
        self.assertEqual(set(files), expected_paths)
        for k,h in files.items():
            self.assertEqual(hashlib.sha256((self.d/k).read_bytes()).hexdigest(), h)
        self.assertEqual(inventory, json.loads(self.lock.read_bytes()))
        self.assertEqual(inventory['packages']['telemetry']['requires'], {'std':'0.1.0'})

    def test_deterministic_relocation_pin_order_and_no_directory_scans(self):
        old = self.lock.read_bytes()
        (self.d/'std'/'unrelated.txt').write_text('not a compilation input')
        self.update('report.nproj',lambda o:o.update(packages=dict(reversed(list(o['packages'].items())))))
        self.lock.unlink()
        self.cli('lock','--ownership','checked')
        self.assertEqual(self.lock.read_bytes(),old)
        self.assertEqual((self.d/'lookup.nlock').read_bytes(),old)
        relocated = self.d.parent/'different worktree'
        shutil.copytree(self.d,relocated)
        out = relocated/'app.nb'
        self.cli('pack', '-o', out, project=relocated/'report.nproj')
        self.assertEqual(out.read_bytes(),nr.pack(self.project().linked()))

    def test_missing_lock_fails_readers_without_creation_or_output(self):
        self.lock.unlink()
        for cmd,args in [('check',()),('pack',('-o',self.d/'app.nb')),('inspect',('readings.clamp_in_place',))]:
            with self.subTest(cmd=cmd):self.assertIn('missing report.nlock',self.cli(cmd,*args,status=2))
        self.assertFalse(self.lock.exists())
        self.assertFalse((self.d/'app.nb').exists())

    def test_source_descriptor_manifest_and_packed_content_are_pinned_as_bytes(self):
        for name in ('std/arrays.nr','std/arrays.nmod','telemetry/telemetry.npkg'):
            p = self.d/name
            old = p.read_bytes()
            p.write_bytes(old+b'\n')
            with self.subTest(source=name):
                self.assert_rejected('package lock mismatch: '+name)
            p.write_bytes(old)
        u=self.project().units['std_arrays']
        packed=self.d/'std/arrays.nb'
        packed.write_bytes(nr.pack(list(u.fs.values())))
        self.update('std/arrays.nmod',lambda o:o.update(file='arrays.nb'))
        self.cli('lock','--ownership','checked')
        self.assertIn('std/arrays.nb',self.project().packages.files['std'])
        self.assertNotIn('std/arrays.nr',self.project().packages.files['std'])
        (self.d/'std/arrays.nr').write_text('unused')
        self.project().linked('checked')
        (self.d/'std/arrays.nb').write_bytes(nr.pack(list(reversed(list(u.fs.values())))))
        self.assert_rejected('package lock mismatch: std/arrays.nb')

    def test_refresh_is_explicit_checked_and_leaves_old_lock_on_failure(self):
        original=self.lock.read_bytes()
        p=self.d/'telemetry/readings.nr';source=p.read_bytes()
        p.write_bytes(source+b'\n@88(I)i{f($0);^0;}\n')
        self.assertIn('borrow',self.cli('lock','--ownership','checked',status=2))
        self.assertEqual(self.lock.read_bytes(),original)
        p.write_bytes(source+b'\n# Reviewed documentation change.\n')
        self.assert_rejected('package lock mismatch')
        self.cli('lock','--ownership','checked')
        self.assertNotEqual(self.lock.read_bytes(),original)
        self.assertEqual((self.d/'lookup.nlock').read_bytes(),original)
        self.assertIn('package lock mismatch',self.cli('check',project=self.d/'lookup.nproj',status=2))
        self.project().linked('checked')

    def test_exact_canonical_version_only(self):
        for v in ('1','1.0','~0.1.0','>=0.1.0','0.01.0','0.1.0-pre','0.1.0+build',
                  '0.1.1000000000',True,None):
            self.update('report.nproj',lambda o:o['packages']['std'].update(version=v))
            with self.subTest(version=v):self.assert_rejected('exact MAJOR.MINOR.PATCH',True)

    def test_pin_identity_and_transitive_versions(self):
        self.update('std/std.npkg',lambda o:o.update(name='other'))
        self.assert_rejected('does not match pin',True)
        self.update('std/std.npkg',lambda o:o.update(name='std',version='0.2.0'))
        self.assert_rejected('does not match pin',True)
        self.update('report.nproj',lambda o:o['packages']['std'].update(version='0.2.0'))
        self.assert_rejected('requires std 0.1.0',True)
        self.update('report.nproj',lambda o:o['packages'].pop('std'))
        self.assert_rejected('no matching project pin',True)

    def test_declared_cycles_independent_of_module_calls(self):
        self.update('std/std.npkg',lambda o:o.update(requires={'telemetry':'1.0.0'}))
        self.assert_rejected('cycle',True)
        self.update('std/std.npkg',lambda o:o.update(requires={'std':'0.1.0'}))
        self.assert_rejected('cycle',True)

    def test_undeclared_package_dependencies_and_application_imports_rejected(self):
        self.update('telemetry/telemetry.npkg',lambda o:o.update(requires={}))
        self.assert_rejected('dependency not declared',True)
        self.update('telemetry/telemetry.npkg',lambda o:o.update(requires={'std':'0.1.0'}))
        with (self.d/'apps/report.nr').open('a') as f:f.write('\n@23(i)i=$0\n')
        self.update('report.nproj',lambda o:o['modules']['app'].update(exports={'identity':23}))
        self.update('telemetry/readings.nmod',lambda o:o['imports'].update({'22':'app.identity'}))
        self.assert_rejected('cannot import app',True)

    def test_locked_file_limits_and_manifest_shape(self):
        old=self.lock.read_bytes()
        self.lock.write_bytes(b' '*(512*1024+1))
        self.assert_rejected('exceeds size limit')
        self.lock.write_bytes(old)
        pk=self.d/'std/std.npkg';raw=pk.read_bytes()
        for change,error in [(dict(format=True),'unsupported package format'),
                             (dict(modules=[]),'empty package or too many modules'),
                             (dict(url='remote'),'allowed keys'),
                             (dict(requires={'std':'0.1'}),'exact MAJOR.MINOR.PATCH')]:
            self.update('std/std.npkg',lambda o:o.update(change))
            with self.subTest(change=change):self.assert_rejected(error,True)
            pk.write_bytes(raw)
        self.update('report.nproj',lambda o:o.update(packages={f'p{i}':{} for i in range(65)}))
        self.assert_rejected('at most 64',True)

    def test_namespace_zero_collision_and_duplicate_export_module_names(self):
        self.update('std/arrays.nmod',lambda o:o.update(id=0))
        self.assert_rejected('root namespace',True)
        self.update('std/arrays.nmod',lambda o:o.update(id=16001))
        self.assert_rejected('duplicate namespace',True)
        self.update('std/std.npkg',lambda o:o['modules'].update(app='arrays.nmod'))
        self.assert_rejected('duplicate module name',True)

    def test_paths_must_be_local_at_every_layer(self):
        for name,edit,replace in [
            ('report.nproj',lambda o,v:o['packages']['std'].update(path=v),['../outside.npkg','/tmp/remote.npkg','https://example.test/a.npkg']),
            ('std/std.npkg',lambda o,v:o['modules'].update(std_arrays=v),['../outside.nmod','a/../x.nmod','C:/x.nmod']),
            ('std/arrays.nmod',lambda o,v:o.update(file=v),['../outside.nr','./x.nr','/tmp/a.nr']),
        ]:
            path=self.d/name; raw=path.read_bytes()
            for value in replace:
                self.update(name,lambda o:edit(o,value))
                with self.subTest(name=name,value=value):self.assert_rejected('local relative',True)
                path.write_bytes(raw)
        self.update('report.nproj',lambda o:o['packages']['telemetry'].update(path='std/sub/telemetry.npkg'))
        self.assert_rejected('non-nested directories',True)

    def test_package_does_not_implicitly_grant_editable_app_modules(self):
        self.update('report.nproj',lambda o:o['modules'].update(shadow={'id':9,'file':'std/extra.nr'}))
        (self.d/'std/extra.nr').write_text('@1(i)i=$0')
        self.assert_rejected('inside a pinned package',True)

    def test_regular_separate_files_and_no_symlinks(self):
        lockbytes=self.lock.read_bytes();self.lock.unlink()
        try:
            self.lock.symlink_to(self.d/'lookup.nlock')
        except OSError:
            self.skipTest('filesystem symlinks unavailable')
        self.assert_rejected('symlink');self.assert_rejected('symlink',True)
        self.lock.unlink()
        try:
            os.link(self.d/'std/arrays.nr',self.lock)
        except OSError:
            self.skipTest('filesystem hardlinks unavailable')
        self.assert_rejected('separate regular file');self.assert_rejected('separate regular file',True)
        self.lock.unlink();self.lock.write_bytes(lockbytes)
        src=self.d/'std/arrays.nr';link=self.d/'std/alias.nr';link.symlink_to(src)
        self.update('std/arrays.nmod',lambda o:o.update(file='alias.nr'))
        self.assert_rejected('symlink',True)

    def test_lock_is_exact_and_duplicate_json_keys_rejected(self):
        raw=self.lock.read_bytes()
        self.update('report.nlock',lambda o:o.update(format=True))
        self.assert_rejected('package lock mismatch')
        self.lock.write_bytes(raw)
        self.update('report.nlock',lambda o:o['packages']['std']['files'].update({'extra.nr':'0'*64}))
        self.assert_rejected('package lock mismatch')
        self.lock.write_bytes(b'{"format":1,"format":1,"packages":{}}')
        self.assert_rejected('duplicate JSON key')
        self.lock.write_bytes(raw)
        path=self.d/'std/std.npkg'
        path.write_text(path.read_text().replace('"name":','"name":"std","name":'))
        self.assert_rejected('duplicate JSON key',True)

    def test_empty_pinset_and_format1_backward_compatibility(self):
        self.src=self.d/'simple.nproj'
        self.src.write_text('{"format":1,"modules":{"app":{"id":0,"file":"simple.nr"}}}')
        (self.d/'simple.nr').write_text('@0()i=0')
        self.project().linked('checked')
        self.assertIn('explicit packages',self.cli('lock',status=2))
        self.update('simple.nproj',lambda o:o.update(packages={}))
        self.assertIn('0 local package(s)',self.cli('lock','--ownership','checked'))
        self.project().linked('checked')
        self.update('simple.nproj',lambda o:o.pop('packages'))
        self.assert_rejected('no packages declaration')

    def test_output_protection_package_origin_and_patch_scope(self):
        for rel in ('report.nlock','std/std.npkg','std/arrays.nr'):
            p=self.d/rel;raw=p.read_bytes()
            self.assertIn('overwrite input',self.cli('pack','-o',p,status=2))
            self.assertEqual(p.read_bytes(),raw)
        index=json.loads(self.cli('index','--query','std_arrays.copy_i64','--limit','1'))
        self.assertEqual(index['symbols'][0]['origin']['package'],{'name':'std','version':'0.1.0'})
        self.assertIn('locked dependency',self.cli('patch','std_numbers.min_i64','--definition','@1(ii)i=$0',status=2))
        array_path=self.d/'std/arrays.nr'
        with self.assertRaisesRegex(nr.Error,'override a locked'):
            Project(nr,self.src,override=(array_path,array_path.read_bytes()+b'\n'))
        original=self.lock.read_bytes()
        self.cli('patch','app.@0','--definition','@0()i{!7;^0;}','--ownership','checked')
        self.assertEqual(self.lock.read_bytes(),original)
        self.assertNotIn('package',self.project().origin(0))

    def test_cross_package_mutation_and_copied_owner_checked(self):
        src=self.d/'apps/report.nr'
        src.write_text('@1(II)i{@11($0,0,1);^l($1);}\n@0()i{$0:=I(1);!@1($0,$0);f($0);^0;}')
        self.assertIn('overlapping borrows',self.cli('check','--ownership','checked',status=2))
        src.write_text('@0()i{$0:=I(1);$1:=@12($0);f($0);^0;}')
        self.assertIn('live',self.cli('check','--ownership','checked',status=2))

    @unittest.skipUnless(LINUX,'direct Linux x86-64 backend')
    def test_both_consumer_programs_match_under_checked_ownership(self):
        for name,truth in [('report','2\n3\n80\n91\n'),('lookup','1\n3\n4\n-1\n')]:
            project=self.d/(name+'.nproj')
            self.assertEqual(self.cli('run','--ownership','checked',project=project),truth)
            self.assertEqual(self.cli('test','--ownership','checked',project=project).splitlines()[-1],'8/8 passed')

    @unittest.skipUnless(LINUX,'direct Linux x86-64 backend')
    def test_independent_search_oracle_on_duplicates_extremes_and_empty(self):
        rng=random.Random(735)
        lo,hi=-(1<<63),(1<<63)-1
        cases=[[],[lo],[hi],[lo,lo,0,hi,hi]]+[sorted(rng.randrange(-7,8) for _ in range(n)) for n in range(1,17)]
        body=[];expect=[]
        for values in cases:
            block=['{','$0:=I('+str(len(values))+');']
            block.extend(f'$0[{i}]={x};' for i,x in enumerate(values))
            for key in (lo,-9,-3,0,2,7,9,hi):
                block.append(f'!@10($0,{key});!@11($0,{key});!@12($0,{key});')
                i=bisect.bisect_left(values,key)
                expect.extend([values.index(key) if key in values else -1,i,len(values)-i])
            body.extend(block+['f($0);','}'])
        self.src=self.d/'lookup.nproj'
        (self.d/'apps/lookup.nr').write_text('@0()i{'+'\n'.join(body)+'\n^0;}')
        self.assertEqual([int(x) for x in self.cli('run','--ownership','checked').splitlines()],expect)
        self.assertEqual(len(expect),480)


if __name__ == '__main__':
    unittest.main()
