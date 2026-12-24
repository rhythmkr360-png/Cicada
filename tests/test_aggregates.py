"""First-class, manually released typed array/flat-record references."""
from pathlib import Path
import json,platform,shutil,subprocess,sys,tempfile,unittest
from niral import Error,Parser,Checker,Reader,pack,fmtfn,make_index
import native_x64

R=Path(__file__).resolve().parents[1]
def parse(s):
 fs=Parser(s).program();Checker(fs).check();return fs
LANG=r'''
@1(Di)d=$0[$1]
@2(id)r(idd){^r(idd)($0,$1,$1+1.0);}
@3(r(idd))d=$0[1]+$0[2]
@4(i)D{$1:=D($0);$2:=0;~$2<l($1){$1[$2]=d($2)*2.5;$2=$2+1;}^$1;}
@5(Ir(ib)DB)r(ib){$1[0]=$0[0]+i($2[0]);$1[1]=$3[0];^$1;}
@0()i{
 $0:D=@4(8);!@1($0,7);
 $1:=@2(3,3.5);!$1[0];!@3($1);
 $2:=B(3);$2[1]=T;!$2[0];!$2[1];
 $3:r(idd)=$1;$3[0]=8;!$1[0];!l($3);
 $4:=I(2);$4[0]=-9223372036854775808;!$4[0];!l($4);
 $5:=r(ib)(1,F);$4[0]=17;$6:=@5($4,$5,$0,$2);!$6[0];!$5[1];
 f($0);f($1);f($2);f($4);f($6);^0;
}
'''
ANS=b'17.5\n3\n8\nfalse\ntrue\n8\n3\n-9223372036854775808\n2\n17\nfalse\n'
class AggregateFrontend(unittest.TestCase):
 def test_structural_types_checks_and_roundtrip(self):
  fs=parse(LANG);self.assertEqual(fs[0].args,('D','i'));self.assertEqual(fs[1].ret,'r(idd)')
  self.assertEqual(fs[4].args,('I','r(ib)','D','B'))
  wire=pack(fs);g=Reader(wire).program();Checker(g).check();self.assertEqual(pack(g),wire)
  self.assertEqual(pack(parse('\n'.join(map(fmtfn,g)))),wire)
  self.assertEqual(make_index(fs),make_index(g))
  self.assertEqual(make_index(fs)[1]['runtime_ops'],[16])
  self.assertEqual(make_index(fs)[2]['runtime_ops'],[0,8,17])
  self.assertTrue(make_index(fs)[0]['may_use_runtime'])
  self.assertEqual(pack(parse('@1(ii)i=$0+$1')).hex(),'4e524c0101011105114041')
  self.assertEqual(pack(parse('@1(D)D=$0')).hex(),'4e524c0101010001060640')
 def test_bad_types_and_illegal_handle_exposure(self):
  cases=[
   '@1(D)d=$0[0] @0()i{$0:=I(1);!@1($0);^0;}',
   '@1(r(id))d=$0[1] @0()i{$0:=r(di)(0.0,1);!@1($0);^0;}',
   '@1()I=D(2)','@0()i{$0:D=I(1);^0;}','@0()i{$0:=I(1);$0=D(1);^0;}',
   '@0()i{$0:=D(1);$0[0]=1;^0;}','@0()i{$0:=I(1);$0[0]=1.0;^0;}','@0()i{$0:=B(1);$0[0]=1;^0;}',
   '@0()i{$0:=I(1);!$0[1.0];^0;}',
   '@0()i{$0:=r(id)(1,2.0);$0[1]=1;^0;}','@0()i{$0:=r(id)(1,2.0);$1:=1;!$0[$1];^0;}',
   '@0()i{$0:=r(i)(1);!$0[-1];^0;}','@0()i{$0:=r(i)(1);!$0[1];^0;}',
   '@0()i{$0:=r(id)(1);^0;}','@0()i{$0:=r(i)(1,2);^0;}','@0()i{$0:=r()(1);^0;}',
   '@0()i{$0:=r(I)(I(1));^0;}','@0()i{$0:=I(1.0);^0;}','@0()i{$0:=I(D(1));^0;}',
   '@0()i{$0:=D(1);^i($0);}','@0()i{$0:=D(1);!d($0);^0;}','@0()i{$0:=I(1);^x1($0);}',
   '@0()i{$0:=I(1);x4($0);^0;}','@0()i{$0:=I(1);!$0;^0;}','@0()i{$0:=D(1);!$0==$0;^0;}',
   '@0()i{$0:=I(1);!$0+$0;^0;}','@0()i{$0:=I(1);!-$0;^0;}',
   '@0()i{f(1);^0;}','@0()i{^l(1);}','@0()i{!1[0];^0;}','@0()I=I(1)',
  ]
  for src in cases:
   with self.subTest(src=src),self.assertRaises(Error):parse(src)
  with self.assertRaises(Error):parse('@1(r('+('i'*65)+'))i=0')
 def test_packed_adversarial_signature_types_and_nodes(self):
  ext=bytearray(pack(parse('@1(D)D=$0')))
  cases=[ext[:i] for i in range(len(ext))]
  for pos,val in [(6,8),(8,0),(8,8),(9,0),(9,255),(10,255)]:
   b=ext.copy();b[pos]=val;cases.append(b)
  b=ext.copy();b[8:10]=bytes([1,1]);cases.append(b)
  for v in [bytes([7,0]),bytes([7,65]),bytes([7,2,0]),bytes([7,1,0xfd])]:
   cases.append(ext[:8]+v+ext[9:])
  rec=bytearray(pack(parse('@1(r(id))d=$0[1]')));self.assertEqual(rec[-1],0x69)
  rec[-1]=0x6a;cases.append(rec)
  for b in cases:
   with self.subTest(hex=bytes(b).hex()),self.assertRaises(Error):Checker(Reader(bytes(b)).program()).check()
 def test_purity_validation_after_type_erasure(self):
  for k in (21,22,23):
   args='ii' if k==21 else 'iii';argv='1,x0(8),1,0,2' if k==21 else '1,x0(8),x0(8),1,0,2'
   src=f'@2()I=I(1) @1({args})i{{ $4:=@2();^l($4);}} @0()i= x{k}({argv})'
   with self.assertRaisesRegex(Error,'kernel'):parse(src)

