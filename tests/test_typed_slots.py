"""Separate storage classes for disjoint source slots, not arbitrary SSA splitting."""
import platform,random,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import niral,native_x64
from optimizer import walk
from slot_reuse import compact

def parse(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs

def types(f):
    out={i:{t} for i,t in enumerate(f.args)}
    for x in walk(f.body):
        if x.op in ('var','set','decl'):
            out.setdefault(x.a[0],set()).add(x.typ if x.op=='var' else x.a[-1].typ)
    return out

SCOPES="""@3(ibi)i{
 $3:=$0;$4:=0;
 ~$4<$2{
  ?$1{$5:=d($3)+0.5;$5=$5+d($4);$3=$3+i($5);}:
      {$5:=$4%3==0;?$5{$3=$3+7;}:{$3=$3-1;}}
  {$5:=$3*3;$3=$5+1;}
  $4=$4+1;
 }^$3;
}
@0()i{$0:=x10();!@3(4,$0==1,5);^0;}
"""

def run(*args):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=45)

class TypedSlotIR(unittest.TestCase):
    def test_split_only_disjoint_types_and_keep_wire_unchanged(self):
        fs=parse(SCOPES);f=fs[0];packed=niral.pack(fs)
        self.assertEqual(types(f)[5],{'d','i','b'})
        old={};ret=compact(f,old,split_slots=False)
        self.assertTrue(any(len(t)>1 for t in types(ret).values()))
        counter={};new=compact(f,counter)
        self.assertEqual(counter['split_typed_slots'],2)
        self.assertTrue(all(len(t)==1 for t in types(new).values()))
        for i,a in enumerate(f.args):self.assertEqual(types(new)[i],{a})
        self.assertEqual(niral.pack(fs),packed)
        self.assertEqual(types(f)[5],{'d','i','b'})

    def test_homogeneous_reuse_and_budget_boundaries(self):
        src='@0()i{{$0:=1;!$0;}{$0:=2;!$0;}^0;}'
        def collect(src):
            f=parse(src)[0];r={};compact(f,r);return r
        self.assertNotIn('split_typed_slots',collect(src))
        def pressure(n):
            return '@0()i{{'+''.join(f'${i}:={i};' for i in range(n))+'}{$0:=0.5;!$0;}^0;}'
        self.assertEqual(collect(pressure(511))['split_typed_slots'],1)
        r=collect(pressure(512));self.assertEqual(r['typed_slot_split_budget_fallbacks'],1);self.assertNotIn('split_typed_slots',r)
        r=collect(pressure(513));self.assertEqual(r['slot_coloring_budget_fallbacks'],1);self.assertNotIn('split_typed_slots',r)

    def test_slot_identity_independent_of_source_id_and_metadata_survives(self):
        src=SCOPES.replace('$5','$2147483647');f=parse(src)[0]
        for x in walk(f.body):
            if x.op=='var' and x.a[0]==2147483647 and x.typ=='i':x._range=(-21,34)
        r={};out=compact(f,r)
        self.assertEqual(r['split_typed_slots'],2)
        self.assertIn((-21,34),[getattr(z,'_range',None) for z in walk(out.body) if z.op=='var'])
        self.assertTrue(all(len(t)==1 for t in types(out).values()))

    def test_levels_and_single_typed_functions_are_unaffected(self):
        fs=parse(SCOPES)
        for level in ('0','1','2','s'):
            a=native_x64.generate(fs,opt=level);b=native_x64.generate(fs,opt=level,split_slots=False)
            self.assertEqual(a,b)
        fs=parse('@0()i{!x10();^0;}')
        self.assertEqual(native_x64.generate(fs),native_x64.generate(fs,split_slots=False))
        # No new ABI, platform required or source syntax; cross-compile scalar
        # Windows only. Generating a PE does not verify Windows execution.
        fs=parse('@0()i{{$1:=2.5;!$1;}{$1:=3;!$1;}^0;}')
        self.assertTrue(native_x64.generate(fs,target='windows-x64').startswith(b'MZ'))

