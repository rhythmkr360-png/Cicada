// Independent application in JavaScript; uses the very same checked Canvas
// surface, scope, RAF and accessibility policy. No Wasm or Cicada controller.
import {openStage} from '../../web/cicada-stage.mjs';
export function mountLoom(root,onError) {
  const [threads,speed,animate]=root.querySelectorAll('input'),[nt,st]=root.querySelectorAll('output');
  let n=0,s=0,phase=0,stage;
  function stop(){for(const [el,k] of [[threads,'input'],[speed,'input'],[animate,'change']])el.removeEventListener(k,change);stage.destroy();}
  stage=openStage(root,root.querySelector('canvas'),()=>{},e=>{stop();onError(e);});
  const ink=stage.imports['cicada.browser'];
  function change(){
    n=threads.valueAsNumber;s=speed.valueAsNumber;
    if(!(n>=3&&n<=22&&s>=0&&s<=3))throw Error('Invalid loom input');
    n=Math.trunc(n);nt.textContent=n.toFixed(0);st.textContent=s.toFixed(1);
    stage.imports['cicada.stage'].play(+(animate.checked&&s>0));stage.invalidate();
  }
  function frame(t,dt,w,h,px,py,down){
    phase+=dt*s;ink.clear(16,25,36,1);
    const lift=down?(py/h-.5)*h*.5:0;
    for(let j=0;j<n;j++){
      const v=j/(n-1),base=.22+.55*v,r=247-139*v,g=158+72*v,b=88+152*v;
      let ox=0,oy=0;
      for(let k=0;k<49;k++){
        const u=k/48,x=w*(.045+.91*u);
        const a=Math.sin(2*Math.PI*u-5.2*v+phase)*.13+Math.cos(11*u+3.5*v-phase*.7)*.055;
        const y=h*(base+a)+lift*Math.sin(Math.PI*u);
        if(k)ink.line(ox,oy,x,y,1.35,r,g,b,.86);
        if(k===(j*7+11)%49)ink.circle(x,y,2.65,r,g,b,1);
        ox=x;oy=y;
      }
    }
  }
  change();stage.start(frame);
  for(const [el,k] of [[threads,'input'],[speed,'input'],[animate,'change']])el.addEventListener(k,change);
  return {destroy:stop};
}
