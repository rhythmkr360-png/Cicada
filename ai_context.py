"""Read-only compact, snapshot-bound AI editing contexts for Niral.

Text is a view, never a replacement for source/lock files. Only an exact
reviewed std export with a versioned contract can terminate a dependency
walk; unknown called implementations are included as authored source.
"""
from __future__ import annotations

import base64
from collections import defaultdict, deque
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from parallel_jobs import callee_id
from named_source import select as source_select
from context_contracts import recognized, contract
import declarative
import aggregate_updates
import integer_pairs
import scoped_cleanup
import slice_context
import compact_guide

FORMAT=1
CARD="Niral: :names @id:alias(name:type)ret; numeric @id(types)ret $slots. i wrap64,d float64,b T/F; I/D/B arrays (I(n),A[j]),r(fields)(...) record; := declare, += update, ^ return, ? branch, ~ loop, l length,f release; &id test. @<i:id,d:id> t/a parameter; .t current type. :use module; module.export/family.i/d/b/t; numeric @id local."
OWNERSHIP={
'checked':'Checked: aggregate params borrowed; writer exclusive; new owners move or release, no escaped loans.',
'manual':'Manual: explicit aggregate release; handles can alias. Do not assume checked ownership.',
}
FALLBACK='View only. Retrieve --mode whole/catalog or --library source; --exact-inputs audits bytes. Patch --expect-context snapshot; target digests in JSON. External tests not indexed.'


def digest(data):
    return hashlib.sha256(data.encode() if isinstance(data,str) else data).hexdigest()


def stable(obj):
    return json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(',',':'))


def project_inputs(project):
    """All *validated bytes*, including the exact package lock, no rescan."""
    return {project.path.resolve():project.manifest,**project.descriptors,**project.disk_versions}


def snapshot(root,inputs,ownership):
    rows={path.relative_to(root).as_posix():digest(data) for path,data in inputs.items()}
    payload={'format':FORMAT,'ownership':ownership,'files':rows}
    return digest(stable(payload)),rows


def project_snapshot(projects,ownership,error):
    if not projects:raise error('context needs at least one project')
    root=projects[0].root; inputs={}
    for p in projects:
        if p.root!=root:raise error('combined projects must have the same root directory')
        for path,data in project_inputs(p).items():
            if path in inputs and inputs[path]!=data:raise error('project inputs changed between root reads')
            inputs[path]=data
    return root,inputs,*snapshot(root,inputs,ownership)


@dataclass
class Unit:
    name:str
    ns:int
    file:str
    descriptor:str
    data:bytes
    src:str|None
    fs:dict
    exports:dict
    imports:dict
    uses:tuple
    package:str|None=None
    version:str|None=None
    trusted:bool=False


