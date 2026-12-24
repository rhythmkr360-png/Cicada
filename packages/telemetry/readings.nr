# For sorted samples only; empty input yields zero.
@1(Ii)i=l($0)-@10($0,$1)
# Mutates the caller's borrowed array; returns number of changed readings.
@2(Iii)i{
 $3:=0;$4:=0;~$3<l($0){
  $5:=$0[$3];$6:=@11($5,$1,$2);?$5!=$6{$0[$3]=$6;$4=$4+1;}$3=$3+1;
 }^$4;
}
&3{$0:=I(3);$0[0]=-5;$0[1]=3;$0[2]=20;
 $1:=@2($0,0,10)==2&&$0[0]==0&&$0[2]==10&&@1($0,3)==2;f($0);^$1;}
