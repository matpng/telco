const {chromium}=require('playwright'),assert=require('node:assert/strict');
let observedPage,observedBrowser;
(async()=>{
 const browser=await chromium.launch({headless:true});observedBrowser=browser;const context=await browser.newContext({viewport:{width:390,height:844},colorScheme:'dark'});
 const page=await context.newPage();observedPage=page;page.on('console',m=>{if(m.type()==='error')console.error('BROWSER:',m.text());});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('https://accounts.google.com/gsi/client',r=>r.fulfill({contentType:'text/javascript',body:'window.google={accounts:{id:{initialize:o=>window.fixtureCallback=o.callback,prompt:()=>{},cancel:()=>{},disableAutoSelect:()=>{}}}};'}));
 await page.route('https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js',r=>r.fulfill({contentType:'text/javascript',headers:{'Access-Control-Allow-Origin':'*'},body:'export const initializeApp=()=>({});'}));
 await page.route('https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js',r=>r.fulfill({contentType:'text/javascript',headers:{'Access-Control-Allow-Origin':'*'},body:'export const getAuth=()=>({}),inMemoryPersistence={},setPersistence=async()=>{},signOut=async()=>{};'}));
 const bootResponse=page.waitForResponse(r=>r.url().endsWith('/api/web/session'));await page.goto('http://localhost:8767/app');const boot=await(await bootResponse).json();
 await page.locator('#consent').check();await page.waitForFunction(()=>!!window.fixtureCallback);
 const response=await context.request.post('http://localhost:8767/fixture/token',{data:{nonce:boot.nonce}});const {token}=await response.json();
 // Lose the successful auth response; the app must recover its server session.
 await page.route('**/api/web/auth/google',async route=>{await route.fetch();await route.abort('failed');});
 await page.evaluate(token=>window.fixtureCallback({credential:token}),token);
 await page.locator('#workspace').waitFor({state:'visible',timeout:15000});assert.equal(await page.locator('#account-name').textContent(),'UI acceptance');
 await page.getByRole('button',{name:'Top up',exact:true}).click();
 await page.locator('#upload').setInputFiles('web/test-voucher.png');await page.waitForFunction(()=>document.getElementById('pin').value==='1234567890123',null,{timeout:90000});
 assert.equal(await page.locator('#topup').isEnabled(),true);await page.screenshot({path:'web-browser-acceptance.png',fullPage:true,mask:[page.locator('#pin')]});
 await page.locator('#pin').fill('123');assert.equal(await page.locator('#topup').isEnabled(),false);
 await page.waitForFunction(()=>Object.keys(localStorage).filter(x=>x.startsWith('mx-events:')).every(x=>JSON.parse(localStorage.getItem(x)).length===0),null,{timeout:15000});
 await page.getByRole('button',{name:'History',exact:true}).click();await page.locator('#history-list').getByText('scan result').waitFor({timeout:15000});
 await page.getByRole('button',{name:'Settings',exact:true}).click();await page.locator('#phone').fill('70000000');await page.locator('#save-profile').click();await page.getByText('Mobile number saved.',{exact:false}).waitFor();
 await page.locator('#sign-out').click();await page.locator('#sign-in').waitFor({state:'visible'});assert.equal(await page.locator('#pin').inputValue(),'');
 assert.deepEqual(errors,[]);await browser.close();console.log('PASS: mobile dark web UI, signed identity fixture, lost-response recovery, real local-image OCR, incomplete PIN block, own history, profile and sign-out');
})().catch(async e=>{console.error(e);if(observedPage){console.error('SCAN:',await observedPage.locator('#scan-progress').textContent().catch(()=>''));await observedPage.screenshot({path:'web-browser-failure.png',fullPage:true}).catch(()=>{});}if(observedBrowser)await observedBrowser.close();process.exit(1)});
