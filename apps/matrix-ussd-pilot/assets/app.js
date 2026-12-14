/* Identity tokens and voucher pixels/PINs stay in memory; session cookies are HttpOnly. */
(() => {'use strict';
const $=id=>document.getElementById(id), policy=window.MxVoucher;
let boot=null,me=null,working=false,pending=null,auth=null,firebase=null,network='digicel',activeTab='enquiries',remote=[],ocr=null,scanBusy=false,scanId=0,pumpBusy=false;
// Epochs prevent a response for a cleared profile from changing the new one.
let epoch=0,starting=0,clearing=false,historyRun=0,voucherRevision=0,voucherBusy=null,handoff=null,handoffTimer=null;
const requests=new Set(),scripts=new Map();
const scope=()=>({epoch,uid:me?.user_id||'',csrf:boot?.csrf||''});
const current=s=>s.epoch===epoch&&s.uid===(me?.user_id||'');
const stale=()=>Object.assign(Error(''),{name:'StaleProfile'});
const locked=fn=>navigator.locks?navigator.locks.request('mxussd-session',fn):fn();
function announce(uid){try{const previous=JSON.parse(localStorage.getItem('mx-profile-change')||'null');if(previous?.uid!==uid)localStorage.setItem('mx-profile-change',JSON.stringify({uid,nonce:crypto.randomUUID()}));}catch{}}
function resetProfile(){epoch++;historyRun++;for(const r of requests)r.abort();requests.clear();cancelVoucher();cancelScan();me=null;remote=[];pending=null;boot=null;$('workspace').inert=false;$('workspace').hidden=true;$('history-list').replaceChildren();$('history-search').value='';$('phone').value='';$('profile-summary').textContent='';$('account-name').textContent='';$('consent').checked=false;$('save-profile').disabled=false;}
window.addEventListener('storage',e=>{if(e.key==='mx-profile-change'){resetProfile();working=false;clearing=false;start();}});
const status=(text,error=false)=>{if(!text)return;$('connection').textContent=text;$('connection').classList.toggle('error',error);};
function authError(text){$('auth-error').textContent=text;$('auth-error').hidden=!text;}
function setBusy(value){working=value;button();}
function button(){$('google-button').disabled=working||!boot||(boot.google_enabled&&!auth)||!$('consent').checked;}
async function api(path,body,timeout=30000,s=scope()){
 if(!current(s))throw stale();
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeout);requests.add(controller);
 const headers={};if(s.uid&&path!=='/api/web/session')headers['X-Mx-Profile']=s.uid;
 if(body!==undefined)Object.assign(headers,{'Content-Type':'application/json','X-Mx-CSRF':s.csrf});
 try{const r=await fetch(path,{method:body===undefined?'GET':'POST',credentials:'same-origin',cache:'no-store',signal:controller.signal,headers,body:body===undefined?undefined:JSON.stringify(body)});let data;try{data=await r.json();}catch{throw Error('The service is temporarily busy. Please try again.');}if(!current(s))throw stale();if(!r.ok){if(!clearing&&((s.uid&&(r.status===401||r.status===403))||data.code==='profile_changed'))setTimeout(()=>{if(current(s))start();},0);const e=Error(data.error||'The request could not complete.');e.status=r.status;throw e;}return data;
 }catch(e){if(!current(s))throw stale();if(e.name==='AbortError')throw Error('The connection took too long. Check internet access and retry; a completed connection will be recovered.');if(e instanceof TypeError)throw Error('The secure connection was interrupted. Check mobile data or Wi-Fi and try again.');throw e;}finally{clearTimeout(timer);requests.delete(controller);}
}
async function prepareFirebase(){
 try{const [app,identity]=await bounded(Promise.all([import('https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js'),import('https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js')]),20000,'Google sign-in could not load in time.');firebase=identity;auth=identity.getAuth(app.initializeApp(boot.firebase));await identity.setPersistence(auth,identity.inMemoryPersistence);button();}
 catch{authError('Google’s account chooser could not load. Allow Google sign-in in your browser and retry.');$('retry-connection').hidden=false;}
}
function loadGoogle(){
 if(window.google?.accounts?.id)return initializeGoogle();
 if(document.getElementById('google-client'))return;
 const script=document.createElement('script');script.id='google-client';script.src='https://accounts.google.com/gsi/client';script.async=true;script.onload=initializeGoogle;script.onerror=()=>{status('One Tap is unavailable here. Use Continue with Google.');};document.head.append(script);
}
function initializeGoogle(){
 if(me||!boot?.client_id)return;
 try{google.accounts.id.initialize({client_id:boot.client_id,nonce:boot.nonce,callback:r=>receive(r.credential,'google'),use_fedcm_for_prompt:true,use_fedcm_for_button:true,auto_select:false,cancel_on_tap_outside:false,itp_support:true});if(!sessionStorage.getItem('mx-signed-out'))google.accounts.id.prompt();}
 catch{status('Use Continue with Google to choose your account.');}
}
async function receive(token,provider){
 if(working)return;
 if(!$('consent').checked){pending={token,provider};authError('Your Google account is selected. Agree to the service-data notice to finish signing in.');return;}
 setBusy(true);authError('');status('Finishing secure sign-in…');
 try{const d=await api('/api/web/auth/google',{id_token:token,provider,consent:true,challenge:boot.challenge});boot.csrf=d.csrf;activate(d.profile);pending=null;sessionStorage.removeItem('mx-signed-out');}
 catch(e){try{const d=await api('/api/web/session');if(d.profile){boot=d;activate(d.profile);return;}}catch{}authError(e.message);status('Sign-in did not finish. You can retry safely.',true);$('retry-connection').hidden=false;}
 finally{if(auth&&firebase)firebase.signOut(auth).catch(()=>{});setBusy(false);}
}
async function start(){
 if(working||clearing)return;
 const run=++starting,s=scope();authError('');status('Connecting securely…');$('retry-connection').hidden=true;
 try{const d=await locked(()=>api('/api/web/session',undefined,30000,s));if(run!==starting||!current(s))return;boot=d;if(!boot.google_enabled&&new URLSearchParams(location.search).get('next')==='admin'){location.assign('/admin');return;}if(boot.profile&&!(new URLSearchParams(location.search).get('next')==='admin'&&!boot.profile.is_admin)){activate(boot.profile);return;}if(me){const saved=boot;resetProfile();boot=saved;announce('');}$('workspace').hidden=true;$('sign-in').hidden=false;status(boot.google_enabled?'Choose your Google account to continue.':'Google sign-in is off · Continue without an account.');if(boot.google_enabled){loadGoogle();if(!auth)prepareFirebase();else button();}else button();}
 catch(e){if(!current(s)||run!==starting)return;authError(e.message);status('Could not connect to MxUSSD.',true);$('retry-connection').hidden=false;button();}
}
function showProfile(){const p=me;$('account-name').textContent=p.name;$('profile-summary').textContent=[p.name,p.email,'Profile ID: '+p.user_id].filter(Boolean).join('\n');$('phone').value=p.phone||'';}
function activate(p){if(p.is_admin&&new URLSearchParams(location.search).get('next')==='admin'){location.assign('/admin');return;}if(me?.user_id!==p.user_id){const saved=boot;resetProfile();boot=saved;}me=p;announce(p.user_id);$('sign-in').hidden=true;$('workspace').hidden=false;showProfile();status((boot.google_enabled?'Signed in securely':'Ready · Device profile')+' · '+(navigator.onLine?'Connected':'Offline'));window.google?.accounts?.id?.cancel();event('app_open');pump();if(activeTab==='history')history();}
$('consent').onchange=()=>{button();if($('consent').checked&&pending){const p=pending;pending=null;receive(p.token,p.provider);}};
$('google-button').onclick=async()=>{
 if(working)return;
 if(!boot.google_enabled){const s=scope(),challenge=boot.challenge;setBusy(true);authError('');try{const d=await locked(()=>api('/api/web/auth/device',{consent:true,challenge},30000,s));boot.csrf=d.csrf;activate(d.profile);}catch(e){if(!current(s))return;try{const d=await locked(()=>api('/api/web/session',undefined,30000,s));if(d.profile){boot=d;activate(d.profile);return;}}catch{}authError(e.message);$('retry-connection').hidden=false;}finally{setBusy(false);}return;}
 if(!auth)return;
 // Invoke synchronously from the user gesture so popup blockers can allow it.
 const promise=firebase.signInWithPopup(auth,new firebase.GoogleAuthProvider());setBusy(true);authError('');status('Choose your Google account in the Google window…');
 bounded(promise,120000,'The Google window took too long. Close it and try again.').then(async r=>{const token=await r.user.getIdToken();setBusy(false);await receive(token,'firebase');}).catch(e=>{setBusy(false);const messages={'auth/popup-closed-by-user':'Sign-in was cancelled. Continue with Google when you are ready.','auth/popup-blocked':'Your browser blocked the Google window. Allow popups for MxUSSD, then retry.','auth/unauthorized-domain':'Google sign-in is not yet enabled for this website. The administrator must authorize ussd.matrixpng.net.','auth/network-request-failed':'Google could not connect. Check internet access and try again.'};authError(messages[e.code]||(e.message==='The Google window took too long. Close it and try again.'?e.message:'Google sign-in could not complete. Please try again.'));status('Sign-in is waiting.');});
};
$('retry-connection').onclick=start;
const queueKey=()=>me?'mx-events:'+me.user_id:null,historyKey=()=>me?'mx-history:'+me.user_id:null;
function read(key){try{const rows=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(rows)?rows:[];}catch{return [];}}
function write(key,value){try{localStorage.setItem(key,JSON.stringify(value));}catch{status('Browser storage is unavailable; history will not persist.',true);}}
function event(name,data={}){if(!me)return;const k=queueKey();write(k,[...read(k),{id:crypto.randomUUID(),event:name,...data}].slice(-200));pump();}
async function pump(){if(pumpBusy||!me||clearing||!navigator.onLine)return;pumpBusy=true;const s=scope(),k=queueKey();try{for(let n=0;n<30;n++){if(!current(s))break;const item=read(k)[0];if(!item)break;await api('/api/web/events',item,30000,s);if(!current(s))break;write(k,read(k).filter(x=>x.id!==item.id));}}catch(e){if(!current(s))return;if(e.status===401||e.status===403){status('Your app session expired. Reconnect to sync activity.',true);}else status('Activity is queued; it will retry when connected.');}finally{pumpBusy=false;}}
window.addEventListener('online',()=>{status('Connected');pump();});window.addEventListener('offline',()=>status('Offline · local history remains available'));setInterval(pump,30000);
function tab(name){if(name!==activeTab){if(activeTab==='topup'){cancelVoucher();cancelScan();validate();}else{voucherRevision++;closeHandoff();}}activeTab=name;document.querySelectorAll('.app-panel').forEach(x=>x.hidden=x.id!=='panel-'+name);document.querySelectorAll('[data-tab]').forEach(x=>{if(x.dataset.tab===name)x.setAttribute('aria-current','page');else x.removeAttribute('aria-current');});event('screen_view',{screen:name});if(name==='history')history();}
document.querySelectorAll('[data-tab]').forEach(x=>x.onclick=()=>tab(x.dataset.tab));
document.querySelectorAll('[data-network]').forEach(x=>x.onclick=()=>{voucherRevision++;closeHandoff();network=x.dataset.network;updateEnquiry();document.querySelectorAll('[data-network]').forEach(y=>y.setAttribute('aria-pressed',String(y===x)));});
function local(label,carrier,state){const k=historyKey();write(k,[{label,network:carrier,state,at:Date.now()},...read(k)].slice(0,100));}
function dial(command){location.href='tel:'+encodeURIComponent(command);}
function enquiryChoice(){return policy.enquiry(network,$('enquiry-type').value);}
function updateEnquiry(){const types=$('enquiry-type');for(const option of types.options)option.hidden=!policy.enquiry(network,option.value);if(!enquiryChoice())types.value='airtime';const choice=enquiryChoice();$('enquiry-description').textContent=choice.label+' · '+choice.command+' · use your '+choice.network+' SIM.';}
$('enquiry-type').onchange=()=>{voucherRevision++;closeHandoff();updateEnquiry();};
const onPhone=()=>navigator.userAgentData?.mobile===true||/Android|iPhone|iPod/i.test(navigator.userAgent);
function closeHandoff(){clearTimeout(handoffTimer);handoff=null;$('phone-handoff').hidden=true;const c=$('handoff-qr');c.getContext('2d').clearRect(0,0,c.width,c.height);c.width=c.height=0;}
function cancelVoucher(){voucherRevision++;voucherBusy=null;closeHandoff();$('pin').value='';$('candidates').replaceChildren();}
function cancelScan(){scanId++;scanBusy=false;const worker=ocr;ocr=null;worker?.terminate().catch(()=>{});$('camera').value='';$('upload').value='';$('scan-progress').textContent='';}
async function handToPhone(command,s,revision){
 await loadScript('/app-assets/ocr/qrcode.js',()=>window.qrcode);
 if(!current(s)||revision!==voucherRevision||document.hidden)throw stale();
 const qr=qrcode(0,'M');qr.addData('tel:'+encodeURIComponent(command));qr.make();
 const count=qr.getModuleCount(),cell=6,margin=4,c=$('handoff-qr');c.width=c.height=(count+margin*2)*cell;const ctx=c.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,c.width,c.height);ctx.fillStyle='#000';for(let y=0;y<count;y++)for(let x=0;x<count;x++)if(qr.isDark(y,x))ctx.fillRect((x+margin)*cell,(y+margin)*cell,cell,cell);
 handoff={command,s,revision};$('phone-handoff').hidden=false;clearTimeout(handoffTimer);handoffTimer=setTimeout(()=>{closeHandoff();status('The private QR code was hidden. Prepare it again when your phone is ready.');},120000);$('phone-handoff').scrollIntoView({block:'nearest',behavior:'smooth'});
}
$('close-handoff').onclick=closeHandoff;
$('copy-command').onclick=async()=>{const h=handoff;if(!h||!current(h.s))return;try{await navigator.clipboard.writeText(h.command);if(handoff===h)status('Command copied. Paste into your phone dialler and clear the clipboard after use.');}catch{if(handoff===h)status('Clipboard access is unavailable. Scan the code or use the Android app.',true);}};
$('enquire').textContent=onPhone()?'Open phone dialler':'Show phone QR code';
$('enquire').onclick=async()=>{if(!me||clearing)return;const s=scope(),carrier=network,choice=enquiryChoice(),revision=++voucherRevision;if(!choice)return;closeHandoff();try{if(onPhone()){dial(choice.command);local(choice.label,carrier,'Dialler requested · result unconfirmed');}else{await handToPhone(choice.command,s,revision);local(choice.label,carrier,'Phone QR prepared · result unconfirmed');}if(current(s))event('enquiry_requested',{network:carrier,screen:'enquiries'});}catch(e){if(current(s)&&e.name!=='StaleProfile')status('The phone code could not load. Check the connection and retry.',true);}};
function validate(){const pin=policy.clean($('pin').value),carrier=$('voucher-network').value;const good=policy.valid(pin,carrier);$('topup').disabled=!good||scanBusy||voucherBusy||clearing;$('topup').textContent=onPhone()?'Top up on phone':'Show phone QR code';$('pin-state').textContent=good?(onPhone()?'Complete number · ready to open your phone.':'Complete number · ready for a private phone QR code.'):carrier==='bmobile'?'Enter the complete 12–20 digit TopKad number.':'Enter all '+(carrier==='digicel'?13:15)+' digits.';}
$('pin').oninput=()=>{voucherRevision++;closeHandoff();if(scanBusy)cancelScan();validate();};$('voucher-network').onchange=()=>{cancelVoucher();cancelScan();validate();};
async function fingerprint(value){let raw=localStorage.getItem('mx-voucher-key');if(!raw){raw=Array.from(crypto.getRandomValues(new Uint8Array(32)),x=>x.toString(16).padStart(2,'0')).join('');localStorage.setItem('mx-voucher-key',raw);}const key=await crypto.subtle.importKey('raw',Uint8Array.from(raw.match(/../g),x=>parseInt(x,16)),{name:'HMAC',hash:'SHA-256'},false,['sign']);return Array.from(new Uint8Array(await crypto.subtle.sign('HMAC',key,new TextEncoder().encode(value))),x=>x.toString(16).padStart(2,'0')).join('');}
$('topup').onclick=async()=>{const pin=policy.clean($('pin').value),carrier=$('voucher-network').value;if(!me||clearing||voucherBusy||!policy.valid(pin,carrier))return;const s=scope(),revision=++voucherRevision;voucherBusy=revision;validate();closeHandoff();try{
 if(!onPhone()){await handToPhone(policy.command(pin,carrier),s,revision);local('Voucher top-up',carrier,'Phone QR prepared · carrier result unconfirmed');event('topup_outcome',{state:'handoff_ready',network:carrier,screen:'topup'});status('Scan the private code with your phone. The top-up has not been confirmed by the carrier.');return;}
 const reserveAndDial=async()=>{
  const hashes=await Promise.all([fingerprint('voucher:'+pin),...['digicel','vodafone','bmobile'].map(n=>fingerprint(n+':'+pin))]);
  if(!current(s)||revision!==voucherRevision||policy.clean($('pin').value)!==pin||$('voucher-network').value!==carrier||activeTab!=='topup'||document.hidden)return;
  const key='mx-voucher-fingerprints',seen=read(key);
  if(hashes.some(hash=>seen.includes(hash))){status('A dialler request was already made for this voucher. Check the carrier balance before trying it again.',true);return;}
  localStorage.setItem(key,JSON.stringify([...seen,hashes[0]].slice(-500)));
  if(!read(key).includes(hashes[0]))throw Error('Could not save voucher reservation');
  local('Voucher top-up',carrier,'Dialler requested · carrier result unconfirmed');event('topup_outcome',{state:'dialer_opened_unconfirmed',network:carrier,screen:'topup'});$('pin').value='';status('Check the SIM and send in your phone’s dialler. The browser cannot confirm the carrier result.');dial(policy.command(pin,carrier));
 };
 if(navigator.locks)await navigator.locks.request('mxussd-voucher',reserveAndDial);else await reserveAndDial();
 }catch(e){if(current(s)&&e.name!=='StaleProfile')status(onPhone()?'Secure duplicate protection is unavailable. Use the native Android app to top up.':'The phone code could not load. Check the connection and retry.',true);}finally{if(current(s)&&voucherBusy===revision){voucherBusy=null;validate();}}};
