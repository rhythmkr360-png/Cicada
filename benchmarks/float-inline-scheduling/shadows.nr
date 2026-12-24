# Inverse cubic smoothstep: a shadow selection mask for an 8-bit grayscale image.
# Sample each input at its bin center and produce a full 0..255 mask.
@1(d)d=$0*$0*(3.0-2.0*$0)
@2(iii)i{
 $3:=0;
 ~$3<$2{
  $4:=1.0-@1((d(x2($0,$3))+0.5)/256.0);
  x3($1,$3,i(255.0*$4));$3=$3+1;
 }
 ^0;
}
@0()i{
 ?x10()!=3{^2;}
 $0:=x5(x11(1));$1:=x1($0);$2:=x0($1);$3:=x0(0);
 x12($3);@2($0,$2,$1);x12($3);
 x6(x11(2),$2);^0;
}
