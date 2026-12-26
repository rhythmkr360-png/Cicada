import {mountReference} from './reference.mjs';
const root=document.getElementById('app'),source=document.getElementById('document'),status=document.getElementById('status');
source.value='\uFEFF# Title\n\n> 字 — ₹50 🐍 e\u0301\nRoom #7, 2 * 3.\nLast line';
let app;
try{
 app=mountReference(root,{onError(){source.disabled=true;status.textContent='Analysis stopped. Reload to start again.';}});
 source.disabled=false;
}catch(error){status.textContent='The editor could not start.';console.error(error);}
window.addEventListener('pagehide',e=>{if(!e.persisted&&app)app.destroy();});
