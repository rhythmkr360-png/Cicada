# Survey leg lengths (3,4) and (5,12). C's double hypot(double,double).
@10(dd)d=extern("libm.so.6","hypot")
@1(dd)d=@10($0,$1)
@0()i{!@1(3.0,4.0);!@1(5.0,12.0);!(@1(3.0,4.0)+@1(5.0,12.0));^0;}
&20=@1(3.0,4.0)==5.0
&21=@1(5.0,12.0)==13.0
