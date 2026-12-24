"""Independent bounded-integer inference + tie-break edit (not a speed benchmark).

Preprocessing, dense hidden/output layers and residual merge have the same
algorithms, buffer lifetimes and public function boundaries in both spellings.
No neural/declarative runtime primitives; none of the dense weights are constant
in the function source. Hidden driver data are excluded in both prompt counts.
"""
from pathlib import Path
import json
import random
import tempfile

TASK=('Edit winner so tied maximum logits choose the last index instead of the first. '
      'Preserve empty output -1, all stages, function signatures and callers. Return the entire replacement declaration. '
      'Inputs have matching dimensions and bounded integer values; all intermediates fit signed 64-bit.\n')
LOOP=(
'@1:prepare(v:I,center:I,scale:I)I{out:=I(l(v));j:=0;~j<l(v){out[j]=(v[j]-center[j])*scale[j];j+=1;}^out;}',
'@2:dotRow(v:I,w:I,base:i)i{acc:=0;k:=0;~k<l(v){acc+=v[k]*w[base+k];k+=1;}^acc;}',
'@3:activate(value:i,hidden:b)i{?hidden&&value<0{^0;}^value;}',
'@4:dense(v:I,w:I,bias:I,hidden:b)I{out:=I(l(bias));j:=0;~j<l(bias){out[j]=activate(dotRow(v,w,j*l(v))+bias[j],hidden);j+=1;}^out;}',
'@5:merge(v:I,skip:I)I{out:=I(l(v));j:=0;~j<l(v){out[j]=v[j]+skip[j];j+=1;}^out;}',
'@6:winner(v:I)i{?l(v)==0{^-1;}best:=0;j:=1;~j<l(v){?v[j]>v[best]{best=j;}j+=1;}^best;}',
'@7:predict(v:I,center:I,scale:I,w1:I,b1:I,w2:I,b2:I,skip:I)i{p:=prepare(v,center,scale);h:=dense(p,w1,b1,T);f(p);q:=dense(h,w2,b2,F);f(h);logits:=merge(q,skip);f(q);answer:=winner(logits);f(logits);^answer;}',
)
NEW=(
'@1:prepare(v:I,center:I,scale:I)I=map j in l(v):(v[j]-center[j])*scale[j]',
'@2:dotRow(v:I,w:I,base:i)i=fold acc=0,k in l(v):acc+v[k]*w[base+k]',
LOOP[2],
'@4:dense(v:I,w:I,bias:I,hidden:b)I=map j in l(bias):activate(dotRow(v,w,j*l(v))+bias[j],hidden)',
'@5:merge(v:I,skip:I)I=map j in l(v):v[j]+skip[j]',
'@6:winner(v:I)i{?l(v)==0{^-1;}best:=0;for j in 1,l(v){?v[j]>v[best]{best=j;}}^best;}',
LOOP[6],
)

def samples():
    g=random.Random(673)
    rows=[]
    for n,h,m in ((0,0,0),(0,2,3),(4,0,3),(3,2,0),(1,1,1),(4,3,3),(7,5,4),(10,6,7)):
        for zero in (True,False,False):
            vals=lambda k:[g.randint(-4,4) for _ in range(k)]
            rows.append([vals(n),vals(n),vals(n),vals(n*h),vals(h),[0]*(h*m) if zero else vals(h*m),[0]*m if zero else vals(m),[0]*m if zero else vals(m)])
    return rows