class Context:
    def __init__(self,nr,paths,ownership='checked'):
        self.nr=nr; self.error=nr.Error; self.ownership=ownership
        self.units={};self.functions={};self.calls={};self.callers=defaultdict(set)
        self.groups={};self.contracts={};self.projects=[];self.pins={}
        files=[Path(p) for p in paths]
        if not 1<=len(files)<=32 or len({p.resolve() for p in files})!=len(files):
            raise self.error('context expects 1..32 distinct input roots')
        if files[0].suffix=='.nproj':
            if any(p.suffix!='.nproj' for p in files):raise self.error('cannot mix projects and standalone input')
            from niral_project import Project
            self.projects=[Project(nr,p) for p in files]
            self.root,self.inputs,self.snapshot_sha,self.file_hashes=project_snapshot(self.projects,ownership,self.error)
            self.root_entries=[]
            for p in self.projects:
                fs=p.linked(ownership)
                package_names=[]
                if p.packages:
                    for name,pin in p.packages.pins.items():
                        item=(pin['version'],pin['path'],tuple(sorted(p.packages.requires[name].items())))
                        if name in self.pins and self.pins[name]!=item:
                            raise self.error('combined roots pin incompatible package '+name)
                        self.pins[name]=item
                        package_names.append(name)
                self.root_entries.append((p.path.name,tuple(sorted(p.units)),tuple(sorted(package_names))))
                for name,u in p.units.items():
                    pkg=p.packages.owners.get(name) if p.packages else None
                    ver=p.packages.pins[pkg]['version'] if pkg else None
                    unit=Unit(name,u.ns,u.file,u.descriptor,u.data,u.src,u.fs,u.exports,u.imports,u.uses,
                              pkg,ver,recognized(p,u))
                    if name in self.units:
                        old=self.units[name]
                        # A shared source is deduplicated only if its local
                        # namespace and all resolution metadata agree.
                        attrs=('ns','file','data','exports','imports','uses','package','version','trusted')
                        if any(getattr(old,a)!=getattr(unit,a) for a in attrs):
                            raise self.error('conflicting module '+name+' across project roots; retrieve separately')
                    else:
                        if any(old.file==unit.file for old in self.units.values()):
                            raise self.error('same file has different module identities across project roots')
                        self.units[name]=unit
                    if unit.trusted:
                        for lid in u.fs:
                            summary=contract(u,lid)
                            if summary:self.contracts[(name,lid)]=summary
                for f in fs:
                    key=p.owners[f.id]
                    calls={p.owners[dest] for x in nr.walk(f.body) if (dest:=callee_id(x)) is not None}|{p.owners[dest] for dest in f.vector_inline_deps}
                    self.add_function(key,f,calls)
        else:
            if len(files)!=1:raise self.error('--also requires project roots')
            path=files[0]
            if path.is_symlink():raise self.error('standalone context input must not be a symlink')
            self.root=path.parent.resolve(strict=True)
            data=path.read_bytes()
            fs,src=nr.parse_bytes(data);nr.Checker(fs).check(ownership)
            self.inputs={path.resolve():data}
            self.snapshot_sha,self.file_hashes=snapshot(self.root,self.inputs,ownership)
            self.units['']=Unit('',0,path.name,path.name,data,src,{f.id:f for f in fs},{},{},())
            self.root_entries=[(path.name,('',),())]
            for f in fs:
                self.add_function(('',f.id),f,{('',dest) for x in nr.walk(f.body) if (dest:=callee_id(x)) is not None}|{('',dest) for dest in f.vector_inline_deps})
        for key,children in self.calls.items():
            for child in children:
                if child not in self.functions:raise self.error('unresolved context dependency '+self.label(child))
                self.callers[child].add(key)
        for name,u in self.units.items():
            groups=defaultdict(set)
            for lid,f in u.fs.items():
                # Binary functions have no source span, so never conflate them.
                tag=f.span if u.src is not None else (lid,lid)
                groups[tag].add((name,lid))
            for members in groups.values():
                for key in members:self.groups[key]=members

    def add_function(self,key,f,calls):
        if key in self.functions:
            # A shared module can use concrete linked IDs differently, but
            # logical caller edges must agree across the checked roots.
            if self.calls[key]!=calls:raise self.error('conflicting dependency graph for '+self.label(key))
        else:
            self.functions[key]=f;self.calls[key]=calls

    def label(self,key):
        name,lid=key;f=self.units[name].fs[lid]
        return (name+'.' if name else '')+('&' if f.test else '@')+str(lid)

    def labels(self,keys):return [self.label(k) for k in sorted(keys)]

    def targets(self,names):
        selected=set()
        for name in names:
            candidates=set()
            if self.projects:
                for p in self.projects:
                    try:candidates.add(p.owners[p.select(name)])
                    except self.error:pass
            else:
                u=self.units['']
                fid=source_select(u.fs.values(),name,self.error)
                if fid is None:
                    try:fid=int(name.lstrip('@&'))
                    except ValueError:fid=None
                if fid in u.fs:candidates.add(('',fid))
            if len(candidates)!=1:raise self.error('unknown or ambiguous context target '+name+'; qualify by module')
            selected.update(self.groups[next(iter(candidates))])
        return selected

    def ancestors(self,targets):
        seen=set(targets);todo=deque(targets)
        while todo:
            k=todo.popleft()
            for caller in self.callers[k]:
                if caller not in seen:seen.add(caller);todo.append(caller)
        return seen

    def select(self,mode,targets,library,include=frozenset()):
        affected=self.ancestors(targets)
        if mode=='slice-catalog':
            if self.ownership!='checked' or targets or include:
                raise self.error('slice-catalog requires checked mode and no target/include')
            return set(),set(),set()
        if mode=='literal':
            slice_context.validate(self,targets)
            if library!='interface':raise self.error('literal view requires --library interface; use slice/focused for source')
            bodies=set(targets)|set(include)
            # Full impacted embedded tests; direct reviewed APIs. Other helper
            # and caller bodies are explicitly summarized, not assumed pure.
            slice_context.add_tests(self,bodies,set(),affected,library)
            apis={q for k in bodies for q in self.calls[k] if q not in bodies and q in self.contracts}
            return bodies,apis,affected
        if mode=='slice':
            slice_context.validate(self,targets)
            roots=set(targets)|set(include)
        elif mode=='focused':
            roots=affected|set(include)
        elif mode=='whole':
            roots={k for k in self.functions if library=='source' or not self.units[k[0]].package}|affected|set(include)
        elif mode=='catalog':
            return set(),set(),affected
        else:raise self.error('invalid context mode')
        bodies=set();apis=set();todo=deque(sorted(roots))
        while todo:
            key=todo.popleft()
            if key in bodies:continue
            if library=='interface' and key in self.contracts and key not in roots:
                apis.add(key);continue
            for sibling in sorted(self.groups[key]):
                if sibling not in bodies:
                    bodies.add(sibling);apis.discard(sibling)
                    todo.extend(sorted(self.calls[sibling]))
        if mode=='slice':slice_context.add_tests(self,bodies,apis,affected,library)
        return bodies,apis,affected

    def provenance(self,targets):
        result=[];seen=set()
        for key in sorted(targets):
            if key in seen:continue
            members=self.groups[key];seen.update(members)
            name,lid=key;u=self.units[name];f=u.fs[lid]
            # Project.patch uses the linked digest for ordinary numeric IDs.
            if f.named:kind,h='source',f.named[2]
            elif f.generic:kind,h='template',f.generic[2]
            else:kind,h='ast',self.nr.digest(self.functions[key])
            result.append({'ids':self.labels(members),'file':u.file,'digest_kind':kind,'sha256':h,'read_only':bool(u.package)})
        return result

    def source(self,unit,selected):
        """Exact whole body, or exact authored declarations with adjacent trivia."""
        chosen={lid for name,lid in selected if name==unit.name}
        if unit.src is None:
            return '\n'.join(self.nr.fmtfn(f) for lid,f in unit.fs.items() if lid in chosen)+'\n','packed-canonical'
        if chosen==set(unit.fs):return unit.src,'whole'
        groups={}
        for lid,f in unit.fs.items():groups.setdefault(f.span,set()).add(lid)
        spans=sorted(groups)
        if not spans:return unit.src,'whole'
        out=[unit.src[:spans[0][0]]]
        last=spans[0][0]
        for a,b in spans:
            if groups[(a,b)]&chosen:
                out.append(unit.src[last:a]+unit.src[a:b]+'\n')
            last=b
        return ''.join(out),'focused-fragments'

    def packet(self,mode,targets,library,card=True,include=frozenset(),guide='full'):
        if guide not in ('full','compact'):raise self.error('invalid model guide')
        bodies,apis,affected=self.select(mode,targets,library,include)
        omitted=set(self.functions)-bodies-apis
        records=[]
        for name,u in sorted(self.units.items()):
            here={k for k in bodies if k[0]==name}
            iface={k for k in apis if k[0]==name}
            editable={lid for lid,f in u.fs.items() if f.named and not u.package and u.src is not None}
            if mode=='slice-catalog' and not editable:continue
            if not here and not iface and mode not in ('catalog','slice-catalog'):continue
            r={'name':name,'ns':u.ns,'file':u.file,'descriptor':u.descriptor,
               'package':u.package,'version':u.version,'exports':u.exports if here or mode=='catalog' else {k:v for k,v in u.exports.items() if mode=='slice-catalog' and v in editable},
               'imports':u.imports if here or mode=='catalog' else {},'uses':u.uses if here or mode=='catalog' else (),
               'body_ids':self.labels(here),'apis':[],
               'named_mode':any(u.fs[lid].named for _,lid in here),
               'foreign':any(u.fs[lid].body.op=='foreign' for _,lid in here)}
            if here:
                r['source'],r['style']=self.source(u,here)
                if any(u.fs[lid].script for _,lid in here):r['script']=True
                if any(u.fs[lid].managed for _,lid in here):r['managed']=True
                shortcuts=sorted({k for _,lid in here for k in u.fs[lid].shortcuts})
                if shortcuts:r['shortcuts']=shortcuts
                if r['named_mode']:
                    forms=declarative.used_forms(self.nr.Parser(r['source'],project_imports=True).ts)
                    if forms:r['forms']=forms
            # Group only called/required concrete variants of the same proven family.
            descriptions={}
            for key in sorted(iface):
                family,label,meaning=self.contracts[key]
                descriptions.setdefault((family,meaning),[]).append((label,self.nr.sig(u.fs[key[1]])))
            r['apis']=[{'family':f,'contract':meaning,'exports':variants}
                       for (f,meaning),variants in sorted(descriptions.items())]
            if mode in ('catalog','slice-catalog'):
                r['symbols']=[(self.nr.sig(f),f.named[0]+('.'+f.named[1] if f.named[1] else '') if f.named and f.named[0] else '')
                              for f in u.fs.values() if mode=='catalog' or f.id in editable]
            records.append(r)
        report={'format':FORMAT,'mode':mode,'library':library,'ownership':self.ownership,
                'snapshot_sha256':self.snapshot_sha,'roots':self.root_entries,'packages':self.pins,
                'targets':self.provenance(targets),'included':self.labels(include),'affected':self.labels(affected-targets),
                'affected_tests':self.labels({k for k in affected if self.functions[k].test}),
                'units':records,'package_modules':sorted(n for n,u in self.units.items() if u.package),'omitted_function_count':len(omitted),
                'interface_body_count':len(apis),
                'omitted_modules':sorted(set(self.units)-{r['name'] for r in records}),
                'card':(CARD+' '+OWNERSHIP[self.ownership]) if card else OWNERSHIP[self.ownership],
                'fallback':FALLBACK}
        forms={k for u in records for k in u.get('forms',())}
        if card and forms:report['card']+=' '+declarative.card(forms)
        if card and any(u.get('script') for u in records):report['card']+=' Top-level script is @0()i; fallthrough 0.'
        if card and any(u.get('managed') for u in records):report['card']+=' '+scoped_cleanup.CARD
        shortcuts=shortcut_card(records)
        if card and shortcuts:report['card']+=' '+shortcuts
        if mode in ('slice','literal'):
            report['slice']=slice_context.describe(self,targets,bodies,apis,affected)
            if mode=='literal':
                report['slice']['scope']=('Literal-only edit view: exact target, requested bodies and impacted embedded tests; '
                    'called implementations may be omitted, including transitive helpers. Signatures, effects and use excerpts '
                    'are not behavioral equivalence proofs. Change one numeric/boolean literal token only; use patch --literal-only. '
                    'Retrieve missing behavior and validate tests as needed; never use this scope for general edits.')
                report['literal_only']=True
            report['fallback']=report['slice']['scope']+(' Retrieve --include SYMBOL or --mode slice/focused/whole with --expect-context.' if mode=='literal' else ' Retrieve --include SYMBOL or --mode focused/whole with --expect-context.')
        report['text']=render(report)
        g=compact_guide.render(report,self.nr.Parser,model_card,OWNERSHIP) if guide=='compact' else model_card(report)
        if mode in ('slice','literal'):report['model_text']=slice_context.render_model(report,g,compact=guide=='compact')
        elif mode=='slice-catalog':report['model_text']=slice_context.catalog_model(report)
        else:report['model_text']=render_model(report,g,compact=guide=='compact')
        return report

    def exact(self):
        return {'format':FORMAT,'snapshot_sha256':self.snapshot_sha,'ownership':self.ownership,
                'encoding':'base64','inputs':{p.relative_to(self.root).as_posix():base64.b64encode(v).decode('ascii')
                                           for p,v in sorted(self.inputs.items())},
                'file_sha256':self.file_hashes}


