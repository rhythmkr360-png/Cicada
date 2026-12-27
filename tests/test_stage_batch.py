"""Compile through the public CLI, exercise the same scoped host as the demo."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
NODE=shutil.which('node')
DECLS=''':names
@70:clear(r:d,g:d,b:d,a:d)i=extern("cicada.browser","clear")
@71:circle(x:d,y:d,z:d,r:d,g:d,b:d,a:d)i=extern("cicada.browser","circle")
@72:rect(x:d,y:d,w:d,h:d,r:d,g:d,b:d,a:d)i=extern("cicada.browser","rect")
@73:line(x:d,y:d,u:d,v:d,w:d,r:d,g:d,b:d,a:d)i=extern("cicada.browser","line")
'''
class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.p=Path(self.temp.name)
    def compile(self,frame,init='0',event='0',result=True,flags=('--web-stage-batch','--ui-prelude'),source=None):
        source=source or DECLS+'@1:init()i'+('='+init if not init.startswith('{') else init)+'\n@2:event(id,k)i='+event+'\n@3:frame(t:d,dt:d,w:d,h:d,x:d,y:d,down:b)i{'+frame+'}\n'
        inp=self.p/'case.cicada';out=self.p/'case.wasm';inp.write_text(source)
        cmd=[sys.executable,ROOT/'cicada.py','wasm',inp,*flags,'--export','init','--export','event','--export','frame','-o',out]
        r=subprocess.run(cmd,capture_output=True,timeout=35);self.assertEqual(r.returncode,0 if result else 2,r.stderr)
        return out
    def js(self,body):
        head="""
import assert from 'node:assert/strict';import fs from 'node:fs';import {pathToFileURL} from 'node:url';
const root=pathToFileURL(process.argv[3]+'/').href;
const {mountUI}=await import(root+'web/cicada-ui.mjs'),{fixture}=await import(root+'tests/stage_mock.mjs');
const bytes=fs.readFileSync(process.argv[2]),mod=new WebAssembly.Module(bytes);
const f=fixture(),errs=[],opts={canvas:f.canvas,state:[0n],onError:e=>errs.push(e)};
const open=()=>mountUI(f.root,mod,opts),draws=()=>f.calls.filter(x=>x[0]==='fillRect').length;
"""
        r=subprocess.run([NODE,'--input-type=module','-',self.p/'case.wasm',ROOT],input=(head+body).encode(),capture_output=True,timeout=35)
        self.assertEqual(r.returncode,0,r.stderr.decode())
    def test_target_validation_and_legacy_binaries(self):
        p=self.compile('^0;');p.write_bytes(b'prior')
        for flags in [('--web-stage-batch','--web-compact'),('--web-stage-batch','--web-arrays'),('--web-stage-batch','--web-opt-ranges')]:
            self.compile('^0;',flags=flags,result=False);self.assertEqual(p.read_bytes(),b'prior')
        for switch,file in [('--web-stage','loom.wasm'),('--web-stage-batch','loom-batch.wasm')]:
            self.compile('',source=(ROOT/'examples/web-light-loom/loom.cicada').read_text(),flags=(switch,'--ui-prelude'))
            self.assertEqual(p.read_bytes(),(ROOT/'examples/web-light-loom'/file).read_bytes())
    @unittest.skipUnless(NODE,'Node required')
    def test_record_boundaries_and_cross_instance_isolation(self):
        for n in (0,1,767,768,769,1537,8192):
            with self.subTest(n=n):
                self.compile('for j in '+str(n)+'{rect(d(j),0.0,2.0,1.0,2.0,3.0,4.0,0.5);}^0;')
                self.js("""
