#!/usr/bin/env python3
"""Check previous source and packed bytes, native/GPU executables and typed adoption."""
import argparse,hashlib,json,platform,runpy,subprocess,sys,tempfile
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[1]
def run(*a):
 return subprocess.run(list(map(str,a)),check=True,capture_output=True,timeout=90)
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 old=a.baseline.resolve();prior=json.loads((R/'benchmarks/training-step/verification.json').read_text())
 v={'parent':'c78116e0864f6ec3ee7358b71328997c27e29f76','platform':platform.platform(),'controls':[],'shaders':[],'particle_adoption':{}}
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);image=d/'image';nb=d/'out.nb';special={'ray_scene_runtime_source':d/'ray.nr','mixed_source':d/'mixed.nr'}
  b3=runpy.run_path(str(R/'benchmarks/3d/bench_scene.py'))
  special['ray_scene_runtime_source'].write_text(b3['source'](True)+b3['RUNTIME_MAIN'])
  special['mixed_source'].write_text(json.loads((R/'benchmarks/gpu-x23/verification.json').read_text())['mixed_source'])
  def compile(co,src,flags=()):
   run(sys.executable,co/'niral.py','build',src,*flags,'-o',image);return image.read_bytes()
  def wire(co,src):
   run(sys.executable,co/'niral.py','pack',src,'-o',nb);return nb.read_bytes()
  controls=list(prior['historical'])+[{'source':'benchmarks/training-step/'+row['source'],'flags':['-O3'],'candidate_sha256':row['candidate_sha256']} for row in prior['new_programs']]
  for c in controls:
   path,flags=c['source'],c['flags'];src=special.get(path,R/path);oldnb,newnb=wire(old,src),wire(R,src)
   if oldnb!=newnb:raise ValueError(('old packed AST changed',c))
   def same(flags,expected):
    x,y=compile(old,src,flags),compile(R,src,flags)
    if x!=y or sha(x)!=expected:raise ValueError(('old image changed',path,flags))
    return sha(y)
   item={'source':path,'flags':flags,'packed_sha256':sha(newnb),'native_sha256':same(flags,c['candidate_sha256'])}
   if 'batch_workers_8' in c:item['batch_workers_8_sha256']=same(flags+['--batch-workers','8'],c['batch_workers_8']['candidate_sha256'])
   v['controls'].append(item)
  for s in prior['shaders']:
   for tree in (old,R):
    run(sys.executable,tree/'niral.py','gpu-kernel',tree/s['source'],s['kernel'],'-o',image)
    run('spirv-val','--target-env','vulkan1.1',image)
    if sha(image.read_bytes())!=s['sha256']:raise ValueError(('shader changed',s))
   v['shaders'].append(s)
  # Independent exact simulation (dyadic values, no approximate comparison).
  ys=list(map(float,range(1,6)));vs=[0.]*5
  for _ in range(4):
   for i in range(5):
    vs[i]-=1.;ys[i]+=vs[i]*.25
    if ys[i]<0:ys[i]=vs[i]=0.
  truth=(''.join(f'{y:g}\n{w:g}\n' for y,w in zip(ys,vs))+f'{sum(ys):g}\n').encode()
  for name,src in [('raw',H/'raw-particles.nr'),('typed',R/'examples/typed-particles.nr')]:
   size=json.loads(run(sys.executable,R/'niral.py','stats',src).stdout)
   b=compile(R,src,['-O3']);out=run(image).stdout
   assert out==truth
   wire(R,src);b2=compile(R,nb,['-O3']);assert b2==b and run(image).stdout==truth
   v['particle_adoption'][name]={**size,'native_bytes':len(b),'native_sha256':sha(b),'output_sha256':sha(out)}
  v['particle_adoption']['output']=truth.decode().splitlines()
 stage=json.loads(run(sys.executable,R/'bootstrap/verify_stage1.py').stdout)
 assert stage['all_generated_compilers_identical'] and stage['matches_shipped_executable'] and stage['compiler_sha256']==prior['stage1']['compiler_sha256']
 v['stage1']=stage;a.output.write_text(json.dumps(v,indent=2)+'\n')
 print(len(v['controls']),'old default executables and packed ASTs; ',sum('batch_workers_8_sha256'in c for c in v['controls']),'eight-worker images;',len(v['shaders']),'validated shaders; stage1 identical')
 print(v['particle_adoption'])
if __name__=='__main__':main()
