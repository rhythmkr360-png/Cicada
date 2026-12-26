import {mountQueue} from './reference.mjs';
const titles="A Field Guide to Light\nThe Stone Orchard\nLetters from 京都\nBuilding a Small Telescope\nCafé at Midnight\nLight on the Lake\nNotes on <time> & tide\nA Pocket Atlas";
const root=document.getElementById('app'),q=document.getElementById('query'),r=document.getElementById('restore');
const app=mountQueue(root,titles);q.disabled=r.disabled=false;
window.addEventListener('pagehide',e=>{if(!e.persisted)app.destroy();});
