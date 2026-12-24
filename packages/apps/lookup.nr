# Sorted inventory, including a repeated item. Ask first index, insertion
# point, number at/above threshold, and the sentinel for a missing item.
@0()i{
 $0:=I(5);$0[0]=-8;$0[1]=10;$0[2]=10;$0[3]=19;$0[4]=42;
 !@10($0,10);!@11($0,11);!@12($0,10);!@10($0,20);f($0);^0;
}
