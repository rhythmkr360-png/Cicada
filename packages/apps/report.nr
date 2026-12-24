# Sensor QA. Preserve the original readings and clip an independent copy.
@0()i{
 $0:=I(6);$0[0]=-3;$0[1]=0;$0[2]=17;$0[3]=25;$0[4]=25;$0[5]=91;
 $1:=@12($0);!@11($1,0,80);!@10($1,25);!$1[5];!$0[5];f($1);f($0);^0;
}
