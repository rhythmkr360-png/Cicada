"""The opt-in checker is a source/packed, whole-program check, not a runtime GC."""
import itertools
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

from niral import Checker, Error, Parser, Reader, pack

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples/owned-meter.nr'


def parsed(src):
    fs = Parser(src).program()
    Checker(fs).check()  # Make sure negatives are ownership errors, not syntax/type errors.
    return fs


def both(src):
    fs = parsed(src)
    return (fs, Reader(pack(fs)).program())


def cli(*args):
    return subprocess.run([sys.executable, str(ROOT / 'niral.py'), *map(str, args)],
                          capture_output=True, timeout=30)


class CheckedOwnership(unittest.TestCase):
    def good(self, src):
        for fs in both(src):
            Checker(fs).check('checked')
            self.assertEqual(pack(fs), pack(parsed(src)))

    def bad(self, src, reason):
        for fs in both(src):
            with self.assertRaisesRegex(Error, 'ownership: .*' + reason):
                Checker(fs).check('checked')

    def test_unchanged_particle_and_meter_examples(self):
        self.good(EXAMPLE.read_text())
        self.good((ROOT / 'examples/typed-particles.nr').read_text())

    def test_move_reinitialize_and_result_forwarding(self):
        self.good('@3(i)I=I($0) @2(i)I=@3($0) @1(i)I{$1:=@2($0);$2:=$1;'
                  '$1=I(1);f($1);^$2;} @0()i{$0:=@1(3);f($0);f(@1(0));^0;}')

    def test_branch_returns_and_replacement(self):
        self.good('@1(b)I{$1:=I(1);?$0{^$1;}:{f($1);}$1=I(2);^$1;}'
                  '@0()i{$0:=@1(F);?T{f($0);} :{f($0);}^0;}')
        self.good('@1(b)I{$1:=I(1);?$0{f($1);$1=I(2);}^$1;} @0()i{f(@1(T));^0;}')

    def test_loop_head_restored_and_scoped_moves_out(self):
        self.good('@1(i)I{$1:=I(0);$2:=0;~$2<$0{f($1);{$3:=I($2);$1=$3;}'
                  '$2=$2+1;}^$1;} @0()i{$0:=@1(3);f($0);^0;}')
        self.good('@1(b)I{$1:=I(1);~$0{^$1;}^$1;} @0()i{f(@1(F));^0;}')

    def test_false_aliases_avoided_and_outer_state_preserved(self):
        self.good('@1(II)i=$0[0]+$1[0] @2(II)i{@1($0,$1);$0[0]=$1[0];^0;}'
                  '@0()i{$0:=I(1);$1:=I(1);@1($0,$0);@2($0,$1);'
                  '$2:=$1;{$3:=r(ib)(2,F);$3[1]=T;f($3);}'
                  '@1($2,$0);f($2);f($0);^0;}')

    def test_forwarded_borrows_in_recursive_call_graph(self):
        prefix = ('@1(IId)i{?$2<1.0{^@2($1,$0,$2+1.0);}:{$0[0]=1;^0;}}'
                  '@2(IId)i=@1($1,$0,$2) ')
        self.good(prefix+'@0()i{$0:=I(1);$1:=I(1);@2($0,$1,2.0);f($1);f($0);^0;}')
        self.bad(prefix+'@0()i{$0:=I(1);@2($0,$0,2.0);f($0);^0;}', 'overlapping borrows')

    def test_repeated_readonly_recursive_borrows(self):
        self.good('@1(IIi)i{?$2==0{^$0[0]+$1[0];}:{^@2($1,$0,$2-1);}}'
                  '@2(IIi)i=@1($0,$1,$2) @0()i{$0:=I(1);!@1($0,$0,1);f($0);^0;}')

    def test_reads_after_drop_or_move_are_rejected(self):
        for stmt in ('!l($0);', '!$0[0];', '$0[0]=2;', 'f($0);', '$2:=$0;',
                     '@1($0);'):
            for start in ('f($0);', '$1:=$0;'):
                with self.subTest(stmt=stmt, start=start):
                    self.bad('@1(I)i=l($0) @0()i{$0:=I(2);'+start+stmt+'^0;}', 'moved or released')

    def test_prevent_borrow_escape_rebind_or_release(self):
        for f, why in (('@1(I)I=$0','borrowed parameter'), ('@1(I)i{f($0);^0;}','borrowed parameter'),
                       ('@1(I)i{$1:=$0;f($1);^0;}','borrowed parameter'),
                       ('@1(I)i{$0=I(0);f($0);^0;}','rebind borrowed')):
            with self.subTest(f=f):
                self.bad(f+' @0()i=0', why)

    def test_reject_lost_owners_temporaries_and_hidden_release(self):
        for body, why in (('$0:=I(0);^0;', 'live owner'), ('$0:=I(0);$0=I(1);^0;', 'overwrite live'),
                          ('{ $0:=I(1); }^0;', 'scope exit'), ('$0:=I(1);$0=$0;^0;', 'overwrite live'),
                          ('@1();^0;', 'discarded'), ('!l(@1());^0;', 'requires a named'),
                          ('!I(1)[0];^0;', 'requires a named'), ('@2(I(1));^0;', 'requires a named'),
                          ('$0:=I(1);!f($0);^0;', 'standalone'), ('$0:=I(1);'
                          '?F&&b(f($0)){!0;}f($0);^0;', 'standalone')):
            with self.subTest(body=body):
                self.bad('@1()I=I(0) @2(I)i=l($0) @0()i{'+body+'}', why)

    def test_branch_join_loop_and_early_return_diagnostics(self):
        for f, why in (('@1(b)i{$1:=I(0);?$0{f($1);}^0;}','branch join'),
                       ('@1(b)i{$1:=I(0);~$0{f($1);}f($1);^0;}','loop back edge'),
                       ('@1(b)i{$1:=I(0);?$0{^0;}f($1);^0;}','at return'),
                       ('@1(b)i{~$0{$1:=I(0);}^0;}','scope exit')):
            with self.subTest(f=f):
                self.bad(f+' @0()i=0', why)

    def test_reject_forged_integer_handles_in_all_functions(self):
        self.good('@1()i=x10() @0()i=@1()')
        for op in ('x4(1)', 'x2(1,0)', 'x0(8)', 'x14(0)', 'x11(0)', '"text"'):
            with self.subTest(op=op):
                self.bad('@5()i='+op+' @0()i{$0:=I(1);f($0);^0;}', 'outside checked ownership')

    def test_reader_writer_alias_ordering(self):
        for call in ('@1($0,$0);', '@2($0,$0);', '@3($0,$0);'):
            self.bad('@1(II)i{$0[0]=1;^0;} @2(II)i{$1[0]=1;^0;} @3(II)i=@2($1,$0) '
                     '@0()i{$0:=I(1);'+call+'f($0);^0;}', 'overlapping borrows')

    def test_two_slot_state_space_against_allocation_ledger(self):
        # No AST or compiler analysis is reused in the reference model.
        ops = ('new0','new1','free0','free1','read0','read1','move0','move1')
        checked = accepted = 0
        for size in range(4):
            for actions in itertools.product(ops, repeat=size):
                held, lines, valid = {}, [], True
                for step, action in enumerate(actions):
                    i = int(action[-1]); dest = 1-i
                    if action.startswith('new'):
                        lines.append(f'${i}=I(1);')
                        if i in held: valid=False
                        held[i]=step
                    elif action.startswith('free'):
                        lines.append(f'f(${i});')
                        if i not in held: valid=False
                        held.pop(i,None)
                    elif action.startswith('read'):
                        lines.append(f'!${i}[0];')
                        if i not in held: valid=False
                    else:
                        lines.append(f'${dest}=${i};')
                        if i not in held or dest in held: valid=False
                        held[dest]=held.pop(i,-1)
                suffix=''.join(f'f(${i});' for i in held)
                src='@0()i{$0:=I(1);$1:=I(1);f($0);f($1);'+''.join(lines)+suffix+'^0;}'
                for fs in both(src):
                    try:
                        Checker(fs).check('checked')
                        result=True
                    except Error as e:
                        self.assertIn('ownership:',str(e));result=False
                    self.assertEqual(result,valid,actions)
                checked+=1;accepted+=int(valid)
        self.assertEqual(checked,585)
        self.assertEqual(accepted,39)  # 546 rejected histories; both formats agree.


