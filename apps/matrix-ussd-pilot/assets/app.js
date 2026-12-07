/* Identity tokens and voucher pixels/PINs stay in memory; session cookies are HttpOnly. */
(() => {'use strict';
const $=id=>document.getElementById(id), policy=window.MxVoucher;
let boot=null,me=null,working=false,pending=null,auth=null,firebase=null,network='digicel',activeTab='enquiries',remote=[],ocr=null,scanBusy=false,scanId=0,pumpBusy=false;
const status=(text,error=false)=>{$('connection').textContent=text;$('connection').classList.toggle('error',error);};
function authError(text){$('auth-error').textContent=text;$('auth-error').hidden=!text;}
function setBusy(value){working=value;button();}
function button(){$('google-button').disabled=working||!boot||(boot.google_enabled&&!auth)||!$('consent').checked;}
async function api(path,body,timeout=30000){
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeout);
 try{const r=await fetch(path,{method:body===undefined?'GET':'POST',credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:body===undefined?{}:{'Content-Type':'application/json','X-Mx-CSRF':boot?.csrf||''},body:body===undefined?undefined:JSON.stringify(body)});let data;try{data=await r.json();}catch{throw Error('The service is temporarily busy. Please try again.');}if(!r.ok){if(me&&(r.status===401||r.status===403)&&path!=='/api/web/logout')setTimeout(start,0);const e=Error(data.error||'The request could not complete.');e.status=r.status;throw e;}return data;
 }catch(e){if(e.name==='AbortError')throw Error('The connection took too long. Check internet access and retry; a completed sign-in will be recovered.');if(e instanceof TypeError)throw Error('The secure connection was interrupted. Check mobile data or Wi-Fi and try again.');throw e;}finally{clearTimeout(timer);}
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
 if(working)return;
 authError('');status('Connecting securely…');$('retry-connection').hidden=true;
 try{boot=await api('/api/web/session');if(!boot.google_enabled&&new URLSearchParams(location.search).get('next')==='admin'){location.assign('/admin');return;}if(boot.profile&&!(new URLSearchParams(location.search).get('next')==='admin'&&!boot.profile.is_admin)){activate(boot.profile);return;}me=null;$('workspace').hidden=true;$('sign-in').hidden=false;status(boot.google_enabled?'Choose your Google account to continue.':'Google sign-in is off · Continue without an account.');if(boot.google_enabled){loadGoogle();if(!auth)prepareFirebase();else button();}else button();}
 catch(e){authError(e.message);status('Could not connect to MxUSSD.',true);$('retry-connection').hidden=false;button();}
}
function activate(p){if(p.is_admin&&new URLSearchParams(location.search).get('next')==='admin'){location.assign('/admin');return;}me=p;$('sign-in').hidden=true;$('workspace').hidden=false;$('account-name').textContent=p.name;$('profile-summary').textContent=p.name+'\n'+p.email+'\nUser ID: '+p.user_id;$('phone').value=p.phone||'';status('Signed in securely · '+(navigator.onLine?'Connected':'Offline'));window.google?.accounts?.id?.cancel();event('app_open');pump();}
$('consent').onchange=()=>{button();if($('consent').checked&&pending){const p=pending;pending=null;receive(p.token,p.provider);}};
$('google-button').onclick=async()=>{
 if(working)return;
 if(!boot.google_enabled){setBusy(true);authError('');try{const d=await api('/api/web/auth/device',{consent:true,challenge:boot.challenge});boot.csrf=d.csrf;activate(d.profile);}catch(e){try{const d=await api('/api/web/session');if(d.profile){boot=d;activate(d.profile);return;}}catch{}authError(e.message);$('retry-connection').hidden=false;}finally{setBusy(false);}return;}
 if(!auth)return;
 // Invoke synchronously from the user gesture so popup blockers can allow it.
 const promise=firebase.signInWithPopup(auth,new firebase.GoogleAuthProvider());setBusy(true);authError('');status('Choose your Google account in the Google window…');
 bounded(promise,120000,'The Google window took too long. Close it and try again.').then(async r=>{const token=await r.user.getIdToken();setBusy(false);await receive(token,'firebase');}).catch(e=>{setBusy(false);const messages={'auth/popup-closed-by-user':'Sign-in was cancelled. Continue with Google when you are ready.','auth/popup-blocked':'Your browser blocked the Google window. Allow popups for MxUSSD, then retry.','auth/unauthorized-domain':'Google sign-in is not yet enabled for this website. The administrator must authorize ussd.matrixpng.net.','auth/network-request-failed':'Google could not connect. Check internet access and try again.'};authError(messages[e.code]||(e.message==='The Google window took too long. Close it and try again.'?e.message:'Google sign-in could not complete. Please try again.'));status('Sign-in is waiting.');});
};
$('retry-connection').onclick=start;
const queueKey=()=>me?'mx-events:'+me.user_id:null,historyKey=()=>me?'mx-history:'+me.user_id:null;
function read(key){try{return JSON.parse(localStorage.getItem(key)||'[]');}catch{return [];}}
function write(key,value){try{localStorage.setItem(key,JSON.stringify(value));}catch{status('Browser storage is unavailable; history will not persist.',true);}}
function event(name,data={}){if(!me)return;const k=queueKey();write(k,[...read(k),{id:crypto.randomUUID(),event:name,...data}].slice(-200));pump();}
async function pump(){if(pumpBusy||!me||!navigator.onLine)return;pumpBusy=true;const owner=me.user_id,k=queueKey();try{for(let n=0;n<30;n++){if(me?.user_id!==owner)break;const item=read(k)[0];if(!item)break;await api('/api/web/events',item);write(k,read(k).filter(x=>x.id!==item.id));}}catch(e){if(e.status===401||e.status===403){status('Your session expired. Sign in again to sync activity.',true);}else status('Activity is queued; it will retry when connected.');}finally{pumpBusy=false;}}
window.addEventListener('online',()=>{status('Connected');pump();});window.addEventListener('offline',()=>status('Offline · local history remains available'));setInterval(pump,30000);
function tab(name){activeTab=name;document.querySelectorAll('.app-panel').forEach(x=>x.hidden=x.id!=='panel-'+name);document.querySelectorAll('[data-tab]').forEach(x=>{if(x.dataset.tab===name)x.setAttribute('aria-current','page');else x.removeAttribute('aria-current');});event('screen_view',{screen:name});if(name==='history')history();}
document.querySelectorAll('[data-tab]').forEach(x=>x.onclick=()=>tab(x.dataset.tab));
document.querySelectorAll('[data-network]').forEach(x=>x.onclick=()=>{network=x.dataset.network;document.querySelectorAll('[data-network]').forEach(y=>y.setAttribute('aria-pressed',String(y===x)));});
function local(label,carrier,state){const k=historyKey();write(k,[{label,network:carrier,state,at:Date.now()},...read(k)].slice(0,100));}
function dial(command){location.href='tel:'+encodeURIComponent(command);}
$('enquire').onclick=()=>{if(!me)return;event('enquiry_requested',{network,screen:'enquiries'});local('Account enquiry',network,'Dialler opened · result unconfirmed');dial('*120#');};
function validate(){const pin=policy.clean($('pin').value),carrier=$('voucher-network').value;const good=policy.valid(pin,carrier);$('topup').disabled=!good||scanBusy;$('pin-state').textContent=good?'Complete number · ready to open your phone.':carrier==='bmobile'?'Enter the complete 12–20 digit TopKad number.':'Enter all '+(carrier==='digicel'?13:15)+' digits.';}
$('pin').oninput=validate;$('voucher-network').onchange=()=>{$('pin').value='';$('candidates').replaceChildren();validate();};
async function fingerprint(pin,carrier){let raw=localStorage.getItem('mx-voucher-key');if(!raw){raw=Array.from(crypto.getRandomValues(new Uint8Array(32)),x=>x.toString(16).padStart(2,'0')).join('');localStorage.setItem('mx-voucher-key',raw);}const key=await crypto.subtle.importKey('raw',Uint8Array.from(raw.match(/../g),x=>parseInt(x,16)),{name:'HMAC',hash:'SHA-256'},false,['sign']);return Array.from(new Uint8Array(await crypto.subtle.sign('HMAC',key,new TextEncoder().encode(carrier+':'+pin))),x=>x.toString(16).padStart(2,'0')).join('');}
$('topup').onclick=async()=>{const pin=policy.clean($('pin').value),carrier=$('voucher-network').value;if(!me||!policy.valid(pin,carrier))return;try{const f=await fingerprint(pin,carrier),seen=read('mx-voucher-fingerprints');if(seen.includes(f)){status('This voucher already opened in the dialler. Check the carrier balance before trying it again.',true);return;}write('mx-voucher-fingerprints',[...seen,f].slice(-500));local('Voucher top-up',carrier,'Dialler opened · carrier result unconfirmed');event('topup_outcome',{state:'dialer_opened_unconfirmed',network:carrier,screen:'topup'});$('pin').value='';validate();status('Check the SIM and send in your phone’s dialler. The browser cannot confirm the carrier result.');dial(policy.command(pin,carrier));}catch{status('Secure duplicate protection is unavailable. Use the native Android app to top up.',true);}};
async function script(path){if(window.Tesseract)return;await new Promise((resolve,reject)=>{const s=document.createElement('script');s.src=path;s.onload=resolve;s.onerror=reject;document.head.append(s);});}
function bounded(promise,ms,message){let timer;return Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(message)),ms);})]).finally(()=>clearTimeout(timer));}
async function scan(file){if(!file||scanBusy)return;if(file.size>15*1024*1024){$('scan-progress').textContent='Choose an image smaller than 15 MB.';return;}scanBusy=true;const id=++scanId;validate();event('scan_started',{screen:'topup',state:'started'});$('candidates').replaceChildren();$('pin').value='';$('scan-progress').textContent='Reading your image locally…';let image;
 try{image=await createImageBitmap(file);if(image.width*image.height>50000000)throw Error('This image is too large. Crop to the voucher and try again.');const scale=Math.min(1,2200/Math.max(image.width,image.height)),canvas=document.createElement('canvas');canvas.width=Math.round(image.width*scale);canvas.height=Math.round(image.height*scale);canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);image.close();image=null;
  await bounded(script('/app-assets/ocr/tesseract.min.js'),20000,'The image reader could not load. Check internet access, retry, or enter the digits.');if(!ocr){const creation=Tesseract.createWorker('eng',1,{workerPath:'/app-assets/ocr/worker.min.js',corePath:'/app-assets/ocr/core',langPath:'/app-assets/ocr/lang',workerBlobURL:false,logger:m=>{if(m.status==='recognizing text')$('scan-progress').textContent='Reading voucher · '+Math.round(m.progress*100)+'%';}});creation.then(w=>{if(scanId!==id)w.terminate().catch(()=>{});}).catch(()=>{});ocr=await bounded(creation,45000,'The image reader took too long to start. Check internet access, retry, or enter the digits.');}
  const result=await bounded(ocr.recognize(canvas),45000,'Reading the image took too long. Crop to the PIN, retry, or enter the digits.');canvas.width=canvas.height=0;const pins=policy.candidates(result.data.text,$('voucher-network').value);result.data.text='';
  if(pins.length===1){$('pin').value=pins[0];$('scan-progress').textContent='Voucher number filled automatically. Check the digits and network.';event('scan_result',{state:'recognized',screen:'topup'});}
  else if(pins.length>1){$('scan-progress').textContent='More than one possible number found. Choose the printed voucher PIN.';for(const pin of pins){const b=document.createElement('button');b.className='app-secondary';b.textContent=pin;b.onclick=()=>{$('pin').value=pin;$('candidates').replaceChildren();validate();};$('candidates').append(b);}event('scan_result',{state:'ambiguous',screen:'topup'});}
  else throw Error('No complete voucher number found. Crop to the PIN, improve the light, or enter the digits.');
 }catch(e){image?.close();$('scan-progress').textContent=e.message||'The image could not be read. Try another photo or enter the digits.';event('scan_result',{state:'failed',screen:'topup'});if(ocr){await ocr.terminate().catch(()=>{});ocr=null;}}
 finally{scanId++;scanBusy=false;$('camera').value='';$('upload').value='';validate();}
}
$('camera').onchange=e=>scan(e.target.files[0]);$('upload').onchange=e=>scan(e.target.files[0]);
async function history(refresh=true){if(refresh){try{remote=(await api('/api/web/history')).events;}catch(e){status(e.message,true);}}const q=$('history-search').value.toLowerCase(),rows=[...read(historyKey()).map(x=>({title:x.label+' · '+x.network,detail:x.state,at:x.at})),...remote.map(x=>({title:x.event.replaceAll('_',' ')+(x.data.network?' · '+x.data.network:''),detail:(x.data.state||'Service activity')+(x.data.source==='web'?' · Web':' · Android'),at:x.received*1000}))].sort((a,b)=>b.at-a.at).filter(x=>(x.title+' '+x.detail).toLowerCase().includes(q));$('history-list').replaceChildren();for(const x of rows){const row=document.createElement('div');row.className='history-row';const title=document.createElement('strong'),detail=document.createElement('span'),date=document.createElement('small');title.textContent=x.title;detail.textContent=x.detail;date.textContent=new Date(x.at).toLocaleString();row.append(title,detail,date);$('history-list').append(row);}if(!rows.length)$('history-list').textContent='No matching activity yet.';}
$('history-search').oninput=()=>history(false);$('refresh-history').onclick=()=>history();$('clear-history').onclick=()=>{localStorage.removeItem(historyKey());event('local_history_cleared',{state:'cleared',screen:'history'});history(false);status('This browser’s history was cleared. Server activity remains.');};
$('save-profile').onclick=async()=>{try{const d=await api('/api/web/profile',{phone:$('phone').value.trim()});me=d.profile;status('Mobile number saved.');}catch(e){status(e.message,true);}};
$('sign-out').onclick=async()=>{try{await api('/api/web/logout',{});localStorage.removeItem(queueKey());localStorage.removeItem(historyKey());me=null;remote=[];$('pin').value='';$('candidates').replaceChildren();$('consent').checked=false;pending=null;sessionStorage.setItem('mx-signed-out','1');window.google?.accounts?.id?.disableAutoSelect();if(auth)await firebase.signOut(auth);await start();}catch(e){status(e.message,true);}};
window.addEventListener('pagehide',()=>{$('pin').value='';$('candidates').replaceChildren();pending=null;});
validate();start();
})();
