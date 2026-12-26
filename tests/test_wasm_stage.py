"""Compiled stage ABI, host isolation, RAF policy, clean-up and exact primitives."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
NODE=shutil.which('node')
GOOD=''':names
@90:line(x:d,y:d,a:d,b:d,z:d,r:d,g:d,c:d,l:d)i=extern("cicada.browser","line")
@91:play(on:b)i=extern("cicada.stage","play")
@1:init()i{remember(0,0);^play(flag(2));}
@2:event(id,k)i{remember(0,memory(0)+1);display(5,d(memory(0)),0);^play(flag(2));}
@3:frame(t:d,dt:d,w:d,h:d,x:d,y:d,down:b)i{
 display(3,t,3);display(4,dt,3);display(6,w,1);
 ^line(x,y,w,h,1.0+d(i(down)),0.0,5.0,9.0,1.0);
}
'''

class StageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name);self.src=self.path/'case.cicada';self.wasm=self.path/'case.wasm'
    def cli(self,src=GOOD,flags=('--web-stage','--ui-prelude'),ok=True):
        self.src.write_text(src)
        p=subprocess.run([sys.executable,ROOT/'cicada.py','wasm',self.src,*flags,'-o',self.wasm],capture_output=True,timeout=30)
        self.assertEqual(p.returncode,0 if ok else 2,(src,p.stderr));return p
    def js(self,body):
        pre="""
import assert from 'node:assert/strict';import fs from 'node:fs';import {pathToFileURL} from 'node:url';
const {mountUI}=await import(pathToFileURL(process.argv[3]+'/web/cicada-ui.mjs').href);
const {fixture}=await import(pathToFileURL(process.argv[3]+'/tests/stage_mock.mjs').href);
const bytes=fs.readFileSync(process.argv[2]),mod=new WebAssembly.Module(bytes),f=fixture(),errors=[];
const options={canvas:f.canvas,state:[0n],onError:e=>errors.push(e)};
"""
        p=subprocess.run([NODE,'--input-type=module','-',self.wasm,ROOT],input=(pre+body).encode(),capture_output=True,timeout=35)
        self.assertEqual(p.returncode,0,(p.stdout,p.stderr))
    def test_opt_in_handlers_primitives_atomic_errors(self):
        self.cli();self.wasm.write_bytes(b'prior')
        for source,flags in [
          (GOOD,('--browser','--web-ui','--ui-prelude')),(GOOD,('--web-ui','--ui-prelude')),
          (GOOD,('--web-stage','--web-arrays','--ui-prelude')),(GOOD,('--web-stage','--web-compact','--ui-prelude')),
          (GOOD,('--web-stage','--ui-prelude','--export','init','--export','event')),
          (GOOD.replace('dt:d','dt:i'),('--web-stage','--ui-prelude')),
          (GOOD.replace('extern("cicada.browser","line")','extern("cicada.browser","image_url")'),('--web-stage','--ui-prelude')),
          (GOOD.replace('play(on:b)','play(on:i)'),('--web-stage','--ui-prelude')),
          (GOOD.replace('"cicada.stage","play"','"native.lib","play"'),('--web-stage','--ui-prelude')),
          (':names @1:frame()i=0',('--stage-frame','frame')),
          (GOOD.replace('@1:init()i{','@1:init()i{!1;'),('--web-stage','--ui-prelude'))]:
            with self.subTest(flags=flags,src=source[:61]):
                self.cli(source,flags,False);self.assertEqual(self.wasm.read_bytes(),b'prior')
    @unittest.skipUnless(NODE,'Node required')
    def test_clicked_motion_hidden_reduce_restore_pointer_resize_and_shutdown(self):
        self.cli();self.js("""