function loadScript(path,ready){if(ready())return Promise.resolve();if(!scripts.has(path)){const promise=new Promise((resolve,reject)=>{const tag=document.createElement('script');tag.src=path;tag.onload=()=>ready()?resolve():reject(Error('Asset unavailable'));tag.onerror=()=>{tag.remove();reject(Error('Asset unavailable'));};document.head.append(tag);});scripts.set(path,promise);promise.catch(()=>scripts.delete(path));}return bounded(scripts.get(path),20000,'The local reader could not load. Check internet access and retry.');}
async function script(path){return loadScript(path,()=>window.Tesseract);}
function bounded(promise,ms,message){let timer;return Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(message)),ms);})]).finally(()=>clearTimeout(timer));}
async function scan(file){if(!file||scanBusy)return;if(file.size>15*1024*1024){$('scan-progress').textContent='Choose an image smaller than 15 MB.';return;}cancelVoucher();scanBusy=true;const id=++scanId,s=scope(),carrier=$('voucher-network').value;const validScan=()=>id===scanId&&current(s)&&activeTab==='topup'&&carrier===$('voucher-network').value;validate();event('scan_started',{screen:'topup',state:'started'});$('candidates').replaceChildren();$('pin').value='';$('scan-progress').textContent='Reading your image locally…';let image,canvas;
 try{image=await createImageBitmap(file);if(image.width*image.height>50000000)throw Error('This image is too large. Crop to the voucher and try again.');const scale=Math.min(1,2200/Math.max(image.width,image.height));canvas=document.createElement('canvas');canvas.width=Math.round(image.width*scale);canvas.height=Math.round(image.height*scale);canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);image.close();image=null;
  await bounded(script('/app-assets/ocr/tesseract.min.js'),20000,'The image reader could not load. Check internet access, retry, or enter the digits.');if(!validScan())throw stale();if(!ocr){const creation=Tesseract.createWorker('eng',1,{workerPath:'/app-assets/ocr/worker.min.js',corePath:'/app-assets/ocr/core',langPath:'/app-assets/ocr/lang',workerBlobURL:false,logger:m=>{if(validScan()&&m.status==='recognizing text')$('scan-progress').textContent='Reading voucher · '+Math.round(m.progress*100)+'%';}});creation.then(w=>{if(!validScan())w.terminate().catch(()=>{});}).catch(()=>{});const worker=await bounded(creation,45000,'The image reader took too long to start. Check internet access, retry, or enter the digits.');if(!validScan()){worker.terminate().catch(()=>{});throw stale();}ocr=worker;}
  const result=await bounded(ocr.recognize(canvas),45000,'Reading the image took too long. Crop to the PIN, retry, or enter the digits.');canvas.width=canvas.height=0;const pins=policy.candidates(result.data.text,carrier);result.data.text='';if(!validScan())throw stale();
  if(pins.length===1){$('pin').value=pins[0];$('scan-progress').textContent='Voucher number filled automatically. Check the digits and network.';event('scan_result',{state:'recognized',screen:'topup'});}
  else if(pins.length>1){$('scan-progress').textContent='More than one possible number found. Choose the printed voucher PIN.';for(const pin of pins){const b=document.createElement('button');b.className='app-secondary';b.textContent=pin;b.onclick=()=>{if(!current(s)||carrier!==$('voucher-network').value||id+1!==scanId)return;voucherRevision++;closeHandoff();$('pin').value=pin;$('candidates').replaceChildren();validate();};$('candidates').append(b);}event('scan_result',{state:'ambiguous',screen:'topup'});}
  else throw Error('No complete voucher number found. Crop to the PIN, improve the light, or enter the digits.');
 }catch(e){image?.close();if(!validScan())return;$('scan-progress').textContent=e.message||'The image could not be read. Try another photo or enter the digits.';event('scan_result',{state:'failed',screen:'topup'});if(ocr){const failedWorker=ocr;ocr=null;await bounded(failedWorker.terminate(),3000,'Reader closed').catch(()=>{});}}
 finally{if(canvas)canvas.width=canvas.height=0;if(validScan()){scanId++;scanBusy=false;$('camera').value='';$('upload').value='';validate();}}
}
$('camera').onchange=e=>scan(e.target.files[0]);$('upload').onchange=e=>scan(e.target.files[0]);
async function history(refresh=true){if(!me||clearing)return;const s=scope(),run=refresh?++historyRun:historyRun;if(refresh){try{const d=await api('/api/web/history',undefined,30000,s);if(!current(s)||run!==historyRun)return;remote=d.events;}catch(e){if(!current(s)||run!==historyRun)return;status(e.message,true);}}if(!current(s))return;const q=$('history-search').value.toLowerCase(),rows=[...read(historyKey()).map(x=>({title:x.label+' · '+x.network,detail:x.state,at:x.at})),...remote.map(x=>({title:x.event.replaceAll('_',' ')+(x.data.network?' · '+x.data.network:''),detail:(x.data.state==='handoff_ready'?'Phone QR prepared · result unconfirmed':x.data.state||'Service activity')+(x.data.source==='web'?' · Web':' · Android'),at:x.received*1000}))].sort((a,b)=>b.at-a.at).filter(x=>(x.title+' '+x.detail).toLowerCase().includes(q));$('history-list').replaceChildren();for(const x of rows){const row=document.createElement('div');row.className='history-row';const title=document.createElement('strong'),detail=document.createElement('span'),date=document.createElement('small');title.textContent=x.title;detail.textContent=x.detail;date.textContent=new Date(x.at).toLocaleString();row.append(title,detail,date);$('history-list').append(row);}if(!rows.length)$('history-list').textContent='No matching activity yet.';}
$('history-search').oninput=()=>history(false);$('refresh-history').onclick=()=>history();$('clear-history').onclick=()=>{localStorage.removeItem(historyKey());event('local_history_cleared',{state:'cleared',screen:'history'});history(false);status('This browser’s history was cleared. Server activity remains.');};
$('save-profile').onclick=async()=>{if(!me||clearing)return;const s=scope();$('save-profile').disabled=true;try{const d=await api('/api/web/profile',{phone:$('phone').value.trim()},30000,s);if(!current(s))return;me={...me,...d.profile};showProfile();status('Mobile number saved.');}catch(e){if(current(s))status(e.message,true);}finally{if(current(s))$('save-profile').disabled=false;}};
$('sign-out').onclick=async()=>{if(!me||clearing)return;clearing=true;epoch++;for(const r of requests)r.abort();const s=scope(),q=queueKey(),h=historyKey();cancelVoucher();cancelScan();$('workspace').inert=true;status('Clearing this browser’s profile…');try{await locked(()=>api('/api/web/logout',{},30000,s));if(!current(s))return;try{localStorage.removeItem(q);localStorage.removeItem(h);}catch{}resetProfile();announce('');sessionStorage.setItem('mx-signed-out','1');window.google?.accounts?.id?.disableAutoSelect();if(auth)firebase.signOut(auth).catch(()=>{});clearing=false;await start();}catch(e){if(current(s)){status(e.message,true);$('workspace').inert=false;clearing=false;validate();}}};
window.addEventListener('pagehide',()=>{cancelVoucher();cancelScan();pending=null;});
document.addEventListener('visibilitychange',()=>{if(document.hidden){cancelVoucher();cancelScan();validate();}});
updateEnquiry();validate();start();
})();