def render(r):
    lines=[f"NIRALCTX{r['format']} {r['ownership']} {r['mode']} {r['library']} snapshot={r['snapshot_sha256']}"]
    for root,modules,packages in r['roots']:
        # Root paths plus module membership and validated pins, not duplicated JSON.
        text='root '+root
        if any(modules):text+=': '+','.join(modules)
        if packages:text+=' lock='+root.rsplit('.',1)[0]+'.nlock '+','.join(packages)
        lines.append(text)
    for name,(version,path,requires) in sorted(r['packages'].items()):
        text=f'pin {name}@{version} {path}'
        if requires:text+=' requires '+','.join(n+'@'+v for n,v in requires)
        lines.append(text)
    if r['card']:lines.append(r['card'])
    if any(u['foreign'] for u in r['units']):lines.append('Foreign calls require exact --allow-ffi approval; checked mode rejects FFI.')
    for t in r['targets']:
        lines.append('target '+','.join(t['ids'])+' '+t['file']+(' read-only' if t['read_only'] else ''))
    if r['included']:lines.append('include '+','.join(r['included']))
    if r['affected']:lines.append('affected '+','.join(r['affected']))
    if r['affected_tests']:lines.append('tests '+','.join(r['affected_tests']))
    for u in r['units']:
        name=u['name'];line=(f'module {name}#{u["ns"]} ' if name else 'file ')+u['file']
        if u['package']:line+=' locked '+u['package']
        if not u['package'] and u['descriptor']!=u['file'] and u['descriptor'].endswith('.nmod'):line+=' descriptor='+u['descriptor']
        lines.append(line)
        if u['exports']:lines.append('exports '+','.join(f'{k}={v}' for k,v in sorted(u['exports'].items())))
        if u['imports']:lines.append('imports '+','.join(f'@{k}={v}' for k,v in sorted(u['imports'].items())))
        if u['uses'] and 'source' not in u:lines.append('uses '+','.join(u['uses']))
        if 'source' in u:
            if u['style']!='whole':lines.append('['+u['style']+']')
            lines.append(u['source'].rstrip())
        if 'symbols' in u:
            for sig,alias in u['symbols']:lines.append(sig+(' '+alias if alias else ''))
        if u['apis']:lines.append('Exact std contracts: arrays read-only except fill; new results owned.')
        for api in u['apis']:
            # Public import spelling and concrete local signature/ID retained.
            entries=[]
            for label,sig in api['exports']:
                suffix=label[len(api['family'])+1:] if label.startswith(api['family']+'_') else ''
                entries.append(('.'+suffix if suffix else '')+sig)
            lines.append('api '+name+'.'+api['family']+' '+','.join(entries)+' '+api['contract'])
    lines.append('API-only bodies '+str(r['interface_body_count'])+'; other omitted '+str(r['omitted_function_count'])+' definitions'
                 +(' modules='+','.join(r['omitted_modules']) if r['omitted_modules'] else ''))
    if r['mode'] in ('slice','literal'):lines.extend(slice_context.summary_lines(r['slice']))
    lines.append(r['fallback'])
    return '\n'.join(lines)+'\n'


