// Loaded only for the explicit scalar stage ABI. One canvas, one instance,
// one pending frame. The existing browser ABI supplies the drawing primitives.
import {canvasImports} from './cicada-canvas.mjs';

export function openStage(root,canvas,active,fail) {
  const doc=root.ownerDocument,win=doc.defaultView,clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
  const owns=()=>root.isConnected&&root.ownerDocument===doc&&canvas.ownerDocument===doc&&
    root.contains(canvas)&&!canvas.hasAttribute('is')&&!canvas.hasAttribute('data-ci');
  const scope=()=>{if(!owns())throw new Error('Cicada stage canvas is no longer in its mount');};
  scope();
  const ctx=canvas.getContext('2d');
  if(!ctx||typeof win.requestAnimationFrame!=='function')throw new Error('Cicada stage requires Canvas 2D and animation frames');
  let render=null,dead=false,drawing=false,working=false,wants=true,request=null,series=0;
  let last=null,t=0,width=1,height=1,px=0,py=0,touched=false,down=null,dirty=true,lastDpr=null,budget=0;
  const mql=win.matchMedia('(prefers-reduced-motion: reduce)'),listeners=[];
  let observer;
  function listen(el,kind,fn){el.addEventListener(kind,fn);listeners.push([el,kind,fn]);}
  function cancel(){
    series++;last=null;
    if(request!==null){win.cancelAnimationFrame(request);request=null;}
  }
  function resize() {
    const dpr=clamp(Number.isFinite(win.devicePixelRatio)?win.devicePixelRatio:1,1,3);
    if(!dirty&&dpr===lastDpr)return;
    dirty=false;lastDpr=dpr;const box=canvas.getBoundingClientRect();
    if(!Number.isFinite(box.width)||!Number.isFinite(box.height))throw new RangeError('Non-finite stage size');
    width=clamp(box.width,1,32768);height=clamp(box.height,1,32768);
    const scale=Math.min(dpr,4096/width,4096/height,Math.sqrt(4194304/(width*height)));
    const w=Math.max(1,Math.floor(width*scale)),h=Math.max(1,Math.floor(height*scale));
    if(canvas.width!==w)canvas.width=w;
    if(canvas.height!==h)canvas.height=h;
    ctx.setTransform(w/width,0,0,h/height,0,0);
    px=touched?clamp(px,0,width):width/2;py=touched?clamp(py,0,height):height/2;
  }
  const methods=canvasImports(ctx,()=>({width,height}))['cicada.browser'];
  const browser=Object.create(null);
  for(const name of ['clear','circle','line','rect','sin','cos','atan2']){
    const math=['sin','cos','atan2'].includes(name);
    browser[name]=(...args)=>{
      active();if(math)return methods[name](...args);
      if(!drawing)throw new Error('Cicada stage drawing outside frame');
      scope();
      if(--budget<0)throw new RangeError('Cicada draw limit exceeded');
      // Existing primitive validation also checks dimensions, colors and widths.
      if(args.some(v=>!Number.isFinite(v)||Math.abs(v)>1e6))return -1n;
      return methods[name](...args);
    };
  }
  const live=()=>wants&&!mql.matches&&!doc.hidden;
  function paint(at){
    if(dead||!render||doc.hidden)return;
    scope();if(working)throw new Error('Reentrant Cicada frame');
    if(!Number.isFinite(at))throw new RangeError('Non-finite RAF timestamp');
    const moving=live(),dt=moving&&last!==null?clamp((at-last)*0.001,0,0.05):0;
    last=moving?at:null;t+=dt;
    working=true;
    try{
      resize();budget=8192;drawing=true;render(t,dt,width,height,px,py,down===null?0:1);
    }finally{drawing=false;working=false;}
  }
  function invalidate(){
    if(dead||!render||doc.hidden||request!==null)return;
    const ticket=series;request=win.requestAnimationFrame(at=>{
      if(dead||ticket!==series)return;
      request=null;
      try{paint(at);if(live())invalidate();}
      catch(error){fail(error);}
    });
  }
  function policy(){cancel();invalidate();}
  function redraw(){dirty=true;invalidate();}
  function play(value){
    active();
    if(drawing)throw new Error('Cicada frame cannot change its clock');
    if(value!==1&&value!==0)throw new TypeError('Invalid Cicada stage play flag');
    if(wants!==Boolean(value)){wants=Boolean(value);policy();}
    return 0n;
  }
  function pointer(e){
    if(dead||!owns()||down!==null&&e.pointerId!==down)return;
    if(e.type==='pointercancel'||e.type==='lostpointercapture'){
      if(down===e.pointerId){down=null;invalidate();}return;
    }
    if(e.type==='pointerup'&&down!==e.pointerId)return;
    if(!Number.isFinite(e.clientX)||!Number.isFinite(e.clientY))return;
    const box=canvas.getBoundingClientRect();
    px=clamp(e.clientX-box.left,0,width);py=clamp(e.clientY-box.top,0,height);touched=true;
    if(e.type==='pointerdown'){
      down=e.pointerId;try{canvas.setPointerCapture(e.pointerId);}catch{/* synthetic or expired pointer */}
    }else if(e.type==='pointerup')down=null;
    invalidate();
  }
  function start(fn){
    scope();render=fn;
    listen(doc,'visibilitychange',policy);listen(mql,'change',policy);listen(win,'resize',redraw);
    for(const kind of ['pointerdown','pointermove','pointerup','pointercancel','lostpointercapture'])listen(canvas,kind,pointer);
    if(win.ResizeObserver){observer=new win.ResizeObserver(redraw);observer.observe(canvas);}
    // Initial paint is synchronous but does not establish a timestamp anchor.
    if(!doc.hidden){paint(0);last=null;}if(live())invalidate();
  }
  function destroy(){
    if(dead)return;
    dead=true;cancel();observer?.disconnect();
    for(const [el,k,fn] of listeners)el.removeEventListener(k,fn);
    if(down!==null){try{canvas.releasePointerCapture(down);}catch{}}
    down=null;render=null;
  }
  return {imports:{'cicada.browser':browser,'cicada.stage':{play}},start,invalidate,destroy};
}
