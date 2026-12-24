# Integer average of the cleaned readings; an empty recording returns zero.
@1(I)i{$1:i=0;$2:i=0;~$1<l($0){$2=$2+@2($0[$1]);$1=$1+1;}?$1==0{^0;}^$2/$1;}
@2(i)i=@10($0)
&3=@2(-4)==0
