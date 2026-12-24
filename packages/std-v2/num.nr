:names
@<i:1,d:2>:min(left:t,right:t)t{?left<right{^left;}^right;}
@<i:3,d:4>:max(left:t,right:t)t{?left>right{^left;}^right;}
@<i:5,d:6>:clamp(value:t,lo:t,hi:t)t=min.t(max.t(value,min.t(lo,hi)),max.t(lo,hi))
# Owned (ok,value): overflow reports (F,0) instead of computing the sum.
@7:checked_add(left:i,right:i)r(bi){
 ?(right>0&&left>9223372036854775807-right)||(right<0&&left<-9223372036854775808-right){^r(bi)(F,0);}
 ^r(bi)(T,left+right);
}
# Checked sequential sum: report overflow at the first unrepresentable prefix.
@8:checked_sum(values:I)r(bi){
 total:=0;j:=0;
 ~j<l(values){
  v:=values[j];
  ?(v>0&&total>9223372036854775807-v)||(v<0&&total<-9223372036854775808-v){^r(bi)(F,0);}
  total+=v;j+=1;
 }^r(bi)(T,total);
}
&101{r1:=checked_add(9223372036854775807,1);r2:=checked_add(-9223372036854775808,-1);
 ok:=!r1[0]&&r1[1]==0&&!r2[0]&&r2[1]==0;f(r1);f(r2);^ok;}
&102{v:=I(2);v[0]=9223372036854775807;v[1]=-9223372036854775808;
 out:=checked_sum(v);ok:=out[0]&&out[1]==-1;f(out);f(v);^ok;}
