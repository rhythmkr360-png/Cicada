# Largest positive jump between two consecutive readings.
@1(I)i{$1:i=1;$2:i=0;~$1<l($0){$3:i=@2($0[$1],$0[$1-1]);?$3>$2{$2=$3;}$1=$1+1;}^$2;}
@2(ii)i=@10($0-$1)
&3=@2(15,19)==0