class OwnershipCLI(unittest.TestCase):
    def test_source_packed_libraries_and_patch_fail_atomically(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);library=d/'lib.nr';entry=d/'main.nr';nb=d/'main.nb';out=d/'out'
            library.write_text('@1(I)i=l($0)')
            entry.write_text('@0()i{$0:=I(1);!@1($0);f($0);^0;}')
            self.assertEqual(cli('pack',entry,'--lib',library,'--ownership','checked','-o',nb).returncode,0)
            self.assertIn(b'checked ownership',cli('check',nb,'--ownership','checked').stdout)
            before=nb.read_bytes()
            p=cli('patch',nb,1,'--definition','@1(I)i{f($0);^0;}','--ownership','checked')
            self.assertNotEqual(p.returncode,0);self.assertIn(b'borrowed parameter',p.stderr);self.assertEqual(nb.read_bytes(),before)
            library.write_text('@1(I)i{f($0);^0;}');out.write_bytes(b'keep')
            for cmd in ('check','build','emit-c','index','pack','opt-report'):
                args=('-o',out) if cmd in ('build','emit-c','pack') else ()
                p=cli(cmd,entry,'--lib',library,'--ownership','checked',*args)
                self.assertNotEqual(p.returncode,0);self.assertIn(b'borrowed parameter',p.stderr)
            self.assertEqual(out.read_bytes(),b'keep')
            entry.write_text('@0()i{$0:=I(1);^0;}')
            self.assertEqual(cli('check',entry).returncode,0)  # legacy policy unchanged
            self.assertEqual(cli('patch',entry,0,'--definition','@0()i{$0:=I(1);f($0);^0;}',
                                 '--ownership','checked').returncode,0)
            self.assertEqual(cli('check',entry,'--ownership','checked').returncode,0)
            before=entry.read_bytes()
            self.assertNotEqual(cli('patch',entry,0,'--definition','@0()i{$0:=I(1);^0;}',
                                    '--ownership','checked').returncode,0)
            self.assertEqual(entry.read_bytes(),before)

    @unittest.skipUnless(sys.platform.startswith('linux') and platform.machine() in ('x86_64','amd64'),
                         'direct Linux x86-64 execution')
    def test_identical_machine_code_source_and_packed(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);nb=d/'meter.nb';elf=d/'meter'
            truth=b'0\n7\n10\n13\n318\n'
            self.assertEqual(cli('pack',EXAMPLE,'--ownership','checked','-o',nb).returncode,0)
            for opt in ('0','2','3','s'):
                images=[]
                for src,mode in ((EXAMPLE,'manual'),(EXAMPLE,'checked'),(nb,'checked')):
                    p=cli('build',src,'-O'+opt,'--ownership',mode,'-o',elf)
                    self.assertEqual(p.returncode,0,p.stderr)
                    images.append(elf.read_bytes())
                    self.assertEqual(subprocess.check_output([str(elf)]),truth)
                self.assertEqual(images[0],images[1]);self.assertEqual(images[0],images[2])

    @unittest.skipUnless(shutil.which('cc'),'C compiler required')
    def test_reference_c_and_generated_source(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);code=d/'meter.c';outputs=[]
            for mode in ('manual','checked'):
                p=cli('emit-c',EXAMPLE,'--ownership',mode,'-o',code)
                self.assertEqual(p.returncode,0,p.stderr);outputs.append(code.read_bytes())
            self.assertEqual(outputs[0],outputs[1])
            p=cli('run',EXAMPLE,'--backend','c','--ownership','checked')
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout,b'0\n7\n10\n13\n318\n')