const c=await mountUI(f.root,mod,options);
assert.equal(c.mounted,true);assert.equal(f.time.textContent,'0.000');assert.equal(f.pending.size,1);assert.equal(f.canvas.width,200);
f.step(1000);f.step(1016);assert.equal(f.time.textContent,'0.016');
f.step(2016);assert.equal(f.delta.textContent,'0.050');
f.toggle.checked=false;f.toggle.fire('change');f.step(3000);assert.equal(f.time.textContent,'0.066');assert.equal(f.pending.size,0);
f.fire('pointerdown',40,35,8);f.fire('pointermove',80,45,9);assert.equal(f.pending.size,1);f.step(4000);
assert.deepEqual(f.calls.filter(x=>x[0]==='moveTo').at(-1),['moveTo',20,25]);assert.equal(f.ctx.lineWidth,2);
f.fire('pointercancel',40,35,8);f.step(4100);assert.equal(f.ctx.lineWidth,1);
f.resize(100000,50000);f.step(4200);assert.equal(f.width.textContent,'32768.0');assert(f.canvas.width*f.canvas.height<=4194304);
f.toggle.checked=true;f.toggle.fire('change');f.step(5000);assert.equal(f.delta.textContent,'0.000');f.step(5020);assert.equal(f.delta.textContent,'0.020');
f.doc.hidden=true;f.doc.fire('visibilitychange');assert.equal(f.pending.size,0);f.killed.at(-1)(8000);assert.equal(f.pending.size,0);
f.doc.hidden=false;f.doc.fire('visibilitychange');f.step(9000);assert.equal(f.delta.textContent,'0.000');
f.pref.matches=true;f.pref.fire('change');f.step(9100);assert.equal(f.pending.size,0);f.n.fire('input');f.n.fire('input');assert.equal(f.pending.size,1);f.step(11000);assert.equal(f.pending.size,0);
f.pref.matches=false;f.pref.fire('change');f.step(12000);assert.equal(f.delta.textContent,'0.000');f.step(12010);assert.equal(f.delta.textContent,'0.010');
const stale=[...f.pending.values()][0];c.destroy();c.destroy();stale(14000);assert.equal(f.pending.size,0);assert.equal(f.canvas.listenerCount+f.n.listenerCount+f.doc.listenerCount+f.pref.listenerCount+f.win.listenerCount,0);
assert.equal(f.canvas.observer.off,true);assert.deepEqual(errors,[]);
""")
    @unittest.skipUnless(NODE,'Node required')
    def test_canvas_isolation_scope_reentry_and_detachment(self):
        self.cli();self.js("""
const g=fixture();await assert.rejects(()=>mountUI(f.root,mod,{...options,canvas:g.canvas}),/descendant/);
await assert.rejects(()=>mountUI(f.root,mod,{...options,canvas:f.n}),/descendant/);
await assert.rejects(()=>mountUI(f.root,mod,{...options,buffers:[]}),/scalar state/);
await assert.rejects(()=>mountUI(f.root,mod,{state:[0n]}),/ambiguous/);
const aa=await mountUI(f.root,mod,options),bb=await mountUI(g.root,mod,{canvas:g.canvas,state:[0n]});
await assert.rejects(()=>mountUI(f.root,mod,options),/already mounted/);
f.ctx.stroke=()=>{f.n.fire('input');assert.throws(()=>aa.destroy(),/handler/);};f.step(10);assert.equal(f.counter.textContent,'');f.n.fire('input');assert.equal(f.counter.textContent,'1');assert.equal(g.counter.textContent,'');
g.root.append(f.canvas);f.step(20);assert(!aa.mounted);assert.equal(errors.length,1);assert.match(errors[0].message,/no longer in its mount/);assert.equal(f.pending.size,0);assert.equal(f.n.listenerCount,0);assert(bb.mounted);
f.root.append(f.canvas);f.ctx.stroke=()=>{};const again=await mountUI(f.root,mod,options);again.destroy();bb.destroy();
""")
    @unittest.skipUnless(NODE,'Node required')
    def test_frame_status_primitive_failures_traps_and_cleanup(self):
        for source,message in [
          (GOOD.replace('^line(x,y','^line(0.0/0.0,y'), 'status -1'),(GOOD.replace('^line(x,y','^line(1000001.0,y'),'status -1'),
          (GOOD.replace('1.0+d(i(down))','-1.0'),'status -1'),
          (GOOD.replace('^line(x,y','play(F);^line(x,y'),'cannot change its clock'),
          (GOOD.replace('^play(flag(2));}', '^line(0.0,0.0,1.0,1.0,1.0,0.0,0.0,0.0,1.0);}'),'drawing outside frame'),
          (GOOD.replace('display(3,t,3);','drop:=1/(i(t)+i(dt));display(3,t,3);'),'zero')]:
            with self.subTest(message=message):
                self.cli(source);self.js('await assert.rejects(()=>mountUI(f.root,mod,options),e=>e.message.includes('+json.dumps(message)+'));assert.equal(f.pending.size,0);assert.equal(f.canvas.listenerCount+f.n.listenerCount,0);assert.equal(f.calls.filter(c=>c[0]==="stroke").length,0);')
        self.cli(GOOD.replace('^line(x,y','for j in 8192{line(x,y,w,h,1.0,0.0,5.0,9.0,1.0); } ^line(x,y'));self.js("await assert.rejects(()=>mountUI(f.root,mod,options),/draw limit/);assert.equal(f.pending.size,0);")
    @unittest.skipUnless(NODE,'Node required')
    def test_frame_traps_after_mount_releases_claims_stale_clock_and_hidden_boot(self):
        src=GOOD.replace('display(3,t,3);','?t>0.01:^7;display(3,t,3);')
        self.cli(src);self.js("""