def grouped_labels(labels):
    groups={}
    for label in labels:
        module,sep,local=label.rpartition('.')
        groups.setdefault(module if sep else '',[]).append(local if sep else label)
    return ' '.join((name+':' if name else '')+','.join(ids) for name,ids in groups.items())


def shortcut_card(units):
    kinds={k for u in units for k in u.get('shortcuts',())}
    parts=[]
    if 'group_decl' in kinds:parts.append('a,b:=scalar literal; or a,b:i=E; evaluate once, scalar copies.')
    if 'multi_print' in kinds:parts.append('!a,b; prints each sequentially.')
    if 'chain' in kinds:parts.append('?/~ a<b<=c: ordered chain, middle once, short-circuit; can combine &&/||/! in conditions.')
    if 'default_i' in kinds:parts.append('Named omitted arg/return=i; foreign explicit.')
    if 'single_body' in kinds:parts.append('?/~ /for :stmt; scoped, :else nearest if.')
    if 'map_block' in kinds:parts.append('map {S;yield E;}: readonly j, one store before local drops; no return.')
    if 'divmod' in kinds:parts.append(integer_pairs.CARD)
    if 'vectors' in kinds:
        import named_vectors
        parts.append(named_vectors.CARD)
        if 'vector_return' in kinds:parts.append(named_vectors.RETURN_CARD)
    if 'stream_map' in kinds:parts.append('Stream map: fresh typed result, one output per pair/block in order.')
    updates=aggregate_updates.card(kinds)
    if updates:parts.append(updates)
    if 'array_of' in kinds:
        rule=['of named A: full length once' + ('; A[lo:hi] absolute, bounds LTR once, no clip/copy' if 'array_window' in kinds else '')+'.']
        if 'array_identity' in kinds:rule.append('Bare of=element.')
        if 'array_projection' in kinds:rule.append('[j,]x scalar once/visit.')
        if 'array_body' in kinds:rule.append('Body j/x/A no rebind; element writes checked.')
        if 'array_alloc' in kinds:rule.append('Allocated of forms whole A.')
        parts.append(' '.join(rule))
    return ' '.join(parts)


