"""Deterministic call-graph context for a focused Niral edit."""
from collections import deque
from parallel_jobs import callee_id


def closure(rows, roots):
    selected = set(roots)
    queue = deque(sorted(selected))
    while queue:
        for child in rows[queue.popleft()]["calls"]:
            if child not in selected:
                selected.add(child)
                queue.append(child)
    return selected


def collect_edit_context(fs, rows, target, fmt, fmtfn, walk, runnable=False):
    # Each discovered predecessor gets a deterministic shortest witness
    # towards target. Discovery, not recursion, handles call cycles.
    toward = {target: None}
    queue = deque([target])
    while queue:
        callee = queue.popleft()
        for caller in rows[callee]["called_by"]:
            if caller not in toward:
                toward[caller] = callee
                queue.append(caller)

    def witness(start):
        path = [start]
        while toward[path[-1]] is not None:
            path.append(toward[path[-1]])
        return path

    by_id = {f.id: f for f in fs}
    # Keep every direct caller, including recursive call sites and tests.
    direct = rows[target]["called_by"]
    caller_items = []
    for fid in direct:
        calls = [fmt(x) for x in walk(by_id[fid].body) if callee_id(x) == target]
        caller_items.append({"id": fid, "signature": rows[fid]["signature"], "calls": calls, **({"source_inlined_vector": True} if target in by_id[fid].vector_inline_deps else {})})

    affected = [f.id for f in fs if f.test and f.id in toward]
    tests = [{"id": fid, "path": witness(fid)} for fid in affected]
    selected = closure(rows, {target})
    selected.update(affected)
    if runnable:
        selected = closure(rows, selected | set(direct))
    missing = sorted({c for fid in selected for c in rows[fid]["calls"] if c not in selected})
    return {
        "format": 1, "mode": "runnable" if runnable else "compact",
        "target": target, "target_sha256": rows[target]["sha256"],
        "direct_callers": caller_items, "affected_tests": tests,
        "unexpanded_calls": missing, "has_entry": 0 in selected and not by_id[0].test,
        "source": [{"id": f.id, "source": fmtfn(f), **({"meaning": rows[f.id]["meaning"]} if "meaning" in rows[f.id] else {})}
                   for f in fs if f.id in selected],
    }


def render_tiny(report, comments):
    lines = [f"# target @{report['target']} sha256 {report['target_sha256']}"]
    if report["mode"] == "compact":
        for row in report["direct_callers"]:
            lines.append(f"# caller {row['signature']}: " + ", ".join(row["calls"])+(" [source-inlined vector helper; retrieve named caller]" if row.get("source_inlined_vector") else ""))
    elif report["direct_callers"]:
        lines.append("# caller bodies: " + ", ".join(row["signature"] for row in report["direct_callers"]))
    for test in report["affected_tests"]:
        lines.append(f"# test &{test['id']} path " + " > ".join(map(str, test["path"])))
    if report["unexpanded_calls"]:
        lines.append("# not expanded: " + ", ".join("@" + str(x) for x in report["unexpanded_calls"]))
    for row in report["source"]:
        if report["mode"] == "compact" or row["id"] == report["target"]:
            lines.extend(comments(row["id"], row.get("meaning", {})))
        lines.append(row["source"])
    return "\n".join(lines)
