:names
:use seq;
:use num;
# A stock count of selected SKUs; the selected slice is its own allocation.
@0()i{
 values:=I(5);values[0]=1;values[1]=3;values[2]=3;values[3]=4;values[4]=6;
 selected:=seq.slice.i(values,1,4);!seq.count.i(selected,3);
 total:=num.checked_sum(selected);!i(total[0]);!total[1];
 seq.fill.i(selected,2);!seq.sum.i(selected);!seq.sum.i(values);
 f(total);f(selected);f(values);^0;
}
