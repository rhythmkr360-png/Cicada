#!/usr/bin/env python3
"""Build native Vulkan runner with one validated x23 kernel embedded (no Python to run)."""
import argparse,os,shlex,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def build(source,kernel,out):
    out=Path(out).resolve();source=Path(source).resolve()
    if source==out:raise ValueError('runner output must not overwrite input source')
    cc=shlex.split(os.environ.get('CC','cc'));ld=shlex.split(os.environ.get('NIRAL_VULKAN_LIB','-lvulkan'))
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='.niral-vk-') as d:
        d=Path(d);header=d/'kernel.h';binary=d/'runner'
        subprocess.run([sys.executable,ROOT/'niral.py','gpu-kernel',source,str(kernel),'--format','header','-o',header],check=True)
        subprocess.run([*cc,'-O2','-std=c11','-Wall','-Wextra','-Werror','-I',d,'-DNIRAL_KERNEL_HEADER="kernel.h"',ROOT/'gpu'/'x23_vulkan.c',*ld,'-o',binary],check=True)
        os.replace(binary,out)
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('kernel',type=int);p.add_argument('-o','--output',type=Path,required=True);a=p.parse_args()
    try:build(a.source,a.kernel,a.output)
    except (OSError,ValueError,subprocess.CalledProcessError) as e:p.exit(2,f'error: {e}\n')
