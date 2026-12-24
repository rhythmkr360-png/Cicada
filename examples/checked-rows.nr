# Demonstrate row-oriented buffers using existing checked operations.
# @1(handle, starting byte offset, end byte offset): ordered fold of i64s.
@1(iii)i{
 $3:=0;
 ~$1<$2{
  $3=$3*31+x7($0,$1);
  $1=$1+8;
 }
 ^$3;
}
# @2(handle, starting byte offset, end byte offset): read + update a row.
@2(iii)i{
 ~$1<$2{
  x8($0,$1,x7($0,$1)+1);
  $1=$1+8;
 }
 ^0;
}
@0()i{
 $0:=x0(32);
 x8($0,0,2);x8($0,8,3);x8($0,16,5);x8($0,24,7);
 @2($0,8,24);
 !@1($0,0,32);  # 2, 4, 6, 7 -> 63619
 x4($0);^0;
}
