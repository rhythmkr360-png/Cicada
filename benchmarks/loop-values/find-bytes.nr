# Mark all starting offsets of an arbitrary nonempty byte sequence, including
# overlapping matches. Arguments: input, pattern, optionally output byte mask.
@0()i{
 $0:=x10();?$0!=3&&$0!=4{^2;}
 $1:=x5(x11(1));$2:=x5(x11(2));$3:=x1($1);$4:=x1($2);
 ?$4==0{^2;}
 $5:=x0($3);$6:=0;$7:=0;$8:=0;
 ~$6<=$3-$4{
   $9:=0;~$9<$4&&x2($1,$6+$9)==x2($2,$9){$9=$9+1;}
   ?$9==$4{x3($5,$6,1);$7=$7+1;$8=$8+$6;}
   $6=$6+1;
 }
 !$7;!$8;?$0==4{x6(x11(3),$5);}x4($1);x4($2);x4($5);^0;
}
