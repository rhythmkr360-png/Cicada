# Two handwritten concrete versions of the same binary search, without generics.
@21(Ii)i{
 $2:=0;$3:=l($0);
 ~$2<$3{
  $4:=$2+($3-$2)/2;
  ?$0[$4]<$1{$2=$4+1;}:{$3=$4;}
 }
 ^$2;
}
@22(Dd)i{
 $2:=0;$3:=l($0);
 ~$2<$3{
  $4:=$2+($3-$2)/2;
  ?$0[$4]<$1{$2=$4+1;}:{$3=$4;}
 }
 ^$2;
}
