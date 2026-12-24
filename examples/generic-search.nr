# Lower bound: first index whose value is not less than the key, or array length.
# Feed sorted integer or finite-double data. Equal entries return the first index.
@<i:21,d:22>(at)i{
 $2:=0;$3:=l($0);
 ~$2<$3{
  $4:=$2+($3-$2)/2;
  ?$0[$4]<$1{$2=$4+1;}:{$3=$4;}
 }
 ^$2;
}
@0()i{
 $0:=I(5);$0[0]=-4;$0[1]=1;$0[2]=1;$0[3]=5;$0[4]=11;
 $1:=D(4);$1[0]=-2.5;$1[1]=0.5;$1[2]=0.5;$1[3]=3.75;
 !@21($0,1);!@21($0,4);!@21($0,12);
 !@22($1,-8.0);!@22($1,0.5);!@22($1,4.0);
 f($0);f($1);^0;
}
