:names
@1:sample(meter:i,slot:i)i{
 day:=slot/96;quarter:=slot%96;
 ?(slot*17+meter*23)%139<3{^-1;}
 value:=180+(meter*29)%210+(slot*slot+meter*slot+day*11)%137;
 ?quarter>=25&&quarter<38{value+=180;}
 ?quarter>=66&&quarter<87{value+=310;}
 ?day%7<5&&quarter>=34&&quarter<68{value+=150;}
 ?(day+meter)%9==0&&quarter>=70&&quarter<76{value+=290;}
 ^value;
}
@2:tariff(slot:i)i{
 quarter:=slot%96;day:=slot/96;
 ?day%7>=5{^12;}
 ?quarter>=64&&quarter<84{^31;}
 ?quarter<24||quarter>=88{^9;}
 ^17;
}
@7:demand(readings:I,limit:i)i{
 best,start,events,longest,excess,rolling,streak:=0;
 for j in l(readings){
  rolling+=readings[j];
  ?j>=4{rolling-=readings[j-4];}
  ?j>=3{
   ?rolling>best{best=rolling;start=j-3;}
   ?rolling>=4*limit{
    events+=i(streak==0);
    streak+=1;
    ?streak>longest{longest=streak;}
    excess+=rolling-4*limit;
   }:{streak=0;}
  }
 }
 !best,start,events,longest,excess;^0;
}
@8:trends(totals:I)i{
 peak,rise,day,weekend:=0;
 for j in l(totals){
  ?totals[j]>totals[peak]{peak=j;}
  ?j>0{
   change:=totals[j]-totals[j-1];
   ?change>rise{rise=change;day=j;}
  }
  weekend+=i(j%7>=5)*totals[j];
 }
 !peak,rise,day,weekend,totals[peak];^0;
}
@10:shift(readings:I,ceiling:i)i{
 days,volume,savings:=0;
 for day in l(readings)/96{
  ?day%7<5{
   base:=day*96;
   cheap:=argmin j in base,base+24:readings[j];
   peak:=argmax j in base+64,base+84:readings[j];
   amount:=readings[peak]/4;room:=ceiling-readings[cheap];
   ?room<amount{amount=room;}
   ?amount>0{
    days+=1;volume+=amount;
    savings+=amount*(tariff(peak)-tariff(cheap));
   }
  }
 }
 !days,volume,savings;^0;
}
limit:=750;
for meter in 128{
 using data:=I(1344);last,missing:=0;
 for j in l(data){
  reading:=sample(meter,j);
  ?reading>=0{last=reading;}:{missing+=1;}
  data[j]=last;
 }
 using totals:I=map day in l(data)/96:sum j in day*96,day*96+96:data[j];
 energy:i=sum j in l(totals):totals[j];
 cost:i=sum j in l(data):data[j]*tariff(j);
 !meter,missing,energy,cost;
 demand(data,limit);trends(totals);shift(data,500);
}
