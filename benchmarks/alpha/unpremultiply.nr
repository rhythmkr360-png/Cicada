# For verification an optional argument writes straight RGBA bytes, otherwise
# report the same sum after processing. Input is valid premultiplied RGBA.
@0()i{
 $0:=x11(1); $1:=x5($0); x4($0);
 $2:=x1($1); ?$2%4!=0{^2;}
 $3:=0; $4:=0;
 ~$3<$2{
  $5:=x2($1,$3+3);
  ?$5!=0{
   $6:=(x2($1,$3)*255+$5/2)/$5;
   $7:=(x2($1,$3+1)*255+$5/2)/$5;
   $8:=(x2($1,$3+2)*255+$5/2)/$5;
   x3($1,$3,$6);x3($1,$3+1,$7);x3($1,$3+2,$8);
   $4=$4+$6+$7+$8;
  }
  $3=$3+4;
 }
 ?x10()==3{$9:=x11(2);x6($9,$1);x4($9);}
 x4($1); !$4; ^0;
}
