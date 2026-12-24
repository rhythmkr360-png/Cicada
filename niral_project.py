"""Deterministic project-local linking for the reference frontend (no wire opcodes)."""
from __future__ import annotations

import json
import re
import stat
from dataclasses import dataclass, replace
from pathlib import Path

from parallel_jobs import callee_id, is_map

LOCAL_BITS = 16
LOCAL_MAX = (1 << LOCAL_BITS) - 1
NAMESPACE_MAX = (1 << (31 - LOCAL_BITS)) - 1
MAX_MODULES = 256
MAX_MANIFEST = 256 * 1024
NAME = re.compile(r'[A-Za-z_][A-Za-z_0-9]{0,63}\Z')
PART = re.compile(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*\Z')
DEC = re.compile(r'0|[1-9][0-9]*\Z')


def global_id(namespace, local):
    return (namespace << LOCAL_BITS) | local


@dataclass
class Unit:
    name: str
    ns: int
    file: str
    path: Path
    descriptor: str
    data: bytes
    src: str | None
    fs: dict
    exports: dict
    imports: dict
    uses: tuple


class Project:
    """A snapshot. Source IDs stay local; whole-program checks use linked IDs."""

    def __init__(self, nr, path, override=None, *, refresh_lock=False):
        self.nr = nr
        self.path = Path(path)
        self.root = self.path.parent.resolve(strict=True)
        self.units = {}
        self.owners = {}
        self.names = {}
        self.public = {}
        self.input_bytes = 0
        self.descriptors = {}
        self.disk_versions = {}
        self.paths = {self.path.resolve()}
        self.files = set()

        if self.path.is_symlink():
            self.fail('manifest must not be a symlink')
        self.manifest = self.read(self.path, MAX_MANIFEST)
        obj = json.loads(self.manifest.decode('utf-8'), object_pairs_hook=self.unique_keys)
        self.keys(obj, {'format', 'modules', 'packages'}, {'format', 'modules'}, 'manifest')
        if type(obj['format']) is not int or obj['format'] != 1:
            self.fail('unsupported project format (expected 1)')
        modules = obj['modules']
        self.packages = None
        if 'packages' in obj:
            from niral_packages import Packages
            self.packages = Packages(self, obj['packages'], modules)
            modules = self.packages.modules
        elif refresh_lock:
            self.fail('lock requires an explicit packages object in the project manifest')
        elif self.path.with_suffix('.nlock').exists() or self.path.with_suffix('.nlock').is_symlink():
            self.fail('package lock exists but project has no packages declaration')
        if not isinstance(modules, dict) or not 1 <= len(modules) <= MAX_MODULES:
            self.fail(f'expected 1..{MAX_MODULES} modules')
        namespaces = set()
        for name, conf in sorted(modules.items()):
            if not NAME.fullmatch(name):
                self.fail(f'invalid module name {name!r}')
            base=self.root
            desc_name=self.path.name
            if isinstance(conf,str):
                descriptor=self.local_path(conf,('.nmod',),base)
                raw=self.read(descriptor,min(MAX_MANIFEST,nr.MAX_BYTES-self.input_bytes))
                conf=json.loads(raw.decode('utf-8'), object_pairs_hook=self.unique_keys)
                if self.packages: self.packages.member(name, descriptor, raw)
                self.descriptors[descriptor]=raw
                self.paths.add(descriptor)
                base=descriptor.parent
                desc_name=descriptor.relative_to(self.root).as_posix()
            self.keys(conf, {'id','file','exports','imports'}, {'id','file'}, name)
            ns = self.integer(conf['id'], NAMESPACE_MAX, f'{name} namespace ID')
            if self.packages and name in self.packages.owners and ns == 0:
                self.fail(f'{name}: a package cannot own the root namespace')
            if ns in namespaces:
                self.fail(f'duplicate namespace ID {ns}')
            namespaces.add(ns)
            rel = conf['file']
            file = self.local_path(rel,('.nr','.nb','.cicada'),base)
            rel = file.relative_to(self.root).as_posix()
            data = self.read(file, nr.MAX_BYTES - self.input_bytes)
            if self.packages: self.packages.member(name, file, data)
            self.disk_versions[file]=data
            if override and file == override[0]:
                if self.packages and name in self.packages.owners:
                    self.fail('cannot override a locked package source')
                self.input_bytes += len(override[1]) - len(data)
                if self.input_bytes > nr.MAX_BYTES:
                    self.fail('project exceeds 16 MiB')
                data = override[1]
            try:
                if data.startswith(nr.MAGIC):
                    fs, src = nr.parse_bytes(data)
                    uses=()
                else:
                    src=data.decode('utf-8')
                    parser=nr.Parser(src,project_imports=True)
                    fs=parser.program()
                    uses=tuple(sorted(parser.uses))
            except (nr.Error, ValueError, RecursionError) as e:
                self.fail(f'{name} ({rel}): {e}')
            if len(self.owners)+len(fs)>100_000:
                self.fail('too many functions across project')
            if ns!=0 and any(f.script for f in fs):
                self.fail(f'{name}: top-level script is only allowed in the root module (namespace 0)')
            local = {}
            for f in fs:
                self.integer(f.id, LOCAL_MAX, f'{name} local ID')
                if f.id in local:
                    self.fail(f'{name}: duplicate local ID @{f.id}')
                local[f.id] = f
                self.owners[global_id(ns, f.id)] = (name, f.id)
            exports, imports = conf.get('exports',{}), conf.get('imports',{})
            if not isinstance(exports,dict) or not isinstance(imports,dict):
                self.fail(f'{name}: imports and exports must be objects')
            for label, lid in exports.items():
                if not NAME.fullmatch(label):
                    self.fail(f'{name}: invalid export name {label!r}')
                self.integer(lid, LOCAL_MAX, f'{name}.{label} export ID')
                if lid not in local or local[lid].test or global_id(ns,lid) == 0:
                    self.fail(f'{name}.{label}: export must name a defined, callable local function')
                if local[lid].vector_ret:
                    self.fail(f'{name}.{label}: internal named vector-return helper cannot be exported; use a scalar or explicit record wrapper')
                fid=global_id(ns,lid)
                self.names[name+'.'+label] = fid
                self.public.setdefault(fid,[]).append(label)
            self.units[name] = Unit(name,ns,rel,file,desc_name,data,src,local,exports,imports,uses)
            self.paths.add(file)
        if 0 not in namespaces:
            self.fail('one module needs namespace ID 0 (the root namespace)')
        self.aliases = {}
        graph = {name:set() for name in self.units}
        for name,u in self.units.items():
            aliases = self.aliases[name] = {}
            for dest in u.uses:
                if dest not in self.units:self.fail(f'{name}: unknown imported module {dest!r}')
                if self.packages:self.packages.edge(name,dest)
                graph[name].add(dest)
            for f in u.fs.values():
                for x in nr.walk(f.body):
                    if x.op=='import_call':
                        self.import_target(name,x.a)
            for token,target in sorted(u.imports.items()):
                if not DEC.fullmatch(token) or len(token)>5:
                    self.fail(f'{name}: import alias must be a canonical local ID')
                lid = self.integer(int(token),LOCAL_MAX,f'{name} import alias')
                if lid in u.fs:
                    self.fail(f'{name}: import @{lid} collides with a local definition')
                if not isinstance(target,str) or target.count('.') != 1:
                    self.fail(f'{name}: expected import target module.export')
                dest, label = target.split('.')
                if dest not in self.units:
                    self.fail(f'{name}: unknown imported module {dest!r}')
                if target not in self.names:
                    self.fail(f'{name}: {target!r} is not a public export (private or missing)')
                if self.packages: self.packages.edge(name, dest)
                graph[name].add(dest)
                aliases[lid] = self.names[target]
        self.check_cycles(graph)
        if self.packages: self.packages.finish(refresh_lock)

    def import_target(self,name,args):
        module,export,selector,_=args
        if module not in self.units[name].uses:self.fail(f'{name}: missing :use declaration for {module}')
        target=module+'.'+export+('_'+selector if selector else '')
        if target not in self.names:self.fail(f'{name}: {target!r} is not a public export (private or missing)')
        return self.names[target]

    def fail(self, msg):
        raise self.nr.Error('project: '+msg)

    def unique_keys(self, pairs):
        out = {}
        for k,v in pairs:
            if k in out: self.fail(f'duplicate JSON key {k!r}')
            out[k] = v
        return out

    def keys(self,obj,allowed,required,where):
        if not isinstance(obj,dict) or set(obj)-allowed or required-set(obj):
            self.fail(f'{where}: expected {", ".join(sorted(required))}; allowed keys: {", ".join(sorted(allowed))}')

    def integer(self,x,limit,where):
        if type(x) is not int or not 0 <= x <= limit:
            self.fail(f'{where} must be an integer in 0..{limit}')
        return x

    def local_path(self,rel,suffixes,base):
        if not isinstance(rel,str) or len(rel)>1024 or not all(PART.fullmatch(p) for p in rel.split('/')):
            self.fail(f'invalid local relative module path: {rel!r}')
        if Path(rel).suffix not in suffixes:
            self.fail(f'expected {", ".join(suffixes)}: {rel!r}')
        p=base
        for part in rel.split('/'):
            p = p/part
            if p.is_symlink():
                self.fail(f'symlink in module path {rel!r}')
        return p

    def read(self,path,limit):
        try:
            info=path.stat()
            if not stat.S_ISREG(info.st_mode):
                self.fail(f'expected a regular file: {path.name}')
            key=(info.st_dev,info.st_ino)
            if key in self.files:
                self.fail(f'duplicate module file: {path.name}')
            self.files.add(key)
            if info.st_size>limit:
                self.fail('manifest or project input exceeds size limit')
            with path.open('rb') as f:
                data=f.read(limit+1)
        except OSError as e:
            self.fail(f'{path.name}: {e.strerror}')
        if len(data)>limit:
            self.fail('manifest or project input exceeds size limit')
        self.input_bytes+=len(data)
        return data

    def check_cycles(self,graph):
        seen=set()
        path=[]
        def visit(n):
            if n in path:
                self.fail('import cycle: '+' -> '.join(path[path.index(n):]+[n]))
            if n in seen:
                return
            path.append(n)
            for dep in sorted(graph[n]): visit(dep)
            path.pop()
            seen.add(n)
        for n in sorted(graph): visit(n)

    def select(self, key):
        if key in self.names: return self.names[key]
        if isinstance(key,str) and '.' in key:
            name, local = key.split('.',1)
            if name in self.units and local[:1] in ('@','&') and DEC.fullmatch(local[1:]) and len(local)<=6:
                u=self.units[name];lid=int(local[1:]);f=u.fs.get(lid)
                if f and f.test==(local[0]=='&'): return global_id(u.ns,lid)
            if name in self.units:
                from named_source import select
                u=self.units[name]
                found=select(u.fs.values(),local,self.nr.Error)
                if found is not None:return global_id(u.ns,found)
            self.fail('unknown qualified symbol '+key)
        try: fid=int(key)
        except (TypeError,ValueError): self.fail('unknown symbol '+str(key))
        if fid not in self.owners: self.fail('unknown linked ID '+str(fid))
        return fid

    def linked(self, ownership='manual', check=True):
        """Rebuild fresh trees so checking/lowering never mutates source units."""
        nr=self.nr; linked=[]
        for u in sorted(self.units.values(), key=lambda m:m.ns):
            aliases=self.aliases[u.name]
            def resolve(lid):
                if lid in u.fs: return global_id(u.ns,lid)
                if lid in aliases: return aliases[lid]
                self.fail(f'{u.name}: unresolved @{lid}; define it locally or declare an import')
            def transform(x):
                def operand(p):
                    if isinstance(p,nr.Node): return transform(p)
                    if isinstance(p,tuple): return tuple(operand(v) for v in p)
                    return p
                if x.op=='import_call':
                    return nr.n('call',self.import_target(u.name,x.a),operand(x.a[3]))
                if x.op=='call':
                    return nr.n('call',resolve(x.a[0]),operand(x.a[1]))
                if is_map(x) and x.a[1] and x.a[1][0].op=='int':
                    args=x.a[1]
                    return nr.n('sys',x.a[0],(nr.n('int',resolve(args[0].a[0])),*operand(args[1:])))
                return nr.n(x.op,*(operand(p) for p in x.a))
            for lid,f in sorted(u.fs.items()):
                linked.append(replace(f,id=global_id(u.ns,lid),body=transform(f.body),vector_inline_deps=tuple(resolve(v) for v in f.vector_inline_deps)))
        if not check:return linked
        try:
            nr.Checker(linked).check(ownership)
        except nr.Error as e:
            message=str(e)
            def qualify(m):
                fid=int(m[2])
                if fid not in self.owners: return m[0]
                name,lid=self.owners[fid]
                return f'{name}.{m[1]}{lid} [linked {m[0]}]'
            raise nr.Error(re.sub(r'([@&])(\d+)',qualify,message)) from None
        return linked

    def origin(self,fid,source=False):
        name,lid=self.owners[fid]
        u=self.units[name]; f=u.fs[lid]
        result={'module':name,'local_id':lid,'qualified':f'{name}.{"&" if f.test else "@"}{lid}',
                'file':u.file,'descriptor':u.descriptor,'exports':sorted(self.public.get(fid,()))}
        if self.packages and name in self.packages.owners:
            owner = self.packages.owners[name]
            result['package'] = {'name': owner, 'version': self.packages.pins[owner]['version']}
        if source:
            result['local_source']=self.nr.fmtfn(f)
            if f.named and u.src is not None:
                a,b=f.span
                result['named_source']=u.src[a:b]
            calls={k for x in self.nr.walk(f.body) if (k:=callee_id(x)) is not None}
            result['imports']={str(k):u.imports[str(k)] for k in sorted(calls) if str(k) in u.imports}
            if u.uses:
                result['source_uses']=list(u.uses)
                result['source_import_ids']={x.a[0]+'.'+x.a[1]+('.'+x.a[2] if x.a[2] else ''):self.import_target(name,x.a) for x in self.nr.walk(f.body) if x.op=='import_call'}
        return result

    def patch(self,args,fs):
        nr=self.nr; fid=self.select(args.id)
        old=next(f for f in fs if f.id==fid)
        if not old.generic and not old.named and args.expect and args.expect!=nr.digest(old):
            self.fail('digest mismatch; inspect the current function before patching')
        name,lid=self.owners[fid]; u=self.units[name]; local=u.fs[lid]
        if self.packages and name in self.packages.owners:
            self.fail('patch will not modify a locked dependency; edit it explicitly and review before relocking')
        if args.replace is not None and not local.named:
            self.fail('fragment patch requires named source')
        if local.named:
            from named_source import patch_source, patch_fragment
            parse=lambda s:nr.Parser(s,project_imports=True)
            if args.replace is not None:
                text,group,before,digest=patch_fragment(local,u.src,args.replace,args.expect,parse,nr.Error,literal_only=args.literal_only)
            else:
                text,group,before,digest=patch_source(local,u.src,args.expr,args.definition,args.expect,parse,nr.Error)
            data=text.encode()
        elif local.generic:
            from generic_functions import patch_text
            text, group, before, digest = patch_text(local,u.src,args.expr,args.definition,args.expect,nr.Parser,nr.Error)
            data=text.encode()
        else:
            new=nr.replacement(local,args.expr,args.definition)
            if u.src is None:
                data=nr.pack([new if f.id==lid else f for f in u.fs.values()])
            else:
                a,b=local.span
                data=(u.src[:a]+nr.fmtfn(new)+u.src[b:]).encode()
        # Reparse the EXACT output in the graph. Preserve all other module bytes;
        # reject changes to the manifest or any dependency since the first read.
        after=Project(nr,self.path,override=(u.path,data))
        linked=after.linked(args.ownership)
        if (after.manifest!=self.manifest or after.descriptors!=self.descriptors
            or after.disk_versions!=self.disk_versions):
            self.fail('project inputs changed during patch; inspect and retry')
        updated=next(f for f in linked if f.id==fid)
        from ai_context import validate_other_roots
        validate_other_roots(nr,args,u.path,data)
        nr.atomic(u.path,data)
        if local.named:
            return {'ids':[global_id(u.ns,k) for k in group],'qualified':self.origin(fid)['qualified'],
                    'previous_source_sha256':before,'source_sha256':digest}
        if local.generic:
            return {'ids':[global_id(u.ns,k) for k in group],'qualified':self.origin(fid)['qualified'],
                    'previous_template_sha256':before,'template_sha256':digest}
        return {'id':fid,'qualified':self.origin(fid)['qualified'],'previous':nr.digest(old),'sha256':nr.digest(updated)}
