"""The Cicada name/entry point and optional source suffix do not change program bytes."""
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / 'niral.py'
NEW = ROOT / 'cicada.py'
OWN = ('--ownership', 'checked')
LINUX = sys.platform.startswith('linux') and platform.machine().lower() in ('amd64', 'x86_64')


class CicadaBrand(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def cli(self, cli, *args, status=0, cwd=None):
        p = subprocess.run([sys.executable, str(cli), *map(str,args)],
                           cwd=cwd or ROOT, capture_output=True, timeout=45)
        self.assertEqual(p.returncode, status, p.stderr.decode())
        return p.stdout if status==0 else p.stderr

    def same_cli(self, *args, status=0):
        self.assertEqual(self.cli(OLD,*args,status=status), self.cli(NEW,*args,status=status))

    def test_banners_and_existing_cli_outputs(self):
        self.assertEqual(self.cli(NEW,'--version'), b'Cicada 0.7\n')
        self.assertEqual(self.cli(OLD,'--version'), b'Niral 0.7\n')
        self.assertIn(b'Cicada v0.7:', self.cli(NEW,'--help'))
        self.assertIn(b'Star Thought', self.cli(NEW,'--help'))
        self.assertIn(b'Niral v0.7:', self.cli(OLD,'--help'))
        sample = ROOT/'examples'/'demo.nr'
        self.same_cli('check',sample)
        self.same_cli('index',sample,'--tiny')
        self.same_cli('inspect',sample,'1','--tiny')
        self.same_cli('ai-context',ROOT/'examples'/'hello.cicada','--target','0','--mode','whole','--metric','bytes','--json',*OWN)
        self.same_cli('check',self.dir/'missing.nr',status=2)

    def test_source_suffix_and_packed_identical_native_linux_and_windows(self):
        branded = ROOT/'examples'/'hello.cicada'
        legacy = self.dir/'hello.nr'
        legacy.write_bytes(branded.read_bytes())
        programs = [self.dir/f'{n}.nb' for n in range(4)]
        sources = [legacy,legacy,branded,branded]
        clis = [OLD,NEW,OLD,NEW]
        for cli,src,out in zip(clis,sources,programs):
            self.cli(cli,'pack',src,'-o',out,*OWN)
        self.assertTrue(all(p.read_bytes()==programs[0].read_bytes() for p in programs))
        for target in ('linux-x64','windows-x64'):
            for opt in ('0','3'):
                blobs = []
                for n,(cli,src) in enumerate(zip(clis,sources)):
                    exe=self.dir/f'{target}-{opt}-{n}'
                    self.cli(cli,'build',src,'--target',target,'-O',opt,'-o',exe,*OWN)
                    blobs.append(exe.read_bytes())
                    if LINUX and target=='linux-x64':
                        self.assertEqual(subprocess.check_output([exe]),b'16\n')
                exe=self.dir/f'{target}-{opt}-packed'
                self.cli(NEW,'build',programs[0],'--target',target,'-O',opt,'-o',exe,*OWN)
                self.assertEqual(len(set(blobs+[exe.read_bytes()])),1)
        if LINUX:
            self.assertEqual(self.cli(NEW,'run',programs[0],*OWN),b'16\n')
            self.same_cli('run',ROOT/'examples'/'demo.nr')
            self.same_cli('test',ROOT/'examples'/'demo.nb')

    @unittest.skipUnless(LINUX, 'checked heap arrays require normal Linux x64 native builds')
    def test_checked_scoped_array_same_compiler(self):
        path=self.dir/'scoped.cicada'
        path.write_text('using values:I=map j in 5:j*j;!values[4];')
        a,b=self.dir/'a.native',self.dir/'b.native'
        self.cli(OLD,'build',path,'-O','3','-o',a,*OWN)
        self.cli(NEW,'build',path,'-O','3','-o',b,*OWN)
        self.assertEqual(a.read_bytes(),b.read_bytes())
        self.assertEqual(subprocess.check_output([b]),b'16\n')

    def test_mixed_source_project_and_module_descriptor(self):
        (self.dir/'app.cicada').write_text(':names\n:use util;\n!util.double(21);\n')
        (self.dir/'util.nr').write_text(':names\n@1:double(value:i)i=value*2\n')
        (self.dir/'util.nmod').write_text(json.dumps({'id':1,'file':'util.nr','exports':{'double':1}}))
        project=self.dir/'app.nproj'
        project.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.cicada'},'util':'util.nmod'}}))
        self.same_cli('check',project,*OWN)
        a,b=self.dir/'a.nb',self.dir/'b.nb'
        self.cli(OLD,'pack',project,'-o',a,*OWN)
        (self.dir/'util.cicada').write_bytes((self.dir/'util.nr').read_bytes())
        (self.dir/'util.nmod').write_text(json.dumps({'id':1,'file':'util.cicada','exports':{'double':1}}))
        self.cli(NEW,'pack',project,'-o',b,*OWN)
        self.assertEqual(a.read_bytes(),b.read_bytes())
        if LINUX:self.assertEqual(self.cli(NEW,'run',project,*OWN),b'42\n')

    def test_legacy_locked_std_project_works_without_lock_changes(self):
        shutil.copytree(ROOT/'packages', self.dir/'packages')
        project=self.dir/'packages'/'sequence.nproj'
        lock=project.with_suffix('.nlock')
        before=lock.read_bytes()
        one,two=self.dir/'old.nb',self.dir/'new.nb'
        self.cli(OLD,'pack',project,'-o',one,*OWN)
        self.cli(NEW,'pack',project,'-o',two,*OWN)
        self.assertEqual(one.read_bytes(),two.read_bytes())
        self.assertEqual(lock.read_bytes(),before)
        if LINUX:self.same_cli('run',project,*OWN)

    def test_new_suffix_does_not_weaken_project_path_checks(self):
        project=self.dir/'app.nproj'
        (self.dir/'app.nr').write_text('!42;')
        (self.dir/'app.cicada').symlink_to(self.dir/'app.nr')
        project.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.cicada'}}}))
        message=self.cli(NEW,'check',project,*OWN,status=2)
        self.assertIn(b'symlink',message)
        (self.dir/'app.txt').write_text('!42;')
        project.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.txt'}}}))
        message=self.cli(NEW,'check',project,*OWN,status=2)
        self.assertIn(b'expected .nr, .nb, .cicada',message)


if __name__=='__main__':
    unittest.main()
