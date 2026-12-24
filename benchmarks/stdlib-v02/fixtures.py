"""Authored fixed-task rewrites; no changes to previous reference implementations."""
import json
from programs import S

PIN={'std':{'path':'std-v2/std.npkg','version':'0.2.0'}}

def manifest(path,modules):
    return S(path,context=json.dumps({'format':1,'modules':modules,'packages':PIN},separators=(',',':')))

SEARCH=(
S('search.nr',context=':names\n:use seq;',
bound='@<i:21,d:22>:bound(v:a,key:t,upper:b)i=seq.bound.t(v,key,upper)',
first='@<i:31,d:32>:first(v:a,key:t)i=seq.first.t(v,key)',
contains='@<i:51,d:52>:contains(v:a,key:t)b=first.t(v,key)>=0',
count='@<i:41,d:42>:count(v:a,key:t)i=seq.count.t(v,key)'),
manifest('search.nproj',{'app':{'id':0,'file':'search.nr'}}),
)
SIGNAL=(
S('signal.nr',context=':names\n:use seq;\n:use num;',
clip='@1:clip(v:i,cap:i)i=num.clamp.i(v,0,cap)',
normalize='@2:normalize(v:I,cap:i)I=seq.clamp.i(v,0,cap)',
rolling="""@4:rolling(v:I,cap:i,width:i)I{
 clean:=normalize(v,cap);out:=I(l(clean));j:=0;total:=0;
 ~j<l(clean){
  total+=clean[j];?j>=width{total-=clean[j-width];}
  out[j]=total/num.min.i(j+1,width);j+=1;
 }f(clean);^out;
}""",
total='@5:total(v:I,cap:i,width:i)i{out:=rolling(v,cap,width);sum:=seq.sum.i(out);f(out);^sum;}',
positive='@3:positive(v:I,cap:i)i{out:=normalize(v,cap);n:=seq.count_above.i(out,0);f(out);^n;}'),
manifest('signal.nproj',{'app':{'id':0,'file':'signal.nr'}}),
)
MATH={'id':3,'file':'math.nr','exports':{'nonnegative':1}}
LEVELS={'id':1,'file':'levels.nr','exports':{'mean':1}}
TRENDS={'id':2,'file':'trends.nr','exports':{'maxRise':1}}
AIR=(
S('math.nr',context=':names\n:use num;',clamp='@1(v:i)i=num.max.i(v,0)'),
S('levels.nr',context=':names\n:use math;',reading='@2:reading(v:i)i=math.nonnegative(v)',
mean='@1(v:I)i{j:=0;sum:=0;~j<l(v){sum+=reading(v[j]);j+=1;}?j==0{^0;}^sum/j;}'),
S('trends.nr',context=':names\n:use math;\n:use num;',rise='@2:rise(a:i,b:i)i=math.nonnegative(a-b)',
largest='@1(v:I)i{j:=1;best:=0;~j<l(v){best=num.max.i(best,rise(v[j],v[j-1]));j+=1;}^best;}'),
S('report.nr',context=':names\n:use levels;\n:use trends;',report_mean='@1(v:I)i=levels.mean(v)',report_rise='@2(v:I)i=trends.maxRise(v)',sample_count='@3(v:I)i=l(v)'),
S('calibrate.nr',context=':names\n:use levels;',calibrate='@1(v:I)i=levels.mean(v)'),
manifest('report.nproj',{'report':{'id':0,'file':'report.nr'},'math':MATH,'levels':LEVELS,'trends':TRENDS}),
manifest('calibrate.nproj',{'calibrate':{'id':0,'file':'calibrate.nr'},'math':MATH,'levels':LEVELS}),
)
REWRITES={'search':SEARCH,'signal':SIGNAL,'air':AIR}