assert.deepEqual(WebAssembly.Module.imports(mod).filter(x=>x.module==='cicada.browser'),[]);
assert.equal(WebAssembly.Module.customSections(mod,'cicada.stage-batch.v1').length,1);
assert.equal(WebAssembly.Module.customSections(mod,'cicada.stage.v1').length,0);
const a=await open();assert.equal(a.readBuffer,undefined);assert.equal(a.instance,undefined);
const g=fixture(),b=await mountUI(g.root,mod,{canvas:g.canvas});const patches=f.calls.filter(c=>c[0]==='fillRect');assert.equal(patches.length,"""+str(n)+""");assert(patches.every((c,i)=>c[1]===i));
f.step(10);assert.equal(draws(),patches.length*2);assert.equal(g.calls.filter(c=>c[0]==='fillRect').length,patches.length);
a.destroy();b.destroy();assert.equal(f.pending.size,0);assert.deepEqual(errs,[]);""")
    @unittest.skipUnless(NODE,'Node required')
    def test_status_clamps_order_and_ui_observation_barrier(self):
        self.compile('a:=circle(0.0,0.0,-1.0,0.0,0.0,0.0,1.0); b:=line(0.0,0.0,1.0,1.0,0.0,3.0,4.0,5.0,1.0); c:=clear(0.0/0.0,0.0,2.0,1.0); z:=rect(-1000001.0,1.0,1.0,1.0,1.0,2.0,3.0,1.0); ?a+b+c+z!=-4:^9; q:=rect(1.0,1.0,2.0,3.0,-40.0,1.5,300.0,0.5); display(5,1.0,0); circle(1.0,1.0,1.5,1.0,2.0,3.0,0.7); ^q;')
        self.js("""
const trace=[];f.ctx.fillRect=(...a)=>trace.push(['rect',f.ctx.fillStyle,f.counter.textContent]);f.ctx.fill=()=>trace.push(['circle',f.ctx.fillStyle,f.counter.textContent]);
const a=await open();assert.deepEqual(trace,[['rect','rgba(0, 1.5, 255, 0.5)',''],['circle','rgba(1, 2, 3, 0.7)','1']]);a.destroy();""")
    @unittest.skipUnless(NODE,'Node required')
    def test_traps_budget_and_failed_frame_preserve_prefix_and_cleanup(self):
        cases=[
          ('rect(1.0,2.0,3.0,4.0,5.0,6.0,7.0,1.0);^1/(i(t)+i(dt));','zero',1),
          ('rect(1.0,2.0,3.0,4.0,5.0,6.0,7.0,1.0);^7;','status 7',1),
          ('for j in 8192{rect(d(j),0.0,2.0,1.0,2.0,3.0,4.0,0.5);}^clear(0.0,0.0,0.0,1.0);','draw limit',8192),
          ('for j in 8192{circle(0.0,0.0,-1.0,1.0,2.0,3.0,1.0);}^clear(0.0,0.0,0.0,1.0);','draw limit',0),
        ]
        for src,msg,count in cases:
            with self.subTest(msg=msg,count=count):
                self.compile(src);self.js('await assert.rejects(open,e=>e.message.includes('+json.dumps(msg)+'));assert.equal(draws(),'+str(count)+');assert.equal(f.pending.size,0);assert.equal(f.canvas.listenerCount,0);')
    @unittest.skipUnless(NODE,'Node required')
    def test_reentrant_and_detached_during_replay_stop_remaining(self):
        self.compile('for j in 769{rect(d(j),0.0,2.0,1.0,2.0,3.0,4.0,0.5);}^0;',event='display(5,9.0,0)')
        self.js("""
const a=await open(),g=fixture();let count=0;f.ctx.fillRect=()=>{++count;f.n.fire('input');assert.throws(()=>a.destroy(),/during a handler/);if(count===19)g.root.append(f.canvas);};
f.step(10);assert.equal(count,19);assert.equal(a.mounted,false);assert.equal(f.counter.textContent,'');assert.equal(f.pending.size,0);assert.match(errs[0].message,/no longer in its mount/);""")
        for init,event in [('clear(0.0,0.0,0.0,1.0)','0'),('0','clear(0.0,0.0,0.0,1.0)')]:
            self.compile('^0;',init=init,event=event)
            self.js('await assert.rejects(open,/drawing outside frame/);assert.equal(draws(),0);' if init!='0' else
                    "const a=await open();f.n.fire('input');assert(!a.mounted);assert.match(errs[0].message,/drawing outside frame/);assert.equal(draws(),0);")
    @unittest.skipUnless(NODE,'Node required')
    def test_host_fault_not_replayed_and_ignored_invalid_record_has_no_effect(self):
        self.compile('for j in 770{circle(0.0,0.0,-1.0,1.0,2.0,3.0,1.0);rect(d(j),0.0,2.0,1.0,2.0,3.0,4.0,0.5);}^0;')
        self.js("""