def model_card(r):
    # Only omit syntax descriptions for absent source forms; ownership and all
    # API obligations remain. This is a card, not a new source grammar.
    src=[u['source'] for u in r['units'] if 'source' in u]
    named=any(u['named_mode'] for u in r['units'] if 'source' in u);numeric=any(not u['named_mode'] for u in r['units'] if 'source' in u)
    parts=[]
    if r['card']!=OWNERSHIP[r['ownership']]:
        if named:parts.append(':names @id:alias(name:type)ret;')
        if numeric:parts.append('numeric @id(types)ret $slots;')
        parts.append('i wrap64,d f64,b T/F; I/D/B arrays,r record; A[j], := declare, += update, ^ return, ? branch, ~ loop, l length,f release; & test.')
        if any('@<' in s for s in src):parts.append('@<i:id,d:id> t/a element/array; .t current type.')
        if any(u['uses'] or u['imports'] for u in r['units']):parts.append(':use M; M.export/family.i/d/b/t; @id local.')
        forms={k for u in r['units'] for k in u.get('forms',())}
        if forms:parts.append(declarative.card(forms))
        if any(u.get('script') for u in r['units']):parts.append('Top-level script is @0()i; fallthrough 0.')
        if any(u.get('managed') for u in r['units']):parts.append(scoped_cleanup.CARD)
        shortcuts=shortcut_card(r['units'])
        if shortcuts:parts.append(shortcuts)
    parts.append(OWNERSHIP[r['ownership']])
    return ' '.join(parts)