@unittest.skipUnless(sys.platform=='linux' and platform.machine() in ('x86_64','amd64'),'native checked buffer target')
class AggregateRuntime(unittest.TestCase):
 def setUp(self):
  d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.d=Path(d.name);self.src=self.d/'typed.nr'
 def cli(self,*args,good=True):
  p=subprocess.run([sys.executable,R/'niral.py',*map(str,args)],capture_output=True,timeout=25)
  if good:self.assertEqual(p.returncode,0,p.stderr)
  return p
 def backends(self,s,answer=b'',rc=0,stderr=None):
  self.src.write_text(s);modes=[['-O0'],['-O2'],['-O3'],['-Os']]
  if shutil.which('cc'):modes.append(['--backend','c','-O3'])
  for i,flags in enumerate(modes):
   with self.subTest(flags=flags):
    exe=self.d/f'exe{i}';self.cli('build',self.src,*flags,'-o',exe)
    p=subprocess.run([exe],capture_output=True,timeout=5)
    self.assertEqual((p.returncode,p.stdout),(rc,answer),p.stderr)
    if stderr is not None:self.assertIn(stderr,p.stderr)
 def test_first_class_arrays_records_and_alias_mutation(self):
  self.backends(LANG,ANS)
  wire=self.d/'packed.nb';self.cli('pack',self.src,'-o',wire)
  a,b=self.d/'a',self.d/'b';self.cli('build',self.src,'-o',a);self.cli('build',wire,'-o',b)
  self.assertEqual(a.read_bytes(),b.read_bytes())
  self.assertEqual(native_x64.generate(parse(LANG)),a.read_bytes())
 def test_checked_count_before_offset_wrap(self):
  cases=[
   ('$0:=I(-1);',b'size out of range'),('$0:=D(8388609);',b'size out of range'),
   ('$0:=I(9223372036854775807);',b'size out of range'),
   ('$0:=D(1);!$0[2305843009213693952];',b'access out of bounds'),
   ('$0:=I(1);$0[-2305843009213693952]=10;',b'access out of bounds'),
   ('$0:=B(0);!$0[0];',b'access out of bounds'),('$0:=D(2);!$0[-1];',b'access out of bounds'),
   ('$0:=I(1);$0[1]=11;',b'access out of bounds'),
  ]
  for body,error in cases:
   with self.subTest(body=body):self.backends('@0()i{'+body+'^0;}',rc=70,stderr=error)
  self.backends('@0()i{$0:=I(8388608);$0[8388607]=99;!l($0);!$0[8388607];f($0);^0;}',b'8388608\n99\n')
 def test_stale_aliases_after_release(self):
  for body in ('!$1[0];','$1[0]=2.0;','!l($1);','f($1);'):
   self.backends('@0()i{$0:=D(1);$1:=$0;f($0);'+body+'^0;}',rc=70,stderr=b'invalid buffer handle')
  self.backends('@0()i{$0:=r(id)(1,2.0);$1:=$0;f($0);!$1[0];^0;}',rc=70,stderr=b'invalid buffer handle')
 def test_left_to_right_snapshot_and_helper_collision(self):
  code='''@2147483647(i)i{!$0;^$0;}
@1(I)I{!4;^$0;}
@0()i{
 $0:=I(6);
 $1:=r(idb)(@2147483647(1),d(@2147483647(2)),b(@2147483647(3)));
 $0[@2147483647(2)]=@2147483647(8);
 !@1($0)[@2147483647(2)];f($1);f($0);^0;
}
'''
  self.backends(code,b'1\n2\n3\n2\n8\n4\n2\n8\n')
  self.backends('@1(i)i{!$0;^$0;} @0()i{$0:=I(1);$0[@1(9)]=@1(7);^0;}',b'9\n7\n',rc=70,stderr=b'access out of bounds')
 def test_high_arity_record_layout_and_distinct_allocations(self):
  fields='idb'*21+'i';values=','.join('7' if t=='i' else '1.5' if t=='d' else 'T' for t in fields)
  s='@1()r('+fields+')=r('+fields+')('+values+') @0()i{$0:=@1();$1:=@1();$0[63]=9;!l($0);!$0[61];!$0[62];!$0[63];!$1[63];f($0);f($1);^0;}'
  self.backends(s,b'64\n1.5\ntrue\n9\n7\n')
 def test_tooling_and_useful_particle_example(self):
  literal=R/'examples/typed-particles.nr';ys=list(map(float,range(1,6)));vs=[0.]*5
  for _ in range(4):
   for i in range(5):
    vs[i]-=1.;ys[i]+=vs[i]*.25
    if ys[i]<0:ys[i]=vs[i]=0.
  expect=(''.join(f'{y:g}\n{v:g}\n' for y,v in zip(ys,vs))+f'{sum(ys):g}\n').encode()
  self.backends(literal.read_text(),expect)
  lib=self.d/'lib.nr';lib.write_text('@1(D)d=$0[0]; @2(d)D{$1:=D(1);$1[0]=$0;^$1;}')
  src=self.src;src.write_text('@0()i{$0:=@2(2.0);!@1($0);f($0);^0;}')
  wire=self.d/'merged.nb';self.cli('pack',src,'--lib',lib,'-o',wire)
  idx=json.loads(self.cli('index',wire).stdout)['symbols'];old=next(f for f in idx if f['id']==1)
  self.assertEqual(old['signature'],'@1(D)d')
  self.assertIn('@1(D)d=$0[0]',self.cli('inspect',wire,1,'--tiny').stdout.decode())
  self.assertIn('@1(D)d=$0[0]',self.cli('edit-context',wire,1,'--tiny','--runnable').stdout.decode())
  self.cli('patch',wire,1,'--expect',old['sha256'],'--expr','$0[0]*2.0')
  self.assertEqual(self.cli('run',wire).stdout,b'4\n')
  before=wire.read_bytes()
  self.assertNotEqual(self.cli('patch',wire,1,'--definition','@1(I)i=$0[0]',good=False).returncode,0)
  self.assertEqual(wire.read_bytes(),before)
  self.assertEqual(self.cli('run',src,'--lib',lib).stdout,b'2\n')
  self.cli('opt-report',wire);self.cli('stats',wire)
  old=R/'bootstrap/niral-stage1-linux-x64';dst=self.d/'stage1'
  p=subprocess.run([old,wire,dst],capture_output=True,timeout=5)
  self.assertNotEqual(p.returncode,0);self.assertFalse(dst.exists())
  for target in (['--target','windows-x64'],['--freestanding']):
   self.assertNotEqual(self.cli('build',wire,*target,'-o',dst,good=False).returncode,0)
if __name__=='__main__':unittest.main()