let n=0;f.ctx.fillRect=()=>{if(++n===4)throw Error('fixture Canvas fault');};
await assert.rejects(open,/fixture Canvas fault/);assert.equal(n,4);assert.equal(f.calls.filter(c=>c[0]==='arc').length,0);assert.equal(f.pending.size,0);
f.ctx.fillRect=()=>n++;const a=await open();assert.equal(n,774);a.destroy();""")
    @unittest.skipUnless(NODE,'Node required')
    def test_packed_and_separately_linked_draw_helper(self):
        import niral as nr
        import wasm_backend as wb
        source=DECLS+'@1:init()i=0\n@2:event(id,k)i=0\n@3:frame(t:d,dt:d,w:d,h:d,x:d,y:d,down:b)i=rect(x,y,w,h,0.0,2.0,3.0,1.0)'
        p=self.p;src=p/'code.cicada';src.write_bytes(nr.pack(wb.ui_source(source.encode())))
        run=lambda *a:subprocess.run([sys.executable,ROOT/'cicada.py',*a],capture_output=True,timeout=35)
        flags=['--web-stage-batch','--ui-init','f1','--ui-event','f2','--stage-frame','f3','--export','@1','--export','@2','--export','@3','-o',p/'case.wasm']
        a=run('wasm',src,*flags);self.assertEqual(a.returncode,0,a.stderr);self.js('const a=await open();assert.equal(draws(),1);a.destroy();')
        (p/'app.cicada').write_text(':names\n:use draw;\n@1:init()i=0\n@2:event(id,k)i=0\n@3:frame(t:d,dt:d,w:d,h:d,x:d,y:d,down:b)i=draw.box(w,h)')
        (p/'draw.cicada').write_text(DECLS+'@1:box(w:d,h:d)i=rect(0.0,0.0,w,h,2.0,3.0,4.0,0.5)')
        project=p/'scene.nproj';project.write_text(json.dumps({'format':1,'packages':{},'modules':{'app':{'id':0,'file':'app.cicada'},'draw':{'id':1,'file':'draw.cicada','exports':{'box':1}}}}))
        for argv in [('lock',project,'--target','wasm'),('wasm',project,'--web-stage-batch','--export','init','--export','event','--export','frame','-o',p/'case.wasm')]:
            a=run(*argv);self.assertEqual(a.returncode,0,a.stderr)
        self.js('const a=await open();assert.equal(draws(),1);a.destroy();')
    @unittest.skipUnless(NODE,'Node required')
    def test_host_rejects_bad_lengths_tags_and_nonlocal_memory(self):
        self.compile('^0;'); self.js("""
const {openDrawPacket}=await import(root+'web/cicada-stage-batch.mjs');
const fake={clear:()=>0n,line:()=>0n,circle:()=>0n,rect:()=>0n},fresh=()=>openDrawPacket(fake,()=>{});
assert.throws(()=>fresh().flush(0),/outside frame/);
for(const memory of [new WebAssembly.Memory({initial:2}),new WebAssembly.Memory({initial:1,maximum:1,shared:true})])assert.throws(()=>fresh().bind(memory),/private/);
for(const [n,tag,msg] of [[769,1,/length/],[1,9,/opcode/]]){
 const d=fresh(),m=new WebAssembly.Memory({initial:1,maximum:1});d.bind(m);const u=new Uint32Array(m.buffer);
 assert.throws(()=>d.around(()=>{u[0]=n;u[4]=tag;})(),msg);}
for(const growth of [0,1]){
 const d=fresh(),m=new WebAssembly.Memory({initial:1,maximum:2});d.bind(m);assert.throws(()=>d.around(()=>m.grow(growth))(),/memory changed/);}
const seen=[],d=openDrawPacket({...fake,clear:(...a)=>{seen.push(a);return a.every(Number.isFinite)?0n:-1n;}},()=>{}),m=new WebAssembly.Memory({initial:1,maximum:1});d.bind(m);
const u=new Uint32Array(m.buffer),v=new Float64Array(m.buffer);
assert.throws(()=>d.around(()=>{u[0]=2;u[4]=1;u[24]=1;v[13]=NaN;d.flush(0);})(),/payload/);assert.equal(seen.length,2);
assert.throws(()=>fresh().flush(0),/outside frame/);
const renamed=Buffer.from(bytes);const marker=Buffer.from('cicada.packet'),i=renamed.indexOf(marker);assert(i>=0);renamed.set(Buffer.from('cicada.hidden'),i);await assert.rejects(()=>mountUI(f.root,renamed,opts),/Unsupported Cicada UI import/);""")