# Exact type-family schemas for the reviewed contracts. Concrete public export
# names, local IDs and full signatures remain in the machine packet.
SCHEMAS={
 'seq':{'bound':'(A,t,b)i','first':'(A,t)i','contains':'(A,t)b','count':'(A,t)i','copy':'(A)A',
        'fill':'(A,t)i','slice':'(A,i,i)A','sum':'(A)t','min':'(A,t)t','max':'(A,t)t',
        'count_above':'(A,t)i','clamp':'(A,t,t)A'},
 'num':{'min':'(t,t)t','max':'(t,t)t','clamp':'(t,t,t)t','checked_add':'(ii)r(bi)','checked_sum':'(I)r(bi)'},
}


def render_model(r,guide=None,compact=False):
    """Semantic prompt view. Snapshot, namespace IDs and exact hashes go to
    the host in the surrounding JSON, not into generated source or model text.
    """
    lines=[f'Cicada v1 {r["mode"]}/{r["library"]}; local IDs.' if compact else f'Niral context v1 {r["mode"]} {r["library"]} (local IDs)']
    packages=set(r['package_modules'])
    for root,modules,_ in r['roots']:
        app=[m for m in modules if m and m not in packages]
        # A standalone root and its sole body otherwise repeat the same path.
        if not(compact and not app and len(r['roots'])==len(r['units'])==1
               and r['units'][0]['file']==root and 'source' in r['units'][0]):
            lines.append(root+(' '+','.join(app) if app else ''))
    for name,(version,path,requires) in sorted(r['packages'].items()):
        q=f'Locked {name}@{version} {path}'
        if requires:q+=' requires '+','.join(k+'@'+v for k,v in requires)
        lines.append(q)
    lines.append(model_card(r) if guide is None else guide)
    if any(u['foreign'] for u in r['units']):lines.append('Foreign calls need exact --allow-ffi approval; no checked-mode FFI.')
    if r['targets']:
        lines.append('Target '+grouped_labels([i for v in r['targets'] for i in v['ids']]))
        if any(v['read_only'] for v in r['targets']):lines.append('Locked targets read-only.')
    if r['included']:lines.append('Related '+grouped_labels(r['included']))
    if r['affected']:lines.append('Affected '+grouped_labels(r['affected']))
    if r['affected_tests']:lines.append('Tests '+grouped_labels(r['affected_tests']))
    any_api=any(u['apis'] for u in r['units'])
    if any_api:lines.append('Exact locked API contracts; A=I/D/B of t=i/d/b. Arrays read-only except fill; new results owned.')
    for u in r['units']:
        if 'source' in u or 'symbols' in u:
            lines.append((u['name']+' ' if u['name'] else '')+u['file']+(' locked' if u['package'] else ''))
            if u['exports']:lines.append('exports '+','.join(f'{k}={v}' for k,v in sorted(u['exports'].items())))
            if u['imports']:lines.append('imports '+','.join(f'@{k}={v}' for k,v in sorted(u['imports'].items())))
            if u['uses'] and 'source' not in u:lines.append('uses '+','.join(u['uses']))
            if 'source' in u:
                if u.get('style')=='packed-canonical':lines.append('Packed canonical projection; no authored text.')
                lines.append(u['source'].rstrip())
            if 'symbols' in u:
                for sig,alias in u['symbols']:lines.append(sig+(' '+alias if alias else ''))
        for api in u['apis']:
            family=api['family'];variants=api['exports']
            suffixes=[label[len(family)+1:] for label,_ in variants if label.startswith(family+'_')]
            if len(variants)>1 and len(suffixes)==len(variants):
                sig=SCHEMAS[u['name']][family]
                spelling=family+'.'+'/'.join(suffixes)
            else:
                label,local=variants[0]
                spelling=family+('.'+suffixes[0] if suffixes else '')
                sig=local[local.index('('):]
            lines.append(u['name']+'.'+spelling+sig+' '+api['contract'])
    if compact:
        omission=(f'Omitted: {r["interface_body_count"]} API, {r["omitted_function_count"]} other.' if r['interface_body_count'] or r['omitted_function_count'] else 'No omissions.')
        lines.append(omission+' View only; snapshot-bound patch. Retrieve whole/source/catalog or --guide full. External tests separate.')
    else:
        lines.append(f'API-only {r["interface_body_count"]}; other omitted {r["omitted_function_count"]}. View only; retrieve whole/source/catalog as needed. Host binds patch to snapshot; external tests separate.')
    return '\n'.join(lines)+'\n'

