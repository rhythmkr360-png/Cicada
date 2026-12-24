#!/usr/bin/env python3
"""Build stage0 once, then verify native text/packed compilation without Python."""
from pathlib import Path
import hashlib
import json
import os
import platform
import struct
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parents[1]
if not sys.platform.startswith('linux') or platform.machine().lower() not in ('x86_64','amd64'):
    raise SystemExit('stage0 verification requires Linux x86-64')
with tempfile.TemporaryDirectory() as td:
    d=Path(td);stage0=d/'niral-stage0'
    subprocess.run([sys.executable,str(root/'niral.py'),'build',str(root/'bootstrap/stage0.nr'),'-O','2','-o',str(stage0)],
                   check=True,env={**os.environ,'PATH':'','CC':'missing'})
    text=d/'input.nr';text.write_text('@0()i=(8+6)*3\n')
    packed=d/'input.nb';packed.write_bytes(bytes.fromhex('4e524c010100011311706e6b'))
    outputs=[]
    env={**os.environ,'PATH':'','CC':'missing','PYTHONHOME':'/nonexistent'}
    for source in (text,packed):
        output=d/(source.suffix[1:]+'-out')
        subprocess.run([str(stage0),str(source),str(output)],check=True,env=env,timeout=5)
        image=output.read_bytes()
        assert image[:4]==b'\x7fELF' and struct.unpack_from('<H',image,18)[0]==62
        assert b'libc.so' not in image and os.access(output,os.X_OK)
        result=subprocess.run([str(output)],env=env,timeout=5)
        assert result.returncode==42
        outputs.append(image)
    assert outputs[0]==outputs[1]
    print(json.dumps({
        'platform':platform.platform(),'stage0_implementation':'Niral source; initially compiled with the Python-hosted Niral compiler',
        'stage0_native_bytes':stage0.stat().st_size,'generated_executable_bytes':len(outputs[0]),
        'source_bytes':text.stat().st_size,'packed_ast_bytes':packed.stat().st_size,
        'generated_executable_sha256':hashlib.sha256(outputs[0]).hexdigest(),
        'text_and_packed_outputs_identical':True,'generated_exit_status':42,
        'empty_path':True,'invalid_pythonhome':True,'generated_executable_has_no_libc':True,
        'scope':'single-function integer expressions: literals, unary minus, parentheses, addition, subtraction, multiplication; not a full self-hosting compiler'
    },indent=2))
