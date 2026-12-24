#!/usr/bin/env python3
"""Compare complete historical executables, explicitly enabled builds, validated shaders and stage1."""
import argparse,hashlib,json,platform,runpy,subprocess,sys,tempfile
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[1]
def run(*cmd):return subprocess.run(list(map(str,cmd)),check=True,capture_output=True,text=True,timeout=90)
def digest(b):return hashlib.sha256(b).hexdigest()
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
 a=p.parse_args();old=a.baseline.resolve();prior=json.loads((R/'benchmarks/row-tiles/verification.json').read_text())
 tests=prior['cpu']+[{'group':'record_private_scratch','source':'benchmarks/parallel-inference/records.nr','flags':['-O3']}]
 v={'baseline_commit':'dc60abb8f5d837696f54d8e100cc87d4f29c0974','platform':platform.platform(),'cpu':[],'shaders':[],'timed_neural_hashes':{}}
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);out=d/'out';b3=runpy.run_path(str(R/'benchmarks/3d/bench_scene.py'))
  special={'mixed_source':d/'mixed.nr','ray_scene_runtime_source':d/'ray.nr'}
  special['mixed_source'].write_text(json.loads((R/'benchmarks/gpu-x23/verification.json').read_text())['mixed_source'])
  special['ray_scene_runtime_source'].write_text(b3['source'](True)+b3['RUNTIME_MAIN'])
  def image(co,src,flags):
   run(sys.executable,co/'niral.py','build',src,*flags,'-o',out);return out.read_bytes()
  for row in tests:
   path,flags=row['source'],row['flags'];src=special.get(path,R/path)
   before,after=image(old,src,flags),image(R,src,flags)
   if before!=after or ('new_sha256' in row and digest(before)!=row['new_sha256']):raise ValueError(('changed default binary',row))
   case={k:row[k] for k in ('group','source','flags')};case.update(default_identical=True,sha256=digest(after))
   if '-O3' in flags and not any(v in flags for v in ('--freestanding','windows-x64')):
    parallel=image(R,src,flags+['--batch-workers','8'])
    wanted=path in ('benchmarks/row-tiles/matrix.nr','benchmarks/parallel-inference/records.nr')
    if (parallel!=after)!=wanted:raise ValueError(('wrong opt-in changed binary',row))
    case.update(opt_in_changed=wanted,opt_in_sha256=digest(parallel))
   v['cpu'].append(case)
  harness=runpy.run_path(str(H/'bench.py'))
  for tag,spec in json.loads((H/'primary.json').read_text())['binaries'].items():
   src=d/'timed.nr'
   src.write_text(harness['source']((R/'benchmarks/neural-inference/dense.nr' if tag=='original' else H/'records.nr').read_text()))
   h=digest(image(old if tag=='original' else R,src,['-O3',*spec['flags']]))
   if h!=spec['sha256']:raise ValueError(('timed executable changed',tag))
   v['timed_neural_hashes'][tag]=h
  for s in prior['shaders']:
   imgs=[]
   for co in [old,R]:
    run(sys.executable,co/'niral.py','gpu-kernel',co/s['source'],s['kernel'],'-o',out)
    run('spirv-val','--target-env','vulkan1.1',out);imgs.append(out.read_bytes())
   if imgs[0]!=imgs[1] or digest(imgs[0])!=s['sha256']:raise ValueError(('changed shader',s))
   v['shaders'].append(s)
 stage=json.loads(run(sys.executable,R/'bootstrap/verify_stage1.py').stdout)
 if not (stage['all_generated_compilers_identical'] and stage['matches_shipped_executable'] and stage['compiler_sha256']==prior['stage1']['compiler_sha256']):raise ValueError('stage1 changed')
 v['stage1']=stage;a.output.write_text(json.dumps(v,indent=2)+'\n')
 print(len(v['cpu']),'unchanged default executables;',sum(c.get('opt_in_changed',False) for c in v['cpu']),'eligible opt-in changed;',len(v['shaders']),'unchanged shaders; native bootstrap exact')
if __name__=='__main__':main()
