// Independent matched JavaScript controller using an abstract UI adapter.
// Not loaded by the production demo; used only for differential verification.
export function makeReference({num,setNum,flag,setFlag,label,display,hide,invalid,memory,remember}) {
  function money(id,paise){display(id,paise/100,2);}
  function clearOutputs(){for(let id=10;id<15;id++)label(id,4);hide(20,true);}
  function refresh(){
    const bill=num(1),people=num(2),tip=num(3);
    let badBill=!(bill>=0&&bill<=1000000),base=0;
    if(!badBill){const scaled=bill*100;base=Math.trunc(scaled+.5);badBill=Math.abs(scaled-base)>0.000001;}
    const badPeople=!(people>=1&&people<=100&&Number.isInteger(people));
    const badTip=!(tip>=0&&tip<=30&&Number.isInteger(tip));
    invalid(1,badBill);invalid(2,badPeople);invalid(3,badTip);
    if(badTip){label(16,4);label(17,6);}
    else{display(16,tip,0);label(17,tip>0?5:6);}
    if(badBill||badPeople||badTip){
      clearOutputs();label(15,badBill?1:badPeople?2:3);return 0;
    }
    const gratuity=Math.trunc((base*tip+50)/100),
      service=flag(4)?Math.trunc((base*5+50)/100):0,total=base+gratuity+service,
      each=Math.trunc(total/people),extra=total%people;
    money(10,base);money(11,gratuity);money(12,service);money(13,total);money(14,each);
    label(15,0);hide(20,extra===0);
    if(extra>0){display(21,extra,0);money(22,each+1);}
    return 0;
  }
  function reset(){setNum(1,1200);setNum(2,3);setNum(3,10);setFlag(4,false);remember(0,10);return refresh();}
  function event(id,kind){
    if(kind===3&&id===5){
      const prev=num(3);
      if(prev>0&&prev<=30&&Number.isInteger(prev)){remember(0,Math.trunc(prev));setNum(3,0);}
      else setNum(3,memory(0));
    }else if(kind===3&&id===6)return reset();
    if(id===3&&(kind===1||kind===2)){
      const t=num(3);if(t>=1&&t<=30&&Number.isInteger(t))remember(0,Math.trunc(t));
    }
    return refresh();
  }
  return {init:reset,event};
}