def choose(ctx,mode,targets,library,card,metric='bytes',include=frozenset(),model_view=False,guide='full'):
    if mode=='auto':
        if not targets:return ctx.packet('whole',targets,library,card,include,guide)
        a=ctx.packet('focused',targets,library,card,include,guide);b=ctx.packet('whole',targets,library,card,include,guide)
        field='model_text' if model_view else 'text'
        if metric=='bytes':count=lambda p:len(p[field].encode())
        else:
            try:import tiktoken
            except ImportError:raise ctx.error('--metric '+metric+' requires optional tiktoken')
            enc=tiktoken.get_encoding(metric)
            count=lambda p:len(enc.encode_ordinary(p[field]))
        return a if count(a)<count(b) else b
    if mode=='focused' and not targets:raise ctx.error('focused context needs at least one --target')
    return ctx.packet(mode,targets,library,card,include,guide)


def run(nr,args):
    ctx=Context(nr,[args.file,*args.also],args.ownership)
    if args.expect_context and args.expect_context!=ctx.snapshot_sha:raise nr.Error('context snapshot digest mismatch; retrieve current context')
    if args.exact_inputs:
        if args.target or args.include:raise nr.Error('--exact-inputs audits the entire snapshot, not selected targets')
        print(json.dumps(ctx.exact(),separators=(',',':')));return 0
    if args.model_payload and not args.json:raise nr.Error('--model-payload requires --json; host must retain snapshot provenance')
    r=choose(ctx,args.mode,ctx.targets(args.target),args.library,not args.no_card,args.metric,ctx.targets(args.include),args.model_payload,
             args.guide or ('compact' if args.model_payload else 'full'))
    if args.json:print(json.dumps(r,ensure_ascii=True,separators=(',',':')))
    else:print(r['text'],end='')
    return 0


