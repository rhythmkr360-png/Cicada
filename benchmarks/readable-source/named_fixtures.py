"""Named rewrites of fixed, previously recorded cross-language fixtures."""
from pathlib import Path
import sys

CROSS=Path(__file__).resolve().parents[1]/'cross-language-ai'
sys.path.insert(0,str(CROSS))
from programs import Source,S,CASES
sys.path.remove(str(CROSS))


def named(path,**sections):
    spec=S(path,**sections)
    return Source(path,(('context',':names\n'),)+spec.regions)


SEARCH=(named('search.nr',
bound="""@<i:21,d:22>:bound(values:a,key:t,upper:b)i{
 lo:=0;hi:=l(values);
 ~lo<hi{mid:=lo+(hi-lo)/2;
  ?values[mid]<key||(upper&&values[mid]==key){lo=mid+1;}:{hi=mid;}
 }
 ^lo;
}""",
first="""@<i:31,d:32>:first(values:a,key:t)i{
 pos:=bound.t(values,key,F);
 ?pos<l(values)&&values[pos]==key{^pos;}^-1;
}""",
contains="""@<i:51,d:52>:contains(values:a,key:t)b=first.t(values,key)>=0""",
count="""@<i:41,d:42>:count(values:a,key:t)i=bound.t(values,key,T)-bound.t(values,key,F)"""),)

SIGNAL=(named('signal.nr',
clip='@1:clip(v:i,cap:i)i{?v<0{^0;}?v>cap{^cap;}^v;}',
normalize="""@2:normalize(values:I,cap:i)I{
 out:=I(l(values));idx:=0;
 ~idx<l(values){out[idx]=clip(values[idx],cap);idx+=1;}
 ^out;
}""",
rolling="""@4:rolling(values:I,cap:i,width:i)I{
 cleaned:=normalize(values,cap);out:=I(l(cleaned));idx:=0;sum:=0;
 ~idx<l(cleaned){
  sum+=cleaned[idx];n:=idx+1;
  ?idx>=width{sum-=cleaned[idx-width];n=width;}
  out[idx]=sum/n;idx+=1;
 }
 f(cleaned);^out;
}""",
total="""@5:total(values:I,cap:i,width:i)i{
 out:=rolling(values,cap,width);idx:=0;sum:=0;
 ~idx<l(out){sum+=out[idx];idx+=1;}
 f(out);^sum;
}""",
positive="""@3:positive(values:I,cap:i)i{
 out:=normalize(values,cap);idx:=0;count:=0;
 ~idx<l(out){?out[idx]>0{count+=1;}idx+=1;}
 f(out);^count;
}"""),)

AIR=(
 named('math.nr',clamp='@1(v:i)i{?v<0{^0;}^v;}'),
 named('levels.nr',reading='@2:reading(v:i)i=@10(v)',
       mean='@1(values:I)i{idx:=0;sum:=0;~idx<l(values){sum+=reading(values[idx]);idx+=1;}?idx==0{^0;}^sum/idx;}'),
 named('trends.nr',rise='@2:rise(a:i,b:i)i=@10(a-b)',
       largest='@1(values:I)i{idx:=1;best:=0;~idx<l(values){v:=rise(values[idx],values[idx-1]);?v>best{best=v;}idx+=1;}^best;}'),
 named('report.nr',report_mean='@1(values:I)i=@10(values)',report_rise='@2(values:I)i=@11(values)',sample_count='@3(values:I)i=l(values)'),
 named('calibrate.nr',calibrate='@1(values:I)i=@8(values)'),
 *tuple(f for f in CASES['air']['programs']['Niral'] if f.path.endswith('.nproj')),
)
REWRITES={'search':SEARCH,'signal':SIGNAL,'air':AIR}

DEMO=named('demo.nr',
add='@1:add(a:i,b:i)i=a+b',
triangle='@2:triangle(n:i)i{sum:=0;~n>0{sum+=n;n-=1;}^sum;}',
gcd='@3:gcd(a:i,b:i)i{~b!=0{rem:=a%b;a=b;b=rem;}^a;}',
fib='@4:fib(n:i)i{?n<2{^n;}:{^fib(n-1)+fib(n-2);}}',
multiply='@5:multiply(a:d,b:d)d=a*b',
main='@0()i{!add(20,22);!triangle(100);!gcd(84,30);!fib(12);!multiply(1.5,2.0);^0;}',
tests="""&100=add(3,4)==7
&101=triangle(100)==5050
&102=gcd(84,30)==6
&103=fib(12)==144
&104=multiply(1.5,2.0)==3.0
&105=F&&(1/0==0)||T
&106=9223372036854775807+1==-9223372036854775808""")

NAMED_CARD="Niral :names uses @id:alias(name:type,...)returnType; := declares, += updates, ^ returns, ? branches, ~ loops, l(A) length, f(A) release. i/d/b scalar, I/D/B arrays; @<i:21,d:22>:alias uses a/t array/scalar placeholders. alias.t(...) selects the current template type; alias.i/.d/.b selects concrete variant. @id(...) uses stable numeric IDs, including project imports."
