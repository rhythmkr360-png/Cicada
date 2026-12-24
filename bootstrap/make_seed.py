#!/usr/bin/env python3
"""Build the small, reusable Linux native runtime seed. No external toolchain."""
from pathlib import Path
import sys,struct
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_x64 import Compiler,make_elf,E,NE,A,s32
from runtime_x64 import Runtime

def seed():
    c=Compiler([], 'linux-x64',opt='0')
    m=c.m; m.runtime_data=True
    m.label('entry')
    m.code('31 ed 49 89 d1 5e 48 89 e2 48 83 e4 f0 50 54 45 31 c0 31 c9')
    m.rel('48 8d 3d','main');m.imp('__libc_start_main','libc.so.6');m.code('f4')
    m.label('main')
    m.code('89 f8');m.rel('48 89 05','rt:argc');m.rel('48 89 35','rt:argv')
    m.code('55 48 89 e5 e8');entry_fix=m.pos();m.raw(b'\0'*4)
    m.code('48 3d ff 00 00 00');m.branch(A,c.trap('exit status out of range'));m.code('c9 c3')
    m.label('unused');m.code('b8 46 00 00 00 c3')
    m.buf[entry_fix:entry_fix+4]=s32(m.labels['unused']-(entry_fix+4))
    rt=Runtime(c);rt.emit(set(range(21)),True)
    for ty in 'ibd':
        rt.frame('print_'+ty);c.printval(ty);rt.ret()
    for op in ('div','rem'):
        rt.frame(op)
        m.code('48 85 c9');m.branch(E,c.trap('division by zero' if op=='div' else 'remainder by zero'))
        normal=m.new();m.code('48 83 f9 ff');m.branch(NE,normal)
        m.imm(-(1<<63),2);m.code('48 39 d0');m.branch(NE,normal)
        if op=='div':m.jump(c.trap('division overflow'))
        else:m.code('31 c0');rt.ret()
        m.label(normal);m.code('48 99 48 f7 f9')
        if op=='rem':m.code('48 89 d0')
        rt.ret()
    rt.frame('dtoi')
    m.code('48 89 c2 66 48 0f 6e c0 f2 48 0f 2c c0')
    m.imm(1<<63,1);m.code('48 39 c8');done=m.new();m.branch(NE,done)
    m.imm(0xc3e0000000000000,1);m.code('48 39 ca')
    m.branch(NE,c.trap('float to integer out of range'));m.label(done);rt.ret()
    c.handlers();m.append_strings()
    image=bytearray(make_elf(m))
    # Reserve a seventh program-header entry for generated code. The original
    # six entries and runtime virtual addresses otherwise stay unchanged.
    interp=bytes(image[400:456]).split(b'\0',1)[0]+b'\0'
    image[400:456]=b'\0'*56
    image[456:456+len(interp)]=interp
    struct.pack_into('<H',image,56,7)
    struct.pack_into('<QQ',image,96,392,392)
    struct.pack_into('<QQQ',image,128,456,0x400000+456,0x400000+456)
    # Export fixed virtual addresses. Seed format is a trusted link-time input.
    def addr(k):return 0x401000+m.labels[k]
    image[512:520]=b'NRSTG2\x01\0'
    struct.pack_into('<'+'Q'*30,image,520,len(image),0x1000+entry_fix,
        addr('rt:literal'),addr('rt:print_i'),addr('rt:print_b'),addr('rt:div'),addr('rt:rem'),
        *(addr('rt:'+str(i)) for i in range(21)),addr('rt:print_d'),addr('rt:dtoi'))
    return bytes(image)

if __name__=='__main__':
    if len(sys.argv)!=2:raise SystemExit('usage: make_seed.py OUTPUT')
    with open(sys.argv[1],'xb') as f:f.write(seed())