def guard_patch(nr,args,project,fs,src):
    """Bind a requested patch to the exact retrieved snapshot."""
    args.context_projects=[]
    if args.also and not args.expect_context:
        raise nr.Error('patch --also requires --expect-context')
    if not args.expect_context:return
    if project:
        from niral_project import Project
        rest=[Project(nr,Path(p)) for p in args.also]
        if len({p.path.resolve() for p in [project,*rest]})!=len(rest)+1:
            raise nr.Error('patch context project roots must be distinct')
        for p in rest:
            mode='checked' if args.ownership=='checked' and any(f.requires_checked for u in p.units.values() for f in u.fs.values()) else 'manual'
            p.linked(mode)
        _,_,value,_=project_snapshot([project,*rest],args.ownership,nr.Error)
        args.context_projects=rest
    else:
        if args.also:raise nr.Error('patch --also requires project roots')
        path=Path(args.file)
        raw=path.read_bytes()
        # Refuse a source read racing between parse and digest.
        if src is not None and src.encode()!=raw or src is None and nr.pack(fs)!=raw:
            raise nr.Error('input changed during context-bound patch')
        value,_=snapshot(path.parent.resolve(strict=True),{path.resolve():raw},args.ownership)
        args.context_raw=raw
    if value!=args.expect_context:raise nr.Error('context snapshot digest mismatch; retrieve current context')


def check_standalone_current(nr,args):
    if hasattr(args,'context_raw') and Path(args.file).read_bytes()!=args.context_raw:
        raise nr.Error('source changed during context-bound patch; retrieve current context')


def validate_other_roots(nr,args,source_path,payload):
    """Preflight every explicitly included consumer against proposed bytes."""
    if not getattr(args,'context_projects',None):return
    from niral_project import Project
    for old in args.context_projects:
        fresh=Project(nr,old.path,override=(source_path,payload) if source_path in old.disk_versions else None)
        fresh.linked(args.ownership)
        if project_inputs(fresh)!=project_inputs(old):
            raise nr.Error('other context project inputs changed; retrieve current context')
