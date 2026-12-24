# Count NUL bytes when inspecting a binary asset; the input is never modified.
@0()i{
 ?x10()!=2{^2;}
 $0:=x5(x11(1));$1:=x1($0);$2:=0;$3:=0;
 ~$2<$1{$3=$3+i(x2($0,$2)==0);$2=$2+1;}
 !$3;x4($0);^0;
}
