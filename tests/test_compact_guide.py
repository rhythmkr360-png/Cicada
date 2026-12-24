"""The short AI guide changes prompts, never the source or guard envelope."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import ai_context as ac
import compact_guide as cg
import niral as nr

ROOT=Path(__file__).resolve().parents[1]
class CompactGuideTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.p=Path(d.name)/'edit.nr'
    def cli(self,*args,code=0):
        p=subprocess.run([sys.executable,ROOT/'cicada.py',*args],capture_output=True,timeout=30)
        self.assertEqual(p.returncode,code,p.stderr.decode());return p.stdout
    def packets(self,src,target='work',mode='slice',ownership='checked'):
        self.p.write_text(src);c=ac.Context(nr,[self.p],ownership);args=(mode,c.targets([target]),'interface')
        return c,c.packet(*args),c.packet(*args,guide='compact')
    def guide(self,packet):
        return cg.render(packet,nr.Parser,ac.model_card,ac.OWNERSHIP)
    def test_model_only_scope_sources_snapshot_and_exact_fallback(self):
        _,old,new=self.packets(':names\n@1:work(v:I)i=find j in l(v):v[j]<0\n@2:ignored(v:I)I=scan acc=0,j in l(v):v[j]+acc\n')
        self.assertEqual({k:v for k,v in new.items() if k!='model_text'},
                         {k:v for k,v in old.items() if k!='model_text'})
        g=self.guide(new);self.assertIn('miss=-1',g);self.assertIn('first true',g);self.assertNotIn('scan',g)
        self.assertIn('Bounds-checked',g);self.assertIn('borrowed',g);self.assertIn('no loan escapes',g)
        self.assertIn('--guide full',new['model_text']);self.assertNotIn(new['snapshot_sha256'],new['model_text'])
        self.assertEqual(new['model_text'].count(self.p.name),1)
        self.assertIn('@1:work(v:I)i=find j in l(v):v[j]<0',new['model_text'])
    def test_contextual_words_not_english_substrings(self):
        _,_,new=self.packets(':names\n# filter j in n:P:E; scan acc and top j in n:j\n@1:work(n:i)i{filter:=n;scan:=n;^filter+scan;}')
        g=self.guide(new)
        self.assertNotIn('filter',g);self.assertNotIn('scan',g);self.assertNotIn('score',g)
        self.assertNotIn('fresh array',g);self.assertNotIn('bounds once',g)
    def test_typed_allocations_length_ownership_and_effects(self):
        _,_,q=self.packets(':names\n@1:work(v:I)i{using a:=I(2);using good:I=filter j in l(v):v[j]>=0:v[j];using b2:I=scan a2=0,j in l(good):a2+good[j];!l(a),l(b2);^0;}')
        g=self.guide(q)
        for term in ('I(n): fresh array','Negative array lengths trap','P:b once/index','E only if true','n scratch','seeds before n','updated acc/index','print in order','scope exit/return','no rebind/manual drop','exclusive'):
            self.assertIn(term,g)
        self.assertIn('possible print/argc',q['model_text']);self.assertIn('external tests separate',q['model_text'])
        _,_,p=self.packets(':names @1:work()i{out:=I(3);!out[1];f(out);^0;}')
        self.assertIn('negative n traps',self.guide(p));self.assertIn('f release',self.guide(p))
    def test_transforms_keep_order_identity_aliasing_and_float_edge_cases(self):
        _,_,q=self.packets(''':names
@1:work(v:D)D{
 using a:D=sort of v; using b2:D=unique of v;
 using c:D=reverse of b2; using z:D=zip x,y in v,v:x-y;
 ^a;
}
''')
        g=self.guide(q)
        for term in ('named inputs retained','fresh typed','Stable ascending','NaNs last','signed zeros tie','original bits/order','keep first equal','NaNs one class','same scalar array type','stop at shorter','read x then y','E once/pair','later reads see writes'):
            self.assertIn(term,g)
        _,_,q=self.packets(':names @1:work(v:I)I=unique of v')
        self.assertNotIn('NaNs',self.guide(q));self.assertIn('sorted distinct',self.guide(q))
        _,_,q=self.packets(':names @<i:1,d:2>:work(v:a)a=unique of v',target='work.d')
        self.assertIn('NaNs one class',self.guide(q))
    def test_unknown_forms_and_shortcuts_use_full_model_card(self):
        _,_,q=self.packets(':names @1:work(n:i)i=find j in n:j==1')
        for key in ('forms','shortcuts'):
            with self.subTest(key=key):
                unit=dict(q['units'][0]);unit[key]=list(unit.get(key,[]))+['new_compiler_form']
                report={**q,'units':[unit]}
                self.assertEqual(self.guide(report),ac.model_card(report))
        with patch('declarative.card',return_value='new versioned rule intact'):
            report={**q,'units':[{**q['units'][0],'forms':['future_syntax']}]}
            self.assertIn('new versioned rule intact',self.guide(report))
    def test_no_card_manual_and_packed(self):
        c,_,q=self.packets(':names @1:work(n:i)i=n+1',ownership='manual',mode='whole')
        self.assertIn(ac.OWNERSHIP['manual'],self.guide(q))
        blank=c.packet('whole',c.targets(['work']),'interface',False,guide='compact')
        self.assertEqual(self.guide(blank),ac.OWNERSHIP['manual'])
        wire=self.p.with_suffix('.nb')
        self.cli('pack',self.p,'-o',wire);packed=ac.Context(nr,[wire],'manual')
        q=packed.packet('whole',set(),'interface',guide='compact')
        self.assertIn('Packed canonical projection',q['model_text'])
        self.assertIn('$N slots',q['model_text'])
    def test_cli_auto_metric_full_fallback_and_stale_fragment_rejected(self):
        self.p.write_text(':names @1:work(v:I)i=find j in l(v):v[j]==4\n@2:extra(n:i)i=n+7\n')
        flags=['ai-context',self.p,'--target','work','--ownership','checked','--json']
        default=json.loads(self.cli(*flags));compact=json.loads(self.cli(*flags,'--model-payload'))
        full=json.loads(self.cli(*flags,'--model-payload','--guide','full','--expect-context',compact['snapshot_sha256']))
        self.assertEqual(default['snapshot_sha256'],full['snapshot_sha256'])
        self.assertEqual(self.cli('ai-context',self.p,'--target','work','--ownership','checked','--mode','whole'),
                         self.cli('ai-context',self.p,'--target','work','--ownership','checked','--mode','whole','--guide','compact'))
        allm=[json.loads(self.cli(*flags,'--mode',mode,'--model-payload')) for mode in ('focused','whole')]
        self.assertEqual(len(compact['model_text'].encode()),min(len(q['model_text'].encode()) for q in allm))
        args=['patch',self.p,'work','--ownership','checked','--expect-context',compact['snapshot_sha256'],
              '--expect',compact['targets'][0]['sha256'],'--replace','["v[j]==4","v[j]==5"]']
        self.cli(*args);self.assertIn('v[j]==5',self.p.read_text());self.cli(*args,code=2)
        self.cli(*flags,'--guide','full','--expect-context',compact['snapshot_sha256'],code=2)

if __name__=='__main__':unittest.main()
