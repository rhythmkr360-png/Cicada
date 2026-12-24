"""x23 compact memory contract; no raw pointers or per-worker traps."""
import json,os,platform,random,shutil,struct,subprocess,sys,unittest
import test_parallel_input as common
MASK=(1<<32)-1
def pack32(vals):return b''.join(struct.pack('<I',x&MASK) for x in vals)
def cdiv(x,m):return x//m if x>=0 else -((-x)//m)
@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine() in ('amd64','x86_64'),'Linux x64 required')
class CompactMap(unittest.TestCase):
    setUp=common.InputMap.setUp;cli=common.InputMap.cli;build=common.InputMap.build;runprog=common.InputMap.runprog
    source='''@8(iii)i{$3:=$0%7;?$3==0{^$1/2147483648;}?$3==1{^-1;}?$3==2{^4294967296;}?$3==3{^-9223372036854775808;}?$3==4{^9223372036854775807;}^$1*37+$2-$0;}
@0()i{$0:=x5(x11(1));$1:=x5(x11(2));$2:=x5(x11(3));
 !x23(8,$0,$1,x7($2,0),x7($2,8),x7($2,16));x6(x11(4),$1);x6(x11(5),$0);^0;}'''
    def hook(self):
        if not shutil.which('cc'):return None
        import test_native_pool
        h=self.d/'pool.c';h.write_text(test_native_pool.HOOK);so=self.d/'pool.so'
        subprocess.run(['cc','-O2','-shared','-fPIC',h,'-ldl','-pthread','-o',so],check=True,capture_output=True)
        return so
    def test_zero_extended_words_explicit_wrapping_and_incomplete_tail_all_abis(self):
        rng=random.Random(807);vals=[MASK,1<<31,(1<<31)-1,0,1,0xfedcba98,127,1<<31]+[rng.getrandbits(32) for _ in range(2069)]
        orig=pack32(vals)+b'\xee\xcd\xfa';marker=b'\x91'*(len(orig)+5)
        a,b,c,o,untouched=(self.d/n for n in ('in','prior','cfg','out','source'))
        a.write_bytes(orig);b.write_bytes(marker)
        for opt in ('0','1','2','3','s'):
            self.build(self.source,'-O',opt)
            for n,w,seed in [(0,64,-1),(1,64,-1),(7,1,-(1<<63)),(17,8,(1<<63)-1),(len(vals),2,-2123468499478)]:
                c.write_bytes(common.words([n,seed,w]));r=self.runprog(a,b,c,o,untouched)
                self.assertEqual((r.returncode,r.stdout,r.stderr),(0,f'{n}\n',''))
                result=pack32([v//(1<<31),-1,1<<32,-(1<<63),(1<<63)-1,v*37+seed-i,v*37+seed-i][i%7] for i,v in enumerate(vals[:n]))
                self.assertEqual(o.read_bytes(),result+marker[n*4:]);self.assertEqual(untouched.read_bytes(),orig)
    def test_largest_legal_count_reaches_the_last_four_bytes(self):
        self.build('''@1(iii)i=$0+$1+1
@0()i{$0:=x0(67108864);$1:=x0(67108864);x3($0,67108863,128);
 !x23(1,$0,$1,16777216,0,8);!x2($1,0);!x2($1,67108862);!x2($1,67108863);!x2($0,67108863);^0;}''')
        p=self.runprog();self.assertEqual((p.returncode,p.stdout,p.stderr),(0,'16777216\n1\n0\n129\n128\n',''))
    def test_all_validation_precedes_any_thread_or_write_including_empty_and_alias(self):
        self.build('''@1(iii)i=$1
@0()i{$0:=x5(x11(1));$1:=x0(x7($0,0));$2:=x0(x7($0,8));?x7($0,32)!=0{x4($1);} ?x7($0,40)!=0{x4($2);} ?x7($0,48)!=0{$2=$1;}
 !x23(1,$1,$2,x7($0,16),0,x7($0,24));x6(x11(2),$2);^0;}''')
        so=self.hook();cfg=self.d/'cfg';out=self.d/'result'
        for a,b,n,w,fi,fo,alias,error in [
            (0,0,-1,0,1,1,1,'parallel count out of range'),(0,0,16777217,64,0,0,0,'parallel count out of range'),
            (0,0,(1<<63)-1,1,0,0,0,'parallel count out of range'),(0,0,-(1<<63),64,0,0,1,'parallel count out of range'),
            (0,0,0,65,1,1,1,'parallel workers out of range'),(0,0,0,0,0,0,1,'parallel workers out of range'),
            (0,0,0,64,1,1,1,'invalid buffer handle'),(7,0,2,2,0,1,0,'parallel input buffer too short'),
            (3,4,1,64,0,0,0,'parallel input buffer too short'),(16,3,1,32,0,0,0,'buffer access out of bounds'),
            (4,4,1,1,0,1,0,'invalid buffer handle'),(0,0,0,1,0,1,0,'invalid buffer handle'),
            (0,0,0,8,0,0,1,'parallel input and output must be distinct'),(4,4,1,64,0,0,1,'parallel input and output must be distinct')]:
            out.unlink(missing_ok=True);cfg.write_bytes(common.words([a,b,n,w,fi,fo,alias]))
            q=self.runprog(cfg,out,env={**os.environ,**({'LD_PRELOAD':str(so)} if so else {})})
            self.assertEqual((q.returncode,q.stdout),(70,''));self.assertIn('Niral trap: '+error,q.stderr);self.assertFalse(out.exists())
            if so:self.assertIn('POOL 0 0 0 0 0 0 0 0 0 0 0 ',q.stderr)
    def test_operand_order_packed_target_purity_and_caller_nesting(self):
        self.nr.write_text('''@3(i)i{!$0;^$0;}
@4(iii)i=$1+$0+$2
@0()i{$0:=x0(8);$1:=x0(8);$2:=x0(8);x8($0,0,-1);!x23(4,@3($0),@3($1),@3(2),@3(-9),@3(5));!x23(4,$1,$2,2,x23(4,$0,$1,2,1,3),8);!x7($2,0);^0;}''')
        nb=self.d/'s.nb';self.cli('pack',self.nr,'-o',nb);self.cli('build',nb,'-o',self.exe)
        row={v['id']:v for v in json.loads(self.cli('index',nb).stdout)['symbols']}
        self.assertIn(4,row[0]['calls']);self.assertIn(23,row[0]['runtime_ops']);self.assertIn('x23(4',self.cli('edit-context',nb,'4').stdout)
        q=self.runprog(env={**os.environ,'PATH':'','PYTHONHOME':'/missing'});self.assertEqual((q.returncode,q.stdout,q.stderr),(0,'1\n2\n2\n-9\n5\n2\n2\n17179869186\n',''))
        for opts in [('--backend','c'),('--target','windows-x64'),('--freestanding',)]:
            self.assertIn('x23 parallel map requires',self.cli('build',nb,'-o',self.exe,*opts,ok=False).stderr)
        self.assertIn('x23 parallel map requires',self.cli('emit-c',nb,'-o',self.d/'no.c',ok=False).stderr)
        for k,why in [('@4(ii)i=1','(iii)i'),('@4(iii)i=@6($0) @6(i)i=x2($0,0)','effect'),('@4(iii)i=$1/$0','positive literal'),('@4(iii)i{?F{x4($1);}^0;}','effect'),('@4(iii)i=@4($1,$0,$2)','recursive'),('@4(iii)i=i(d($2))','floating-point'),('@4(iii)i=x22(6,$0,$1,1,0,1) @6(iii)i=0','effect')]:
            self.nr.write_text(k+'\n@0()i{^x23(4,1,2,0,1,1);}')
            msg=self.cli('check',self.nr,ok=False).stderr;self.assertIn('x23',msg);self.assertIn(why,msg)
        self.nr.write_text('@4(iii)i=0 @0()i{$0:=4;^x23($0,1,2,1,0,2);}')
        self.assertIn('literal function ID',self.cli('check',self.nr,ok=False).stderr)
    def test_shared_pool_switches_width_without_stale_or_overlapping_writes(self):
        self.build('''@4(iii)i=$1/2147483648*9+$1*13+$0+$2
@6(ii)i=($1-512)*8589934592+$0*9876543
@0()i{$0:=x5(x11(1));$1:=x0(8193*8);$2:=x0(8193*8);$3:=x0(8193*4+3);$4:=0;
 ~$4<9{$5:=8191+$4%3;$6:=2+$4%7;
  x21(6,$1,$5,$4,$6);x23(4,$0,$3,$5,$4,$6);x22(4,$1,$2,$5,$4,$6);
  $7:=0;$8:=0;~$7<$5{$8=$8*31+x7($2,$7*8)+x2($3,$7*4+3);$7=$7+1;}!$8;
  x23(4,$0,$3,$5,-$4,$6);
  x4($1);$1=x0(8193*8);x13($2,8193*8);$4=$4+1;
 }x6(x11(2),$3);x6(x11(3),$0);^0;}''')
        vals=[(i*2654435761+2992830799)&MASK for i in range(8193)]
        a,b,c=(self.d/x for x in ('input','output','unchanged'));a.write_bytes(pack32(vals));want=[];out=bytearray(8193*4+3)
        for j in range(9):
            h=0;n=8191+j%3
            for i,v in enumerate(vals[:n]):
                old=(j-512)*8589934592+i*9876543
                wide=common.signed(cdiv(old,1<<31)*9+old*13+i+j);small=(v//(1<<31)*9+v*13+i+j)&MASK
                h=common.signed(h*31+wide+(small>>24));struct.pack_into('<I',out,i*4,(small-2*j)&MASK)
            want.append(h)
        so=self.hook()
        for fault in (['','2','3','5','6'] if so else ['']):
            env={**os.environ,**({'LD_PRELOAD':str(so),'POOL_HOOK':fault} if fault else {})}
            q=self.runprog(a,b,c,env=env);self.assertEqual((q.returncode,q.stdout),(0,''.join(f'{h}\n' for h in want)),q.stderr)
            self.assertEqual(b.read_bytes(),out);self.assertEqual(c.read_bytes(),a.read_bytes())
            if fault:self.assertTrue(q.stderr.startswith('POOL '),q.stderr)