f.doc.hidden=true;const a=await mountUI(f.root,mod,options);assert.equal(f.pending.size,0);assert.equal(f.calls.length,0);
f.doc.hidden=false;f.doc.fire('visibilitychange');f.step(4000);const stale=[...f.pending.values()][0];f.step(4016);assert.equal(errors.length,1);assert.match(errors[0].message,/status 7/);assert.equal(a.mounted,false);stale(7000);assert.equal(f.pending.size,0);assert.equal(f.canvas.listenerCount,0);
const b=await mountUI(f.root,mod,options);b.destroy();
""")
    @unittest.skipUnless(NODE,'Node required')
    def test_direct_cli_prebuilt_demo_stable_legacy_binaries_and_packed(self):
        import niral as nr
        import wasm_backend as wb
        demo=ROOT/'examples/web-light-loom'
        p=subprocess.run([sys.executable,ROOT/'cicada.py','wasm',demo/'loom.cicada','--web-stage','--ui-prelude','--export','init','--export','event','--export','frame','-o',self.wasm],capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(self.wasm.read_bytes(),(demo/'loom.wasm').read_bytes())
        funcs=wb.ui_source(GOOD.encode());self.src.write_bytes(nr.pack(funcs))
        p=subprocess.run([sys.executable,ROOT/'cicada.py','wasm',self.src,'--web-stage','--ui-init','f1','--ui-event','f2','--stage-frame','f3',
            '--export','@1','--export','@2','--export','@3','-o',self.wasm],capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr);self.js("""
assert.deepEqual(JSON.parse(new TextDecoder().decode(WebAssembly.Module.customSections(mod,'cicada.stage.v1')[0])),{init:'f1',event:'f2',frame:'f3'});assert.equal(WebAssembly.Module.customSections(mod,'cicada.ui.v1').length,0);
const c=await mountUI(f.root,mod,options);f.step(10);c.destroy();
""")
        # Existing target output is unchanged for the original animation and form app.
        for app,source,flags in [('browser-animation','orbits',['--browser','--export','frame','--export','ease']),('web-bill','split',['--web-ui','--ui-prelude','--export','init','--export','event'])]:
            e=ROOT/'examples'/app;p=subprocess.run([sys.executable,ROOT/'cicada.py','wasm',e/(source+'.cicada'),*flags,'-o',self.wasm],capture_output=True)
            self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(self.wasm.read_bytes(),(e/(source+'.wasm')).read_bytes())
    @unittest.skipUnless(NODE,'Node required')
    def test_project_lock_and_separate_render_module(self):
        (self.path/'app.cicada').write_text(':names\n:use art;\n@1:init()i=0\n@2:event(id,k)i=0\n@3:frame(t:d,dt:d,w:d,h:d,x:d,y:d,down:b)i=art.dot(w,h)\n')
        (self.path/'art.cicada').write_text(':names\n@90:circle(x:d,y:d,z:d,r:d,g:d,b:d,a:d)i=extern("cicada.browser","circle")\n@1:dot(w:d,h:d)i=circle(w*0.5,h*0.5,3.0,100.0,10.0,3.0,1.0)\n')
        project=self.path/'demo.nproj';project.write_text(json.dumps({'format':1,'packages':{},'modules':{'app':{'id':0,'file':'app.cicada'},'art':{'id':1,'file':'art.cicada','exports':{'dot':1}}}}))
        flags=['--export','init','--export','event','--export','frame','-o',self.wasm]
        run=lambda *args:subprocess.run([sys.executable,ROOT/'cicada.py',*args],capture_output=True,timeout=30)
        p=run('lock',project,'--target','wasm');self.assertEqual(p.returncode,0,p.stderr)
        p=run('wasm',project,'--web-stage',*flags);self.assertEqual(p.returncode,0,p.stderr)
        self.js("const a=await mountUI(f.root,mod,options);assert(f.calls.some(x=>x[0]==='arc'));a.destroy();")
        self.assertNotEqual(run('wasm',project,'--web-ui',*flags).returncode,0)
    @unittest.skipUnless(NODE,'Node required')
    def test_only_declared_stage_host_and_exactly_one_abi(self):
        from wasm_backend import section,name
        self.cli();prior=self.wasm.read_bytes()
        self.wasm.write_bytes(prior+section(0,name('cicada.ui.v1')+b'{"init":"init","event":"event"}'))
        self.js("await assert.rejects(()=>mountUI(f.root,mod,options),/ambiguous/);assert.equal(f.calls.length,0);")
        self.wasm.write_bytes(prior.replace(b'cicada.browser',b'cicada.unknown'))
        self.js("await assert.rejects(()=>mountUI(f.root,mod,options),/Unsupported Cicada UI import/);assert.equal(f.calls.length,0);")
        self.wasm.write_bytes(prior.replace(b'"frame":"frame"',b'"frame":"event"'))
        self.js("await assert.rejects(()=>mountUI(f.root,mod,options),/Invalid Cicada stage metadata/);assert.equal(f.calls.length,0);")
