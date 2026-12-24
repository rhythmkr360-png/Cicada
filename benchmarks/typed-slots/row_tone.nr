# Row-adaptive grayscale exposure: measure normalized root-mean-square
# intensity, then adjust each byte. Two independent loops reuse local IDs.
# Same 16-byte little-endian width/height header as bound-inlining/gradient.nr.
@0()i{
 $0:=x10();?$0!=2&&$0!=3{^2;}
 $1:=x5(x11(1));?x1($1)<16{^2;}
 $2:=x7($1,0);$3:=x7($1,8);
 ?$2<1||$2>4096||$3<1||$3>4096||x1($1)!=16+$2*$3{^2;}
 $4:=x0($2*$3);$5:=0;$6:=0;
 ~$6<$3{
  $7:=$6*$2;$8:=0.0;$9:=0;
  ~$9<$2{
   $10:=d(x2($1,16+$7+$9));$11:=$10/256.0;
   $8=$8+$11*$11;$9=$9+1;
  }
  $12:=1.0/(0.0625+s($8/d($2)));$9=0;
  ~$9<$2{
   $10:=$7+$9;$11:=x2($1,16+$10);
   $14:=i(d($11)*$12);?$14>255{$14=255;}
   x3($4,$10,$14);$5=$5+$14;$9=$9+1;
  }
  $6=$6+1;
 }
 !$5;?$0==3{x6(x11(2),$4);}x4($1);x4($4);^0;
}
