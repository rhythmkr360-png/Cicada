# Compact standard-library routines, IDs 1000..1012.
# Integer and floating arrays share checked, eight-byte fields.
# A record is a fixed field-index layout documented by its caller.
@1099(i)i{x15($0);x14(70);^0;}
@1000(i)i{?$0<0||$0>8388608{@1099("array length out of range\n");}^x0($0*8);}
@1001(i)i{$1:=x1($0);?$1%8!=0{@1099("invalid eight-byte field buffer\n");}^$1/8;}
@1002(ii)i{?$1<0||$1>=@1001($0){@1099("array index out of bounds\n");}^x7($0,$1*8);}
@1003(iii)i{?$1<0||$1>=@1001($0){@1099("array index out of bounds\n");}^x8($0,$1*8,$2);}
@1004(ii)i{?$1<0||$1>8388608{@1099("array length out of range\n");}^x13($0,$1*8);}
@1005(ii)b{
 $2:=x1($0);?$2!=x1($1){^F;}$3:=0;
 ~$3<$2{?x2($0,$3)!=x2($1,$3){^F;}$3=$3+1;}
 ^T;
}
@1006(ii)i{
 $2:=x1($0);$3:=x1($1);$4:=x0($2+$3);
 x9($4,0,$0,0,$2);x9($4,$2,$1,0,$3);^$4;
}
@1007(iii)i{$3:=x0($2);x9($3,0,$0,$1,$2);^$3;}
# Record aliases: allocate, read/write integer field, read/write real field.
@1008(i)i=@1000($0)
@1009(ii)i=@1002($0,$1)
@1010(iii)i=@1003($0,$1,$2)
@1011(ii)d{?$1<0||$1>=@1001($0){@1099("array index out of bounds\n");}^x16($0,$1*8);}
@1012(iid)i{?$1<0||$1>=@1001($0){@1099("array index out of bounds\n");}^x17($0,$1*8,$2);}
