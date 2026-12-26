// Deterministic browser surface. Actual Chromium checks live under benchmarks/web-stage.
import {Elem} from './ui_mock.mjs';
export function fixture(){
  const doc=new Elem('document'),win=new Elem('window'),pref=new Elem('media');
  doc.defaultView=win;const pending=new Map(),killed=[];let ticket=0;
  win.requestAnimationFrame=fn=>{pending.set(ticket,fn);return ticket++;};
  win.cancelAnimationFrame=i=>{if(pending.has(i))killed.push(pending.get(i));pending.delete(i);};
  win.matchMedia=()=>pref;win.devicePixelRatio=2;win.ResizeObserver=class {constructor(cb){this.cb=cb;}observe(c){c.observer=this;}disconnect(){this.off=true;}};
  const root=new Elem('main'),canvas=new Elem('canvas'),n=new Elem('input','range','1 number input'),toggle=new Elem('input','checkbox','2 checked change'),
    time=new Elem('output','','3 text'),delta=new Elem('output','','4 text'),counter=new Elem('output','','5 text'),width=new Elem('output','','6 text');
  root.ownerDocument=canvas.ownerDocument=doc;n.value='1';toggle.checked=true;doc.hidden=false;pref.matches=false;
  let rect={left:20,top:10,width:100,height:50};
  const calls=[];const ctx={};for(const m of ['setTransform','clearRect','fillRect','beginPath','arc','fill','stroke','moveTo','lineTo'])ctx[m]=(...v)=>calls.push([m,...v]);
  canvas.getContext=()=>ctx;canvas.getBoundingClientRect=()=>rect;canvas.setPointerCapture=()=>{};canvas.releasePointerCapture=()=>{};
  root.append(canvas,n,toggle,time,delta,counter,width);
  return {doc,win,pref,root,canvas,n,toggle,time,delta,counter,width,pending,killed,ctx,calls,
    resize(w,h){rect={...rect,width:w,height:h};canvas.observer.cb();},
    step(at){const c=[...pending.values()];pending.clear();for(const fn of c)fn(at);return c.length;},
    fire(type,x=0,y=0,id=1){for(const fn of canvas.listeners.get(type)||[])fn({type,clientX:x,clientY:y,pointerId:id});}};
}
