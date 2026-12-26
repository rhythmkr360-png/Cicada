import {mountLoom} from "./reference.mjs";
const root=document.querySelector("#loom");
const onError=e=>{const note=root.querySelector("#notice");note.hidden=false;note.textContent="The loom stopped: "+e.message;};
try{mountLoom(root,onError);}catch(e){onError(e);}
