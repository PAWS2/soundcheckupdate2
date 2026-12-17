window.SC_DEMO=true;
(function(){
const RATE=48000, log2=Math.log2, XS=Array.from({length:400},(_,i)=>20*Math.pow(1000,i/399));
const IDS=[];for(let i=1;i<=16;i++)IDS.push('ch'+String(i).padStart(2,'0'));for(let i=1;i<=6;i++)IDS.push('bus'+i);IDS.push('lr');for(let i=1;i<=4;i++)IDS.push('fx'+i);
const NAMES=['Lead Vox','Kick','Snare','Bass','Guitar','Keys','Backing','Overhead'];
const TYPE_NAMES=['Low cut','Low shelf','Peak','VEQ','High shelf','High cut'];
const flat=()=>({t:2,f:632,g:0,q:2});
let strips={};
IDS.forEach((id,i)=>{const n=id.startsWith('bus')||id=='lr'?6:4;strips[id]={name:i<8?NAMES[i]:'',bands:Array.from({length:n},flat)}});
strips.ch01.bands[0]={t:0,f:100,g:0,q:.7};strips.ch01.bands[1]={t:2,f:250,g:-4,q:2};
let ringing=true,ringStart=Date.now(),ringlog=null,avg=null,prev=null,history=[],ringOn=false,gainNow=20;
let room={state:'idle',left:0,result:null,error:null,cancel:false},roomT0=0;
const ROOM_SECS=10;
const TARGETS={vocal:[[100,-8],[250,0],[1000,0],[3500,1],[8000,-4],[12000,-9]],speech:[[100,-12],[250,-1],[1000,0],[3000,1],[8000,-7],[12000,-12]],full:[[60,6],[200,2],[1000,0],[4000,-3],[12000,-8]],
backing:[[100,-12],[300,-3],[1000,0],[3000,-1],[10000,-9]],snare:[[100,-3],[200,4],[600,-4],[5000,1],[10000,-8]],toms:[[100,6],[500,-5],[4000,-2],[10000,-14]],overheads:[[100,-18],[500,-6],[2000,-1],[10000,0]],
keys:[[100,-1],[500,0],[2000,0],[10000,-8]],acoustic:[[100,-8],[250,-2],[1000,0],[5000,0],[10000,-7]],fx:[[100,-12],[400,-2],[1000,0],[4000,-3],[10000,-14]],kick:[[100,8],[400,-6],[1000,-4],[3500,0],[10000,-12]],
bass:[[100,8],[400,0],[1000,-4],[3000,-8],[10000,-20]],guitar:[[100,-8],[250,0],[1000,0],[3000,1],[10000,-10]],hihat:[[100,-24],[500,-12],[3000,-2],[8000,2],[12000,0]],
percussion:[[100,-8],[400,0],[1000,0],[4000,0],[10000,-8]],strings:[[100,-6],[300,0],[1000,0],[3000,0],[8000,-6],[12000,-12]],brass:[[100,-8],[300,0],[1000,1],[3000,0],[8000,-8],[12000,-14]],piano:[[100,0],[300,0],[1000,-1],[4000,-2],[10000,-9]],organ:[[100,0],[300,1],[1000,0],[3000,-2],[8000,-10]],synth:[[100,0],[500,0],[2000,0],[6000,-3],[12000,-10]],sax:[[100,-10],[300,1],[1000,1],[3000,-1],[8000,-9],[12000,-15]],woodwind:[[100,-14],[400,0],[1500,1],[4000,-1],[8000,-9],[12000,-16]],trumpet:[[100,-12],[400,0],[1500,1],[4000,0],[8000,-8],[12000,-15]],violin:[[100,-14],[400,0],[1500,1],[4000,0],[8000,-7],[12000,-14]],cello:[[100,-2],[300,1],[1000,0],[3000,-3],[8000,-12]],accordion:[[100,-6],[400,1],[1500,0],[4000,-2],[10000,-10]],harmonica:[[100,-14],[500,0],[2000,2],[5000,-1],[10000,-10]],banjo:[[100,-12],[300,0],[1500,1],[4000,1],[10000,-8]],choir:[[100,-12],[300,-2],[1000,0],[3000,-1],[10000,-10]],room:[[100,-6],[400,-2],[1500,0],[5000,-2],[12000,-10]],track:[[100,2],[500,0],[2000,0],[6000,-2],[12000,-8]]};
const HPF={vocal:100,backing:120,speech:100,snare:80,toms:60,overheads:200,hihat:300,percussion:100,strings:80,brass:80,keys:50,acoustic:80,guitar:80,fx:150,piano:40,synth:40,sax:100,woodwind:150,trumpet:120,violin:150,cello:50,accordion:80,harmonica:150,banjo:100,choir:120,room:80,organ:40};
const TOO_MUCH=[[60,'sub-bass rumble'],[120,'boom'],[250,'boominess'],[500,'mud'],[1000,'boxiness'],[2000,'a nasal honk'],[4000,'harshness'],[8000,'edge and sibilance'],[1e9,'fizz']];
const TOO_LITTLE=[[120,'thin, without weight'],[250,'cold, without warmth'],[500,'lacking body'],[1000,'hollow'],[2000,'unclear'],[4000,'lacking presence'],[8000,'dull, without air'],[1e9,'dull']];
const zone=(t,f)=>t.find(x=>f<x[0])[1];
const r1=a=>a.map(x=>Math.round(x*10)/10);
const median=a=>{const s=[...a].sort((x,y)=>x-y);return s[Math.floor(s.length/2)]};
const interp=(x,xs,ys)=>{if(x<=xs[0])return ys[0];for(let i=1;i<xs.length;i++)if(x<=xs[i]){const t=(x-xs[i-1])/(xs[i]-xs[i-1]);return ys[i-1]+t*(ys[i]-ys[i-1])}return ys[ys.length-1]};
const bump=(f,c,w,h)=>{const d=log2(f/c)/w;return h*Math.exp(-d*d)};
function shape(f){let lv=-52-3*log2(Math.max(f,300)/300);if(f<150)lv-=7*log2(150/f);if(f>4000)lv-=4*log2(f/4000);
 return lv+bump(f,250,.45,9)+bump(f,3200,.35,7)+bump(f,55,.5,16)}
function ringIdx(){return XS.reduce((b,f,i)=>Math.abs(f-2480)<Math.abs(XS[b]-2480)?i:b,0)}
function synth(){const out=XS.map((f,i)=>shape(f)+(Math.random()-.5)*5);
 if(ringing&&Date.now()-ringStart>1500){const i=ringIdx();out[i]+=50;out[i-1]+=14;out[i+1]+=14}
 prev=prev?out.map((v,i)=>.6*prev[i]+.4*v):out;return prev}
function bq(kind,f,g,q,w){const fs=RATE,A=Math.pow(10,g/40),w0=2*Math.PI*Math.min(f,fs*.45)/fs,cw=Math.cos(w0),sw=Math.sin(w0);let alpha=sw/(2*Math.max(q,.1)),b,a;
 if(kind==2||kind==3){b=[1+alpha*A,-2*cw,1-alpha*A];a=[1+alpha/A,-2*cw,1-alpha/A]}
 else{alpha=sw/(2*.707);b=kind==0?[(1+cw)/2,-(1+cw),(1+cw)/2]:[(1-cw)/2,1-cw,(1-cw)/2];a=[1+alpha,-2*cw,1-alpha]}
 return w.map(x=>{const th=-2*Math.PI*x/fs,c1=Math.cos(th),s1=Math.sin(th),c2=Math.cos(2*th),s2=Math.sin(2*th);
  const nr=b[0]+b[1]*c1+b[2]*c2,ni=b[1]*s1+b[2]*s2,dr=a[0]+a[1]*c1+a[2]*c2,di=a[1]*s1+a[2]*s2;
  return 20*Math.log10(Math.hypot(nr,ni)/Math.hypot(dr,di)+1e-9)})}
function eqCurve(bands){const tot=XS.map(()=>0);for(const b of bands){let c=null;
 if(b.t==0){if(b.f>25)c=bq(0,b.f,0,.707,XS)}else if(b.t==5){if(b.f<18000)c=bq(5,b.f,0,.707,XS)}else if(Math.abs(b.g)>=.1)c=bq(b.t,b.f,b.g,b.q,XS);
 if(c)c.forEach((v,i)=>tot[i]+=v)}return tot}
function bars(a){const out=[];for(let k=-14;k<=12;k++){const c=1000*Math.pow(2,k/3);let s=0,n=0;XS.forEach((f,i)=>{if(f>=c/Math.pow(2,1/6)&&f<c*Math.pow(2,1/6)){s+=Math.pow(10,a[i]/10);n++}});
 if(!n){const i=XS.reduce((b,f,j)=>Math.abs(f-c)<Math.abs(XS[b]-c)?j:b,0);s=Math.pow(10,a[i]/10);n=1}out.push({f:Math.round(c),db:Math.round(10*Math.log10(s/n)*10)/10})}return out}
function targetCurve(name,a){const pts=TARGETS[name]||TARGETS.vocal,fx=pts.map(p=>Math.log(p[0])),fy=pts.map(p=>p[1]);
 const sh=XS.map(f=>interp(Math.log(f),fx,fy)-3*log2(f/1000)),idx=XS.map((f,i)=>i).filter(i=>XS[i]>=100&&XS[i]<=10000);
 const off=median(idx.map(i=>a[i]-sh[i]));return sh.map(v=>v+off)}
function advise(name){const a=avg||synth(),pts=TARGETS[name]||TARGETS.vocal,fx=pts.map(p=>Math.log(p[0])),fy=pts.map(p=>p[1]);
 const cs=Array.from({length:41},(_,i)=>100*Math.pow(2,i/6));
 const lv=cs.map(c=>{let s=0,n=0;XS.forEach((f,i)=>{if(f>=c/1.12&&f<c*1.12){s+=Math.pow(10,a[i]/10);n++}});if(!n)return -120;return 10*Math.log10(s/n)});
 let ex=cs.map((c,i)=>lv[i]+3*log2(c/1000)-interp(Math.log(c),fx,fy));const md=median(ex);ex=ex.map(v=>v-md);
 const out=[],e1=[...ex];
 for(let k=0;k<3;k++){let i=e1.indexOf(Math.max(...e1));if(e1[i]<3)break;const f=Math.round(cs[i]),g=-Math.round(Math.min(6,e1[i]*.6)*10)/10;
  out.push({f,g,q:2,kind:'cut',why:'About '+Math.round(e1[i])+' dB more energy than expected around '+f+' Hz. That usually sounds like '+zone(TOO_MUCH,f)+'.'});
  for(let j=Math.max(0,i-5);j<=Math.min(40,i+5);j++)e1[j]=0}
 const lack=ex.map((v,i)=>(cs[i]<120||cs[i]>8000)?0:-v);
 for(let k=0;k<2;k++){let i=lack.indexOf(Math.max(...lack));if(lack[i]<4)break;const f=Math.round(cs[i]),g=Math.round(Math.min(4,lack[i]*.4)*10)/10;
  out.push({f,g,q:1.5,kind:'boost',why:'About '+Math.round(lack[i])+' dB less energy than expected around '+f+' Hz. The sound may feel '+zone(TOO_LITTLE,f)+'.'});
  for(let j=Math.max(0,i-5);j<=Math.min(40,i+5);j++)lack[j]=0}
 const hp=HPF[name];if(hp){const pw=(lo,hi)=>{let s=0,n=0;XS.forEach((f,i)=>{if(f>=lo&&f<hi){s+=Math.pow(10,a[i]/10);n++}});return n?s/n:1e-12};
  const ratio=10*Math.log10(pw(25,hp*.7)/pw(250,1000));
  if(ratio>-25)out.push({f:hp,g:0,q:.7,kind:'hpf',why:'There is a lot of energy below '+hp+' Hz ('+Math.round(ratio)+' dB compared with the mids). That is usually rumble or handling noise.'})}
 return out}
function describe(snap,id){const s=snap[id],out=[];if(!s)return out;
 s.bands.forEach((b,i)=>{if(b.t==0||b.t==5){if((b.t==0&&b.f>25)||(b.t==5&&b.f<18000))out.push('EQ'+(i+1)+': '+TYPE_NAMES[b.t]+' '+Math.round(b.f)+' Hz')}
  else if(Math.abs(b.g)>=.5)out.push('EQ'+(i+1)+': '+TYPE_NAMES[b.t]+' '+Math.round(b.f)+' Hz, '+(b.g>0?'+':'')+b.g.toFixed(1)+' dB, Q '+b.q.toFixed(1))});
 if(id=='ch01'){out.push('Compressor -18 dB, 3:1');out.push('Gate -65 dB, range 45 dB')}return out}
const snapshot=()=>JSON.parse(JSON.stringify(strips));
let mem={};const store={get:()=>{try{return JSON.parse(localStorage.getItem('soundcheck_demo')||'{}')}catch(e){return mem}},set:o=>{mem=o;try{localStorage.setItem('soundcheck_demo',JSON.stringify(o))}catch(e){}}};
const need=d=>{if(!d.allow)throw new Error('Tick Allow changes first. Until then this app only reads from the mixer.')};
function logRing(){if(!ringing||Date.now()-ringStart<1500)return;if(!ringlog)ringlog={t:(Date.now()-ringStart)/1000,n:0,db:-13};ringlog.n++}
function meters(){const t=Date.now()/1000;return Array.from({length:16},(_,i)=>i==2?Math.round(Math.min(0,-3+4*Math.sin(t*1.3))*10)/10:i<8?Math.round((-28+10*Math.sin(t*(1+i*.3)+i))*10)/10:-90)}
function roomResult(){const cs=Array.from({length:27},(_,i)=>1000*Math.pow(2,(i-14)/3)),dev=cs.map(()=>(Math.random()-.5)*1.2);
 dev[2]+=9;dev[8]+=7;dev[5]-=10;const rows=[];
 cs.forEach((c,i)=>{const nb=[dev[i-2],dev[i-1],dev[i+1],dev[i+2]].filter(v=>v!=null),mean=nb.reduce((x,y)=>x+y,0)/nb.length,dv=dev[i],sharp=dv-mean;
  if(dv>=6&&sharp>=4)rows.push({f:Math.round(c),dev:Math.round(dv*10)/10,kind:'peak',text:Math.round(c)+' Hz is '+Math.round(dv)+' dB above the average.'+(c<300?' This low down it is probably a room mode. Cut it on the main left and right EQ, not on the channels.':' Try a gentle cut on the main EQ.')});
  else if(dv<=-8&&sharp<=-4)rows.push({f:Math.round(c),dev:Math.round(dv*10)/10,kind:'dip',text:Math.round(c)+' Hz is '+Math.round(-dv)+' dB below the average. Do not boost it. A dip like this is usually a cancellation, and moving the speaker or microphone helps more.'})});
 rows.sort((a,b)=>Math.abs(b.dev)-Math.abs(a.dev));return{rows:rows.slice(0,6),bands:cs.map((c,i)=>({f:Math.round(c),dev:Math.round(dev[i]*10)/10}))}}
function roomTick(){if(room.state=='running'){const e=(Date.now()-roomT0)/1000;room.left=Math.max(0,Math.round(ROOM_SECS-e));
 if(room.cancel){room.state='idle';room.left=0}else if(e>=ROOM_SECS){room.state='done';room.left=0;room.result=roomResult()}}}
const ROUTES={
 devices:()=>({devices:[[0,'Demo audio interface']]}),outdevs:()=>({devices:[[0,'Demo PA output']]}),
 select:()=>({}),listen:()=>({}),pcm:()=>({}),micstop:()=>({}),micmac:()=>({}),reset:()=>{avg=null;return{}},roomstop:()=>{room.cancel=true;return{}},
 state:()=>{const sp=synth();logRing();
  return{strips:IDS.map(id=>({id,name:strips[id].name,fader:.75,on:1,eq:strips[id].bands.map(b=>[Math.round(b.f),Math.round(b.g*10)/10])})),
   ring:ringing&&Date.now()-ringStart>1500?[{f:2480,db:-13,g:-6,q:8}]:[],spectrum:r1(sp)}},
 live:d=>{roomTick();const sp=prev||synth();avg=avg?avg.map((v,i)=>.9*v+.1*sp[i]):sp.slice();
  const id=strips[d.strip]?d.strip:'ch01';
  return{ok:true,room:{...room},meters:meters(),ringlog:ringlog?[{f:2479,db:ringlog.db,secs:Math.round(ringlog.n*.25*10)/10,t:Math.round(ringlog.t*10)/10}]:[],
   eq:r1(eqCurve(strips[id].bands)),eqon:true,bands:strips[id].bands.map((b,i)=>({n:i+1,t:b.t,f:Math.round(b.f),g:Math.round(b.g*10)/10,q:Math.round(b.q*10)/10})),avg:r1(avg),target:r1(targetCurve(d.target,avg)),bars:bars(avg)}},
 suggest:d=>({cuts:advise(d.target)}),
 preview:d=>{const t=XS.map(()=>0);for(const c of(d.cuts||[]).slice(0,8)){const w=c.kind=='hpf'?bq(0,+c.f,0,.707,XS):bq(2,+c.f,+c.g,+c.q,XS);w.forEach((v,i)=>t[i]+=v)}return{curve:r1(t)}},
 ringmode:d=>{ringOn=!!d.on;return{}},
 gain:()=>({peak:-24,now:gainNow,new:26}),gainset:d=>{need(d);gainNow=Math.min(+d.gain,gainNow+6);return{gain:gainNow}},
 inspect:d=>({lines:d.strip!='ch01'?[{level:'info',text:'In this demo only Lead Vox (ch01) has a compressor and gate set. Pick it to see the checks.'}]:
  [{level:'warn',text:'Low cut is off.'+(HPF[d.target]?' Try about '+HPF[d.target]+' Hz for this source.':'')},{level:'ok',text:'Compressor on: threshold -18 dB, ratio 3:1.'},
   {level:'warn',text:'Gate on: threshold -65 dB, range 45 dB. A deep range can sound chopped. 10 to 20 dB is gentler.'}]}),
 noise:()=>({lines:[{level:'ok',text:'With nothing playing, this input sits at -78 dBFS (peaks -71). That is very quiet.'},{level:'warn',text:'Hum at 50 Hz, 100 Hz. Check for a ground loop, an unbalanced cable or a dimmer on the same power.'}]}),
 roomstart:()=>{if(room.state=='running')throw new Error('The room check is already running.');room={state:'running',left:ROOM_SECS,result:null,error:null,cancel:false};roomT0=Date.now();return{}},
 applycuts:d=>{need(d);const cuts=(d.cuts||[]).filter(c=>(c.kind||'cut')=='cut');if(!cuts.length)throw new Error('Only cuts can be applied from here. Set boosts and the low cut yourself on the mixer.');
  const s=strips[d.strip];history.push({s:snapshot(),r:ringing});let n=0;
  for(const c of cuts){const b=[...s.bands].reverse().find(b=>b.t==2&&Math.abs(b.g)<.02);if(!b)break;b.f=+c.f;b.g=Math.max(-9,Math.min(0,+c.g));b.q=+c.q;n++;if(Math.abs(log2(+c.f/2480))<.17)ringing=false}
  if(!n){history.pop();throw new Error('No free EQ band. Flatten one on the mixer first.')}return{count:n}},
 undo2:d=>{need(d);if(!history.length)throw new Error('Nothing to undo.');const h=history.pop();strips=h.s;ringing=h.r;if(ringing)ringStart=Date.now()-2000;return{}},
 save:d=>{const nm=(d.name||'').replace(/[^\w -]/g,'').trim();if(!nm)throw new Error('Type a name for this sound.');const o=store.get();
  o[nm]={notes:d.notes||'',types:d.types||{},date:new Date().toISOString().slice(0,16).replace('T',' '),strips:snapshot()};store.set(o);return{count:Object.keys(strips).length*4}},
 saved:()=>({names:Object.keys(store.get()).sort()}),
 view:d=>{const o=store.get()[d.name];if(!o)throw new Error('There is no saved sound called '+d.name);return{notes:o.notes,types:o.types,text:describe(o.strips,d.strip).join(' | ')||'Flat EQ, nothing else set'}},
 compare:d=>{const o=store.get(),a=o[d.a],b=o[d.b];if(!a||!b)throw new Error('Pick two saved sounds.');const rows=[];
  for(const id of IDS){const x=describe(a.strips,id).join(' | ')||'Flat',y=describe(b.strips,id).join(' | ')||'Flat';if(x!=y)rows.push({strip:id,name:a.strips[id].name||id,a:x,b:y})}
  const s=strips[d.strip]?d.strip:'ch01';return{rows,same:!rows.length,curves:{a:r1(eqCurve(a.strips[s].bands)),b:r1(eqCurve(b.strips[s].bands))}}},
 applysaved:d=>{need(d);const o=store.get()[d.name];if(!o)throw new Error('There is no saved sound called '+d.name);history.push({s:snapshot(),r:ringing});let n=0;
  for(const id of IDS){if(d.only&&id!=d.only)continue;strips[id].bands=JSON.parse(JSON.stringify(o.strips[id].bands));n+=strips[id].bands.length}
  if(o.strips.ch01.bands.some(b=>Math.abs(log2(b.f/2480))<.17&&b.g<-1))ringing=false;return{count:n,notes:o.notes,types:o.types}},
 export:d=>{const o=store.get()[d.name];if(!o)throw new Error('There is no saved sound called '+d.name);const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
  const rows=IDS.map(id=>{const l=describe(o.strips,id),n=o.strips[id].name;return(l.length||n)?'<tr><td>'+id+'</td><td>'+esc(n)+'</td><td>'+esc(o.types[id]||'')+'</td><td>'+esc(l.join(' | ')||'Flat')+'</td></tr>':''}).join('');
  return{html:'<!doctype html><meta charset=utf-8><title>'+esc(d.name)+'</title><style>body{font:13px system-ui,sans-serif;margin:24px}td,th{border:1px solid #bbb;padding:4px 6px;text-align:left}table{border-collapse:collapse;width:100%;margin-top:12px}</style><h1>'+esc(d.name)+'</h1><div>XR18 (demo) - saved '+o.date+'</div><p><b>Notes:</b> '+esc(o.notes||'-')+'</p><table><tr><th>Strip</th><th>Name</th><th>Type</th><th>Settings</th></tr>'+rows+'</table>'}}
};
window.fetch=function(url,opts){const name=String(url).replace(/^.*\/api\//,'');let body={};try{body=opts&&opts.body?JSON.parse(opts.body):{}}catch(e){}
 let out;try{out=ROUTES[name]?ROUTES[name](body):{}}catch(e){out={error:e.message}}
 return Promise.resolve({json:()=>Promise.resolve(out)})};
document.addEventListener('DOMContentLoaded',()=>{const b=document.createElement('div');
 b.style.cssText='background:#e9dfa8;color:#222;padding:8px 12px;border-radius:4px;margin-bottom:12px;font-weight:600';
 b.textContent='DEMO: simulated mixer and audio. Nothing is connected and nothing real is changed. Try "Check this channel", then tick "Allow changes" to apply a cut.';
 document.body.insertBefore(b,document.body.firstChild)});
})();
