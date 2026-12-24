#!/usr/bin/env python3
"""Measure code context with local named tokenizers. No model is called."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import importlib.metadata
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLI = ROOT / "niral.py"
CARD = """Niral uses numeric function IDs (@), numbered slots ($), i64 (i), binary64 (d), and booleans (b).
? branches, ~ loops, ^ returns, ! prints, := declares a slot, and = assigns one. # starts a comment.
Keep stable function IDs and signatures. Preserve the stated behavior and side effects.
"""


@dataclass(frozen=True)
class Case:
    key: str
    task: str
    path: str
    symbols: str
    id: str
    name: str
    query: str


CASES = (
    Case("demo_add", "Review wrapping addition at the signed i64 boundary.", "examples/demo.nr",
         "examples/demo-meaning.json", "1", "add", "wraparound addition"),
    Case("ray_kernel", "Review how a ray-sphere hit selects the near or far root.", "benchmarks/3d/scene/scene.nr",
         "benchmarks/context/ray-symbols.json", "3", "sphere_hit", "ray sphere hit"),
    Case("ray_shading", "Review one shading bounce and when it blends the reflected color.", "benchmarks/3d/scene/scene.nr",
         "benchmarks/context/ray-symbols.json", "10", "trace", "bounce reflection"),
    Case("terrain_edge", "Review the signed edge function used when testing triangle coverage.", "benchmarks/terrain/terrain.nr",
         "benchmarks/context/terrain-symbols.json", "3", "edge", "signed edge function"),
    Case("terrain_raster", "Review depth ties and edge ownership in the triangle rasterizer.", "benchmarks/terrain/terrain.nr",
         "benchmarks/context/terrain-symbols.json", "5", "raster", "triangle depth ties"),
    Case("terrain_entry", "Review the complete input-to-framebuffer validation and rendering path.", "benchmarks/terrain/terrain.nr",
         "benchmarks/context/terrain-symbols.json", "0", "terrain_main", "indexed input framebuffer"),
)

PAIRS = {
    "ray_tracer": ("benchmarks/3d/scene/scene.nr", "benchmarks/3d/scene/scene.rs"),
    "terrain": ("benchmarks/terrain/terrain.nr", "benchmarks/terrain/terrain.rs"),
    "arithmetic_recurrence": ("examples/benchmark.nr", "examples/benchmark.rs"),
}


def niral(*args):
    p = subprocess.run([sys.executable, CLI, *args], cwd=ROOT, check=True,
                       capture_output=True, encoding="utf-8", timeout=30)
    return p.stdout


def prompt(task, source, index=None):
    return CARD + "\nTask: " + task + "\n\n" + (
        "Symbol index:\n" + index.rstrip("\n") + "\n\n" if index is not None else ""
    ) + "Niral source:\n" + source.rstrip("\n") + "\n"


def file_info(path):
    data = (ROOT / path).read_bytes()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def measure(encoders):
    # Build whole canonical text from the same per-function formatting as
    # inspect; this prevents commentary/whitespace from inflating the baseline.
    from niral import load, fmtfn
    import runpy

    results = []
    for case in CASES:
        fs, _ = load(ROOT / case.path)
        full_canonical = "\n".join(fmtfn(f) for f in fs) + "\n"
        full_raw = (ROOT / case.path).read_text(encoding="utf-8")
        numeric = niral("inspect", case.path, case.id, "--tiny", "--deps")
        named = niral("inspect", case.path, case.name, "--tiny", "--deps", "--symbols", case.symbols)
        index = niral("index", case.path, "--tiny", "--symbols", case.symbols)
        candidates = json.loads(niral("index", case.path, "--symbols", case.symbols,
                                      "--query", case.query))["symbols"]
        candidate_ids = [row["id"] for row in candidates]
        targeted = niral("index", case.path, "--tiny", "--symbols", case.symbols,
                         "--query", case.query)
        # Charge the attempted lookup even if it fails to surface the target;
        # then charge a fallback full index, instead of silently dropping it.
        search_context = "Query: " + case.query + "\n" + targeted
        if int(case.id) not in candidate_ids:
            search_context += "\nFull index fallback:\n" + index

        # Sidecar comments do not change the requested dependency closure.
        no_notes = "\n".join(line for line in named.splitlines() if not line.startswith("#")) + "\n"
        if no_notes != numeric:
            raise ValueError(f"{case.key}: named and numeric inspection chose different source")
        with tempfile.TemporaryDirectory(prefix="niral-context-") as folder:
            slice_path = Path(folder) / "selected.nr"
            slice_path.write_text(named, encoding="utf-8")
            niral("check", slice_path)

        texts = {
            "whole_raw": prompt(case.task, full_raw),
            "whole_canonical": prompt(case.task, full_canonical),
            "known_id_with_dependencies": prompt(case.task, numeric),
            "known_name_with_dependencies": prompt(case.task, named),
            "cold_index_plus_named_dependencies": prompt(case.task, named, index),
            "cold_search_plus_named_dependencies": prompt(case.task, named, search_context),
        }
        counts = {encoding.name: {k: len(encoding.encode_ordinary(v)) for k, v in texts.items()}
                  for encoding in encoders}
        selected = json.loads(niral("inspect", case.path, case.id, "--deps"))
        results.append({
            "id": case.key, "task": case.task, "source": case.path, "target": case.id,
            "sidecar": case.symbols, "function_count": len(fs),
            "search_query": case.query, "candidate_ids": candidate_ids,
            "search_hit": int(case.id) in candidate_ids,
            "selected_ids": [f["id"] for f in selected], "tokens": counts,
        })

    pairs = {}
    ray_driver = "benchmarks/3d/bench_scene.py"
    ray = runpy.run_path(str(ROOT / ray_driver))
    for key, (np, rp) in PAIRS.items():
        nt, rt = [(ROOT / p).read_text(encoding="utf-8") for p in (np, rp)]
        extras = []
        if key == "ray_tracer":
            # The .nr file itself lacks an entry point. Count the actual
            # default Niral input to the compiler, not just the renderer.
            nt = ray["source"](False) + ray["RUNTIME_MAIN"]
            extras.append(ray_driver)
        pairs[key] = {
            "niral_path": np, "rust_path": rp, "niral_extra_inputs": extras,
            "niral_bytes": len(nt.encode()), "rust_bytes": len(rt.encode()),
            "tokens": {e.name: {"niral": len(e.encode_ordinary(nt)), "rust": len(e.encode_ordinary(rt))}
                       for e in encoders},
        }
    summary = {}
    for e in encoders:
        summaries = {}
        keys = ("known_id_with_dependencies", "known_name_with_dependencies", "cold_index_plus_named_dependencies",
                "cold_search_plus_named_dependencies")
        for key in keys:
            counts = [r["tokens"][e.name] for r in results]
            ratios = [1 - a[key] / a["whole_canonical"] for a in counts]
            summaries[key] = {
                "median_case_reduction_pct_vs_canonical": round(100 * statistics.median(ratios), 2),
                "cases_smaller": sum(x > 0 for x in ratios), "case_count": len(ratios),
            }
        summary[e.name] = summaries
    paths = sorted({ray_driver} | {c.path for c in CASES} | {c.symbols for c in CASES} | {p for pair in PAIRS.values() for p in pair})
    return {"scope": "Exact local text-token counts, not model performance, billed usage, or correct-edit cost.",
            "syntax_card": CARD, "source_inputs": {p: file_info(p) for p in paths},
            "source_artifact_pairs": pairs, "workflow_cases": results, "workflow_summary": summary}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--encoding", action="append", help="tiktoken encoding; repeat for multiple encodings")
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    sys.path.insert(0, str(ROOT))
    try:
        import tiktoken
    except ImportError:
        p.error("install the optional benchmark dependency: python3 -m pip install tiktoken==0.12.0")
    codecs = args.encoding or ["o200k_base", "cl100k_base"]
    if len(set(codecs)) != len(codecs):
        p.error("duplicate encoding")
    report = measure([tiktoken.get_encoding(name) for name in codecs])
    report["tokenizer"] = {"package": "tiktoken", "version": importlib.metadata.version("tiktoken"), "encodings": codecs}
    rendered = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    main()
