# Convert cumulative meter readings to per-interval usage in place.
# First interval is zero: there is no earlier reading in this batch.
@1(I)i{
 $1:=l($0)-1;
 ~$1>0{$0[$1]=$0[$1]-$0[$1-1];$1=$1-1;}
 ?l($0)>0{$0[0]=0;}
 ^0;
}
# Shared loans may refer to the same array (the sum of squares when equal).
@2(II)i{
 $2:=0;$3:=0;
 ~$2<l($0){$3=$3+$0[$2]*$1[$2];$2=$2+1;}
 ^$3;
}
@3()I{
 $0:=I(4);$0[0]=100;$0[1]=107;$0[2]=117;$0[3]=130;
 ^$0;
}
@0()i{
 $0:=@3();$1:=$0; # Move: $0 is no longer usable.
 @1($1);
 $2:=0;~$2<l($1){!$1[$2];$2=$2+1;}
 !@2($1,$1);
 f($1);^0;
}
