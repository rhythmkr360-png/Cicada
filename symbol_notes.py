"""Optional semantic notes for inspection; never consumed by the compiler."""
from __future__ import annotations

import json
from pathlib import Path
import re

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ID = re.compile(r"0|[1-9][0-9]*")
_FIELDS = {"name", "summary", "params", "returns", "example"}
_MAX_FILE = 1024 * 1024


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key {key!r}")
        obj[key] = value
    return obj


def _line(value, key):
    if not isinstance(value, str) or not value.strip() or len(value) > 512 or not value.isprintable():
        raise ValueError(f"{key} must be one printable line of 1–512 characters")
    return value.strip()


def _notes(note, arity):
    if isinstance(note, str):
        return {"summary": _line(note, "summary")}
    if not isinstance(note, dict) or not note:
        raise ValueError("entry must be a note string or a nonempty object")
    unknown = note.keys() - _FIELDS
    if unknown:
        raise ValueError("unknown fields: " + ", ".join(sorted(unknown)))
    result = {}
    for key in ("name", "summary", "params", "returns", "example"):
        if key not in note:
            continue
        value = note[key]
        if key == "params":
            if not isinstance(value, list) or len(value) != arity:
                raise ValueError(f"params must list exactly {arity} arguments")
            result[key] = [_line(item, "parameter") for item in value]
        else:
            value = _line(value, key)
            if key == "name" and not _NAME.fullmatch(value):
                raise ValueError("name must be an ASCII identifier")
            result[key] = value
    return result


def load_notes(paths, functions):
    arities = {f.id: len(f.args) for f in functions}
    notes, names = {}, {}
    for path in map(Path, paths):
        try:
            with path.open("rb") as stream:
                raw = stream.read(_MAX_FILE + 1)
            if len(raw) > _MAX_FILE:
                raise ValueError("symbol file is larger than 1 MiB")
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object keyed by numeric function ID")
            for raw_id, note in data.items():
                if len(raw_id) > 10 or not _ID.fullmatch(raw_id):
                    raise ValueError(f"invalid function ID {raw_id!r}")
                fid = int(raw_id)
                if fid not in arities:
                    raise ValueError(f"unknown function/test ID {fid}")
                if fid in notes:
                    raise ValueError(f"duplicate notes for @{fid}")
                try:
                    notes[fid] = _notes(note, arities[fid])
                except ValueError as error:
                    raise ValueError(f"@{fid}: {error}") from None
                name = notes[fid].get("name")
                if name is not None:
                    if name in names:
                        raise ValueError(f"duplicate function name {name!r}")
                    names[name] = fid
        except (ValueError, UnicodeDecodeError) as error:
            raise ValueError(f"symbols {path.name}: {error}") from None
    return notes, names


def label(note):
    name = note.get("name", "")
    if name and "params" in note:
        name += "(" + ", ".join(note["params"]) + ")"
    return name or note.get("summary", "")


def comments(fid, note):
    """Assemble safe single-line comments that can be copied with the code."""
    name = label(note)
    parts = [p for p in (name, note.get("summary") if note.get("name") else None) if p]
    if not name and note.get("params"):
        parts.insert(0, "params: " + ", ".join(note["params"]))
    if note.get("returns"):
        parts.append("returns: " + note["returns"])
    if note.get("example"):
        parts.append("example: " + note["example"])
    return [f"# @{fid} " + " | ".join(parts)] if parts else []


def search_notes(notes, query, limit):
    """Rank explicitly supplied meanings; do not guess from numeric IDs."""
    terms = set(re.findall(r"[^\W_]+", query.casefold()))
    if not terms:
        raise ValueError("symbol query must contain a word or number")

    def score(fid, note):
        fields = (
            (5, note.get("name", "")),
            (3, note.get("summary", "")),
            (2, note.get("returns", "")),
            (1, " ".join(note.get("params", ())) + " " + note.get("example", "")),
            (5, str(fid)),
        )
        values = {term: 0 for term in terms}
        for weight, field in fields:
            words = set(re.findall(r"[^\W_]+", field.casefold()))
            for term in terms:
                if term in words:
                    values[term] = max(values[term], 2 * weight)
                elif len(term) >= 3 and any(w.startswith(term) for w in words):
                    values[term] = max(values[term], weight)
        return sum(v != 0 for v in values.values()), sum(values.values())

    hits = [(score(fid, note), fid) for fid, note in notes.items()]
    hits = [(weights, fid) for weights, fid in hits if weights[0]]
    hits.sort(key=lambda entry: (-entry[0][0], -entry[0][1], entry[1]))
    return [fid for _, fid in hits[:limit]]
