// Independent equivalent controller for typed-array input (verification only).
export function reference({num,setNum,flag,setFlag,label,display,invalid,memory,remember}){
  function parse(raw,us){
    let count=0;
    for(const line of new TextDecoder().decode(raw).split(/[\r\n]/)){
      const value=line.replace(/^[ \t]+|[ \t]+$/g,'');
      if(!value)continue;
      const m=/^([0-9]+)(?:\.([0-9]{1,3}))?$/.exec(value);
      if(!m||m[0]!==value)return -1;
      const micros=Number(m[1])*1000+Number((m[2]||'').padEnd(3,'0'));
      if(micros<1||micros>1e6)return -1;
      if(count>=us.length||count>=32768)return -2;
      us[count++]=micros;
    }
    return count;
  }
  function clear(reason){
    for(let id=10;id<=19;id++)label(id,0);
    label(21,0);return label(20,reason);
  }
  function refresh(us,bins){
    bins.fill(0);
    const fps=num(1),bad=!Number.isInteger(fps)||fps<1||fps>240,n=memory(0);
    invalid(1,bad);
    if(n<0)return clear(n===-2?3:2);
    if(bad)return clear(4);
    const skip=flag(2)?10:0,count=n-skip;
    if(count<=0)return clear(5);
    let sum=0,peak=0,near=0,late=0;
    for(let i=skip;i<n;i++){
      const v=us[i],load=v*fps;
      sum+=v;if(v>peak)peak=v;
      if(load>1e6+fps)late++;else if(load>=1e6-fps)near++;
      bins[load>3000000?3:load>2000000?2:load>1000000?1:0]++;
    }
    display(10,1e6*count/sum,1);display(11,sum/count/1000,2);
    display(12,peak/1000,2);display(13,count-bins[0],0);display(14,count,0);
    for(let i=0;i<4;i++)display(15+i,bins[i],0);
    display(19,near,0);display(21,late,0);return label(20,1);
  }
  return {
    init(raw,us,bins){
      if(bins.length!==4)return 1;
      remember(0,parse(raw,us));return refresh(us,bins);
    },
    event(id,kind,raw,us,bins){
      if(kind===3&&id===3){setNum(1,60);setFlag(2,false);}
      return refresh(us,bins);
    }
  };
}