def generated(edited):
    truth=[];blocks=[];tie_edits=0
    for v,c,sc,w1,b1,w2,b2,sk in samples():
        p=[(x-y)*z for x,y,z in zip(v,c,sc)]
        def layer(x,w,b):
            return [sum(a*i for a,i in zip(x,w[j*len(x):(j+1)*len(x)]))+bias for j,bias in enumerate(b)]
        h=list(map(lambda x:max(0,x),layer(p,w1,b1)));q=layer(h,w2,b2)
        logits=[a+b for a,b in zip(q,sk)]
        idx=([i for i,x in enumerate(logits) if x==max(logits)] if logits else [-1])
        answer=idx[-1 if edited else 0];tie_edits+=int(idx[0]!=idx[-1])
        truth.extend([*p,*h,*q,*logits,answer,answer,*v])
        nrs=''
        for var,vv in zip(('v','c','sc','w1','b1','w2','b2','sk'),(v,c,sc,w1,b1,w2,b2,sk)):
            nrs+=f'{var}:=I({len(vv)});'+''.join(f'{var}[{j}]={value};' for j,value in enumerate(vv))
        nrs+='p:=prepare(v,c,sc);h:=dense(p,w1,b1,T);q:=dense(h,w2,b2,F);logits:=merge(q,sk);'
        for name,values in (('p',p),('h',h),('q',q),('logits',logits)):
            nrs+=''.join(f'!{name}[{j}];' for j in range(len(values)))
        nrs+='!winner(logits);!predict(v,c,sc,w1,b1,w2,b2,sk);'+''.join(f'!v[{j}];' for j in range(len(v)))
        nrs+=''.join(f'f({name});' for name in ('p','h','q','logits','v','c','sc','w1','b1','w2','b2','sk'))
        blocks.append('{'+nrs+'}')
    return '@0()i{'+''.join(blocks)+'^0;}',truth,tie_edits

def verify(encoders,nr,ac,std,cross):
    out={}
    for style,functions in (('loop',LOOP),('new',NEW)):
        src=':names\n'+'\n'.join(functions)+'\n'
        change=functions[5].replace('>v[best]','>=v[best]')
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/'classifier.nr';p.write_text(src)
            ctx=ac.Context(nr,[p],'checked');ids=ctx.targets(['winner'])
            whole=ctx.packet('whole',ids,'interface');focused=ctx.packet('focused',ids,'interface')
            texts={'application':src,'whole_input':TASK+whole['model_text'],'focused_input':TASK+focused['model_text'],
                   'edited_declaration_output':change}
            row={'counts':{},'oracle':{}}
            for e in encoders:
                ct={k:len(e.encode_ordinary(v)) for k,v in texts.items()}
                ct['whole_input_plus_edit']=ct['whole_input']+ct['edited_declaration_output']
                ct['focused_input_plus_edit']=ct['focused_input']+ct['edited_declaration_output']
                row['counts'][e.name]=ct
            std.cli(d,'patch',p,'winner','--definition',change,'--ownership','checked','--expect-context',ctx.snapshot_sha,
                    '--expect',whole['targets'][0]['sha256'])
            after=p.read_text()
            if after!=src.replace(functions[5],change):raise ValueError('edited another function')
            for edited,program in ((False,src),(True,after)):
                driver,expected,changed=generated(edited)
                if not changed:raise ValueError('tie-break edit not exercised')
                p.write_text(program+driver+'\n');wire=d/'app.nb';exe=d/'app'
                std.cli(d,'pack',p,'--ownership','checked','-o',wire);images=[]
                for path in (p,wire):
                    std.cli(d,'build',path,'--ownership','checked','-O2','-o',exe)
                    got=list(map(int,cross.command(d,exe).split()))
                    if got!=expected:raise ValueError('inference outputs differ from oracle')
                    images.append(exe.read_bytes())
                if images[0]!=images[1]:raise ValueError('source/packed inference executables differ')
                row['oracle']['edited' if edited else 'original']={'outputs':len(expected),'output_sha256':cross.sha(cross.json_text(expected)),
                         'image_sha256':cross.sha(images[0]),'changed_tied_samples':changed}
            out[style]=row
    return {'task':TASK,'samples':len(samples()),'seed':673,'modes':out,
            'scope':'Integer inference stages plus one scripted CLI patch. Not a training, accuracy, runtime, physical GPU or model-token benchmark.'}
