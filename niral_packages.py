"""Vendored package manifests and exact local locks for .nproj; never fetch or install code."""
from __future__ import annotations

import hashlib
import json
import re
import stat

PACKAGE = re.compile(r'[a-z][a-z0-9_-]{0,63}\Z')
VERSION = re.compile(r'(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}\Z')
MAX_PACKAGES = 64
MAX_LOCK = 512 * 1024


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=True) + '\n').encode('ascii')


class Packages:
    """Every version and source is selected by the root. No search path or install step."""

    def __init__(self, project, pins, modules):
        # Share the project's one bounded, duplicate-file-aware input reader.
        from niral_project import MAX_MANIFEST, MAX_MODULES, NAME
        p = self.project = project
        self.pins = {}
        self.requires = {}
        self.owners = {}
        self.dirs = {}
        self.files = {}
        self.lock_path = p.root / p.path.with_suffix('.nlock').name
        if not isinstance(pins, dict) or len(pins) > MAX_PACKAGES:
            p.fail(f'packages must list at most {MAX_PACKAGES} exact local packages')
        if not isinstance(modules, dict):
            p.fail('project modules must be an object')
        merged = dict(modules)
        for name, spec in sorted(pins.items()):
            if not PACKAGE.fullmatch(name):
                p.fail(f'invalid package name {name!r}')
            p.keys(spec, {'path', 'version'}, {'path', 'version'}, f'package {name}')
            version = self.version(spec['version'], name)
            manifest = p.local_path(spec['path'], ('.npkg',), p.root)
            folder = manifest.parent
            if folder == p.root or any(folder == other or folder in other.parents or other in folder.parents
                                       for other in self.dirs.values()):
                p.fail(f'{name}: packages need separate non-nested directories below the project')
            self.dirs[name] = folder
            self.pins[name] = {'path': spec['path'], 'version': version}
            self.files[name] = {}
            raw = p.read(manifest, min(MAX_MANIFEST, p.nr.MAX_BYTES - p.input_bytes))
            obj = json.loads(raw.decode('utf-8'), object_pairs_hook=p.unique_keys)
            p.keys(obj, {'format', 'name', 'version', 'modules', 'requires'},
                   {'format', 'name', 'version', 'modules'}, spec['path'])
            if type(obj['format']) is not int or obj['format'] != 1:
                p.fail(f'{name}: unsupported package format (expected 1)')
            if obj['name'] != name or self.version(obj['version'], name) != version:
                p.fail(f'{name}: declared package name/version does not match pin {name} {version}')
            p.descriptors[manifest] = raw
            p.paths.add(manifest)
            self.record(name, manifest, raw)
            deps = obj.get('requires', {})
            if not isinstance(deps, dict) or len(deps) > MAX_PACKAGES:
                p.fail(f'{name}: requires must list exact package versions')
            for target, v in deps.items():
                if not PACKAGE.fullmatch(target):
                    p.fail(f'{name}: invalid required package name {target!r}')
                self.version(v, name + ' -> ' + target)
            self.requires[name] = deps
            units = obj['modules']
            if not isinstance(units, dict) or not units or len(merged) + len(units) > MAX_MODULES:
                p.fail(f'{name}: empty package or too many modules')
            for module, relative in sorted(units.items()):
                if not NAME.fullmatch(module) or module in merged:
                    p.fail(f'{name}: invalid or duplicate module name {module!r}')
                descriptor = p.local_path(relative, ('.nmod',), folder)
                self.owners[module] = name
                merged[module] = descriptor.relative_to(p.root).as_posix()
        for name, deps in sorted(self.requires.items()):
            for target, version in sorted(deps.items()):
                if target not in self.pins or self.pins[target]['version'] != version:
                    p.fail(f'{name} requires {target} {version}; no matching project pin')
        # A declared dependency cycle is still invalid when its current modules
        # happen not to call into one another.
        p.check_cycles(self.requires)
        self.modules = merged

    def version(self, v, label):
        if not isinstance(v, str) or not VERSION.fullmatch(v):
            self.project.fail(f'{label}: expected an exact MAJOR.MINOR.PATCH version (no ranges or tags)')
        return v

    def record(self, owner, path, data):
        self.files[owner][path.relative_to(self.project.root).as_posix()] = hashlib.sha256(data).hexdigest()

    def member(self, name, path, data):
        """Track raw bytes (including packed units); no reopened/hash-then-use inputs."""
        owner = self.owners.get(name)
        if owner is not None:
            if self.dirs[owner] not in path.parents:
                self.project.fail(f'{name}: input outside package directory')
            self.record(owner, path, data)
        elif any(folder in path.parents for folder in self.dirs.values()):
            self.project.fail(f'{name}: application module cannot use inputs inside a pinned package')

    def edge(self, src, dest):
        a, b = self.owners.get(src), self.owners.get(dest)
        if a is not None and b != a and (b is None or b not in self.requires[a]):
            self.project.fail(f'{a}: {src} cannot import {dest}; package dependency not declared')

    def expected(self):
        return {'format': 1, 'packages': {n: {**self.pins[n], 'requires': self.requires[n],
                                              'files': self.files[n]} for n in self.pins}}

    def finish(self, refresh):
        p, path = self.project, self.lock_path
        p.paths.add(path)
        if path.is_symlink():
            p.fail('package lock must not be a symlink')
        try:
            info = path.stat()
        except FileNotFoundError:
            if refresh:
                return
            p.fail(f'missing {path.name}; review local dependencies, then run lock explicitly')
        if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) in p.files:
            p.fail('package lock must be a separate regular file')
        if refresh:
            return
        raw = p.read(path, min(MAX_LOCK, p.nr.MAX_BYTES - p.input_bytes))
        actual = json.loads(raw.decode('utf-8'), object_pairs_hook=p.unique_keys)
        expected = self.expected()
        # Strictly distinguish 1 from True and 1.0; accept formatting/key order.
        if canonical(actual) != canonical(expected):
            entries = actual.get('packages') if isinstance(actual, dict) else None
            if isinstance(entries, dict):
                for name, spec in sorted(expected['packages'].items()):
                    found = entries.get(name)
                    if isinstance(found, dict) and isinstance(found.get('files'), dict):
                        for file, h in sorted(spec['files'].items()):
                            if found['files'].get(file) != h:
                                p.fail(f'package lock mismatch: {file}; review changes before relocking')
            p.fail(f'package lock mismatch: {path.name}; review dependencies before relocking')
        p.descriptors[path] = raw

    def write(self):
        data = canonical(self.expected())
        if len(data) > MAX_LOCK or self.project.input_bytes + len(data) > self.project.nr.MAX_BYTES:
            self.project.fail('package lock exceeds project size limit')
        self.project.nr.atomic(self.lock_path, data)