@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower()=='x86_64','native Linux x64 runtime')
class TypedSlotRun(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.d=Path(td.name)

    def exe(self,src,split,**kw):
        r={};p=self.d/('on' if split else 'off');p.write_bytes(native_x64.generate(parse(src),opt='3',split_slots=split,report=r,**kw));p.chmod(0o755)
        return p,r

    def test_outer_mutation_loop_backedge_and_both_branches(self):
        for flag in (False,True):
            exe,r=self.exe(SCOPES,flag)
            self.assertEqual(bool(r.get('split_typed_slots')),flag)
            for argv,yes in [([],True),(['false'],False)]:
                value=4
                for j in range(5):
                    value=(value+(int(value+0.5+j) if yes else 7 if j%3==0 else -1))*3+1
                p=run(exe,*argv);self.assertEqual((p.returncode,p.stdout,p.stderr),(0,f'{value}\n'.encode(),b''))

    def test_sibling_raw_float_and_wrapping_integer_bytes(self):
        src="""@0()i{
 $0:=x5(x11(1));$1:=x0(x1($0));$2:=0;
 ~$2<x1($0){
  ?$2%16==0{$3:=x16($0,$2);x17($1,$2,$3);}:
             {$3:=x7($0,$2);x8($1,$2,$3+1);}
  $2=$2+8;
 }x6(x11(2),$1);^0;
}"""
        rng=random.Random(39);w=[]
        for bits in (0,1<<63,1,2**63+1,0x7ff0000000000000,0xfff0000000000000,0x7ff8000000004321,0x7ff0000000004321):
            w.extend([bits,2**64-1])
        w.extend(rng.getrandbits(64) for _ in range(64))
        enc=lambda seq:struct.pack('<%dQ'%len(seq),*seq)
        inp=self.d/'in';out=self.d/'out';inp.write_bytes(enc(w))
        expected=enc([v if i%2==0 else (v+1)%(1<<64) for i,v in enumerate(w)])
        for enabled in (False,True):
            exe,r=self.exe(src,enabled,prove_division_ranges=True);self.assertEqual(bool(r.get('split_typed_slots')),enabled)
            p=run(exe,inp,out);self.assertEqual((p.returncode,p.stderr),(0,b''));self.assertEqual(out.read_bytes(),expected)

    def test_early_inline_return_and_selected_branch_trap(self):
        src="""@3(ib)i{
 ?$1{$2:=x16($0,0);!$2;^i($2);}:
     {$2:=x7($0,8);!$2;^$2;}
} @0()i{$0:=x0(8);x17($0,0,19.5);!17;!@3($0,x10()==1);^0;}"""
        results=[]
        for enabled in (False,True):
            exe,r=self.exe(src,enabled)
            self.assertEqual(bool(r.get('split_typed_slots')),enabled)
            good=run(exe);bad=run(exe,'fail')
            self.assertEqual((good.returncode,good.stdout,good.stderr),(0,b'17\n19.5\n19\n',b''))
            self.assertEqual((bad.returncode,bad.stdout),(70,b'17\n'))
            results.append(bad.stderr)
        self.assertEqual(results[0],results[1]);self.assertTrue(results[0])

    def test_cli_source_packed_run_report_and_native_only_switch(self):
        s=self.d/'scope.nr';s.write_text(SCOPES);packed=self.d/'scope.nb';cli=[sys.executable,ROOT/'niral.py']
        self.assertEqual(run(*cli,'pack',s,'-o',packed).returncode,0)
        for flag in ([],['--no-split-typed-slots']):
            exes=[]
            for i,src in enumerate((s,packed)):
                exe=self.d/f'bin{i}';p=run(*cli,'build',src,'-O','3',*flag,'-o',exe)
                self.assertEqual(p.returncode,0,p.stderr);exes.append(exe.read_bytes())
                y=run(*cli,'run',src,*flag);self.assertEqual((y.returncode,y.stdout),(0,run(exe).stdout))
                rep=run(*cli,'opt-report',src,*flag)
                self.assertEqual(rep.returncode,0,rep.stderr);self.assertEqual(b'split_typed_slots' in rep.stdout,not flag)
            self.assertEqual(exes[0],exes[1])
        p=run(*cli,'build',s,'--backend','c','--no-split-typed-slots','-o',self.d/'unused')
        self.assertEqual(p.returncode,2);self.assertIn(b'direct native backend only',p.stderr)
