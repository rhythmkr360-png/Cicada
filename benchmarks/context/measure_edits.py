#!/usr/bin/env python3
"""Validate four authored Niral edits and count different context packages."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import runpy
import statistics
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLI = ROOT / "niral.py"
DEMO = "examples/demo.nr"
DEMO_NOTES = "examples/demo-meaning.json"
RAY = "benchmarks/3d/scene/scene.nr"
TERRAIN = "benchmarks/terrain/terrain.nr"
EXPECTED = "42\n5050\n6\n144\n3\n"
DIAMOND = """
@20(i)i=@1($0,1)
@21(i)i=@1(1,$0)
@22(i)i=@20($0)+@21($0)
&120=@22(20)==42
&121=@20(-1)==0
&122=@2(3)==6
&123=@1(9223372036854775807,1)==-9223372036854775808
"""
CASES = (
    ("fibonacci", DEMO, DEMO_NOTES, 4,
     "Replace recursive Fibonacci with an iterative implementation. Preserve the signed input behavior and existing outputs.",
     "@4(i)i{?$0<2{^$0;}$1:=0;$2:=1;$3:=$0-1;~$3>0{$4:=$1+$2;$1=$2;$2=$4;$3=$3-1;}^$2;}"),
    ("repair_diamond", DEMO, DEMO_NOTES, 1,
     "Repair wrapping addition; preserve its signature and all dependent behavior.",
     "@1(ii)i=$0+$1"),
    ("ray_hit", RAY, "benchmarks/context/ray-symbols.json", 3,
     "Reuse the negated dot product for both roots. Preserve root order, cutoff, rounding and miss sentinel.",
     """@3(dddddddddd)d{
 $10:=$0-$6;$11:=$1-$7;$12:=$2-$8;
 $13:=$3*$3+$4*$4+$5*$5;
 $14:=$10*$3+$11*$4+$12*$5;
 $15:=$10*$10+$11*$11+$12*$12-$9*$9;
 $16:=$14*$14-$13*$15;
 ?$16<0.0{^10000.0;}
 $17:=@2($16);$19:=-$14;
 $18:=($19-$17)/$13;
 ?$18>0.0001{^$18;}
 $18=($19+$17)/$13;
 ?$18>0.0001{^$18;}
 ^10000.0;}"""),
    ("terrain_edge", TERRAIN, "benchmarks/context/terrain-symbols.json", 4,
     "Rewrite top-left edge ownership with reversed comparison operands. Preserve winding, equality and existing pixel ownership.",
     "@4(iiii)b=$1>$3||($3==$1&&$0<$2)"),
)


def cli(*args, status=0):
    p = subprocess.run([sys.executable, CLI, *args], cwd=ROOT, text=True, capture_output=True, timeout=40)
    if p.returncode != status:
        raise RuntimeError(f"niral {args[0]} returned {p.returncode}, wanted {status}: {p.stderr}\n{p.stdout}")
    return p.stdout


def run(exe, *args):
    return subprocess.check_output([exe, *args], text=True, timeout=30)


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify(case, original, patched, folder):
    if case in {"fibonacci", "repair_diamond"}:
        pretest = cli("test", original, status=1 if case == "repair_diamond" else 0)
        tests = cli("test", patched)
        if case == "repair_diamond":
            # All impacted tests, including the wrapping boundary probe,
            # must fail before the seeded fault is repaired.
            check(all(f"FAIL &{i}" in pretest for i in (100,120,121,123)), "seeded defect did not reach all tests")
            check(pretest.count("FAIL &") == 4 and "11/11 passed" in tests, "diamond repair regression")
        else:
            check("11/11 passed" in tests, "Fibonacci boundaries failed")
        check(cli("run", patched) == EXPECTED, f"{case}: demo output changed")
        return {"gate": "full in-source test suite and exact demo stdout", "summary": tests.splitlines()[-1]}

    if case == "ray_hit":
        b = runpy.run_path(str(ROOT / "benchmarks/3d/bench_scene.py"))
        rgb_hashes = []
        for hardware in (False, True):
            results = []
            for label, path in (("before", original), ("after", patched)):
                text = path.read_text(encoding="utf-8")
                if hardware:
                    text = "\n".join("@2(d)d{?$0<=0.0{^0.0;}^s($0);}" if line.startswith("@2(d)d") else line
                                     for line in text.splitlines()) + "\n"
                app = folder / (label + "-ray.nr")
                app.write_text(text + b["RUNTIME_MAIN"], encoding="utf-8")
                exe = folder / (label + "-ray")
                cli("build", app, "-o", exe)
                results.append(b["render"]([exe, "640", "360", "pixels"], 640, 360))
            digest = hashlib.sha256(results[1][0]).hexdigest()
            check(results[0] == results[1] and digest == b["REFERENCE_640_360"],
                  "ray edit changed the reference image")
            rgb_hashes.append(digest)
        return {"gate": "exact historical RGB24 and checksum in both square-root modes",
                "pixels_per_mode": 640*360, "sha256": rgb_hashes}

    b = runpy.run_path(str(ROOT / "benchmarks/terrain/bench_terrain.py"))
    fixture, golden = b["fixture"]()
    mesh = b["terrain"](96, 64, 12, 17)
    expected_before = {}
    for label, path in (("before", original), ("after", patched)):
        exe = folder / (label + "-terrain")
        cli("build", path, "-o", exe)
        for kind, data in (("fixture", fixture), ("mesh", mesh)):
            infile, outfile = folder / f"{kind}.bin", folder / f"{label}-{kind}.bin"
            infile.write_bytes(data)
            reported = run(exe, infile, outfile).strip()
            payload = outfile.read_bytes()
            check(reported == b["checksum"](payload), f"{kind} checksum changed")
            if kind == "fixture":
                check(payload == golden, "terrain edit changed the independent fixture")
            if label == "before":
                expected_before[kind] = payload
            else:
                check(payload == expected_before[kind], f"terrain {kind} changed after edit")
    return {"gate": "independent 4×4 depth/RGB oracle and unchanged seeded terrain frames",
            "samples": 16 + 96*64*3, "sha256": hashlib.sha256(expected_before["mesh"]).hexdigest()}


def measure(encoders):
    sys.path.insert(0, str(ROOT))
    from niral import load, fmtfn
    result = []
    for name, path, notes, fid, task, replacement in CASES:
        with tempfile.TemporaryDirectory(prefix="niral-edit-bench-") as tmp:
            folder = Path(tmp)
            source = (ROOT / path).read_text(encoding="utf-8")
            if name == "fibonacci":
                source += "\n&120=@4(-1)==-1\n&121=@4(0)==0\n&122=@4(1)==1\n&123=@4(10)==55\n"
            if name == "repair_diamond":
                source = source.replace("@1(ii)i=$0+$1", "@1(ii)i=$0-$1") + DIAMOND
            original, patched = folder / "original.nr", folder / "patched.nr"
            original.write_text(source, encoding="utf-8")
            patched.write_text(source, encoding="utf-8")
            meta = json.loads(cli("edit-context", original, str(fid), "--symbols", ROOT / notes))
            ck = meta["target_sha256"]
            common = ["edit-context", original, str(fid), "--symbols", ROOT / notes, "--tiny"]
            focused = cli(*common)
            runnable = cli(*common, "--runnable")
            isolated = folder / "runnable.nr"
            isolated.write_text(runnable, encoding="utf-8")
            cli("check", isolated)
            functions, _ = load(original)
            whole = f"# target @{fid} sha256 {ck}\n" + "\n".join(fmtfn(f) for f in functions) + "\n"
            edit = json.loads(cli("patch", patched, str(fid), "--expect", ck, "--definition", replacement))
            check(edit["previous"] == ck and edit["sha256"] != ck, "patch did not target the hashed definition")
            verification = verify(name, original, patched, folder)
            lead = "Task: " + task + "\nKeep the stable numeric ID. Use the target digest to check the edit.\n\n"
            modes = {"whole": whole, "compact_with_callers_tests": focused, "runnable": runnable}
            result.append({
                "case": name, "source": path, "target": fid, "task": task,
                "direct_callers": [x["id"] for x in meta["direct_callers"]],
                "affected_tests": meta["affected_tests"], "unexpanded_calls": meta["unexpanded_calls"],
                "source_sha256": hashlib.sha256(source.encode()).hexdigest(), "patch_sha256": edit["sha256"],
                "tokens": {e.name: {k: len(e.encode_ordinary(lead + v)) for k,v in modes.items()} for e in encoders},
                "verification": verification,
            })
    summary = {}
    for e in encoders:
        counts = [r["tokens"][e.name] for r in result]
        summary[e.name] = {}
        for mode in ("compact_with_callers_tests", "runnable"):
            reductions = [1 - row[mode]/row["whole"] for row in counts]
            summary[e.name][mode] = {"median_reduction_pct": round(statistics.median(reductions)*100, 2),
                                     "smaller_cases": sum(v > 0 for v in reductions)}
    return {"scope": "Authored patches and deterministic checks; local input token counts, not model edits or API billing.",
            "cases": result, "summary": summary,
            "tokenizer": {"package": "tiktoken", "version": importlib.metadata.version("tiktoken")}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    try:
        import tiktoken
    except ImportError:
        p.error("install the optional benchmark dependency: python3 -m pip install tiktoken==0.12.0")
    result = measure([tiktoken.get_encoding("o200k_base"), tiktoken.get_encoding("cl100k_base")])
    out = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(out, encoding="utf-8")
    print(out, end="")


if __name__ == "__main__":
    main()
