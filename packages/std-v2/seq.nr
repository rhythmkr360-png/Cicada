:names
# Ordered numeric arrays; binary64 search assumes non-NaN elements and key.
@<i:1,d:2>:bound(values:a,key:t,upper:b)i{
 lo:=0;hi:=l(values);
 ~lo<hi{mid:=lo+(hi-lo)/2;
  ?values[mid]<key||(upper&&values[mid]==key){lo=mid+1;}:{hi=mid;}
 }^lo;
}
@<i:4,d:5>:first(values:a,key:t)i{
 pos:=bound.t(values,key,F);
 ?pos<l(values)&&values[pos]==key{^pos;}^-1;
}
@<i:7,d:8>:contains(values:a,key:t)b=first.t(values,key)>=0
@<i:10,d:11>:count(values:a,key:t)i=bound.t(values,key,T)-bound.t(values,key,F)
# Fresh owner; source is only borrowed.
@<i:13,d:14,b:15>:copy(values:a)a{
 out:=a(l(values));j:=0;
 ~j<l(values){out[j]=values[j];j+=1;}^out;
}
# Write every cell through a single exclusive borrow.
@<i:16,d:17,b:18>:fill(values:a,value:t)i{
 j:=0;~j<l(values){values[j]=value;j+=1;}^j;
}
# Fresh owner of [start,end), clipped to [0,length]; reversed range empty.
@<i:19,d:20,b:21>:slice(values:a,start:i,end:i)a{
 ?start<0{start=0;}?end>l(values){end=l(values);}
 ?end<=start{^a(0);}
 out:=a(end-start);j:=0;
 ~j<l(out){out[j]=values[start+j];j+=1;}^out;
}
# Native wrapping i64 or ordered binary64 addition. Checked i64 alternative in num.
@<i:22,d:23>:sum(values:a)t{
 total:=t(0);j:=0;~j<l(values){total+=values[j];j+=1;}^total;
}
# Empty returns fallback. Ordered numeric inputs; first occurrence breaks ties.
@<i:25,d:26>:min(values:a,fallback:t)t{
 ?l(values)==0{^fallback;}
 best:=values[0];j:=1;~j<l(values){?values[j]<best{best=values[j];}j+=1;}^best;
}
@<i:28,d:29>:max(values:a,fallback:t)t{
 ?l(values)==0{^fallback;}
 best:=values[0];j:=1;~j<l(values){?values[j]>best{best=values[j];}j+=1;}^best;
}
@<i:31,d:32>:count_above(values:a,key:t)i{
 j:=0;count:=0;~j<l(values){?values[j]>key{count+=1;}j+=1;}^count;
}
# Copy and clamp, order of endpoints immaterial (finite floating endpoints).
@<i:34,d:35>:clamp(values:a,lo:t,hi:t)a{
 ?lo>hi{tmp:=lo;lo=hi;hi=tmp;}
 out:=a(l(values));j:=0;
 ~j<l(values){v:=values[j];?v<lo{v=lo;}?v>hi{v=hi;}out[j]=v;j+=1;}^out;
}
&101{v:=I(0);pos:=bound.i(v,0,T)==0&&first.i(v,0)==-1&&sum.i(v)==0&&min.i(v,-1)==-1;f(v);^pos;}
&102{v:=D(3);v[0]=-2.0;v[1]=1.5;v[2]=1.5;out:=slice.d(v,1,10);
 ok:=count.d(v,1.5)==2&&first.d(v,1.5)==1&&l(out)==2&&sum.d(out)==3.0&&max.d(v,99.0)==1.5;
 f(out);f(v);^ok;}
&103{v:=B(4);fill.b(v,T);out:=copy.b(v);v[0]=F;
 ok:=out[0]&&!v[0]&&out[3];f(out);f(v);^ok;}
&104{v:=I(2);v[0]=-2;v[1]=3;out:=clamp.i(v,2,0);
 ok:=out[0]==0&&out[1]==2&&v[0]==-2&&count_above.i(out,0)==1;f(out);f(v);^ok;}
