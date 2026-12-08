/* Real HTTP/browser races, including a transport that ignores AbortSignal. */
const {chromium}=require('playwright'),assert=require('node:assert/strict'),jsQR=require('jsqr');
let browser,page;const base='http://localhost:8767';
const visible=async(p,id)=>assert.equal(await p.locator(id).isVisible(),true);
const hidden=async(p,id)=>assert.equal(await p.locator(id).isVisible(),false);
async function join(p){await p.goto(base+'/app');if(await p.locator('#sign-in').isVisible()){await p.locator('#consent').check();await p.locator('#google-button').click();}await p.locator('#workspace').waitFor({state:'visible'});}
async function uid(p){return p.locator('#profile-summary').textContent();}
function hold(p,path){let release,arrive;const ready=new Promise(r=>arrive=r),gate=new Promise(r=>release=r);p.route('**'+path,async route=>{const response=await route.fetch();arrive();await gate;await route.fulfill({response}).catch(()=>{});});return{ready,release};}
(async()=>{
 browser=await chromium.launch({headless:true,...(process.env.MXUSSD_CHROMIUM?{executablePath:process.env.MXUSSD_CHROMIUM}:{})});const context=await browser.newContext({viewport:{width:1280,height:1000},colorScheme:'dark'});page=await context.newPage();const errors=[],bodies=[];page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url().startsWith(base+'/api/'))bodies.push(r.postData()||'');});
 await page.addInitScript(()=>{const original=window.fetch;window.fetch=(input,init={})=>{if(/\/api\/web\/(history|profile)$/.test(String(input))){const{signal,...options}=init;return original(input,options);}return original(input,init);};});
 await join(page);const original=await uid(page);assert.match(await page.locator('#connection').textContent(),/Device profile/);
 await page.locator('[data-tab=topup]').click();await page.locator('#pin').fill('1234567890123');await page.locator('#topup').click();await page.locator('#phone-handoff').waitFor({state:'visible'});
 const image=await page.locator('#handoff-qr').evaluate(c=>({width:c.width,height:c.height,rgba:Array.from(c.getContext('2d').getImageData(0,0,c.width,c.height).data)}));const decoded=jsQR(new Uint8ClampedArray(image.rgba),image.width,image.height);assert.equal(decoded.data,'tel:'+encodeURIComponent('*121*1234567890123#'));
 assert.equal(await page.evaluate(()=>localStorage.getItem('mx-voucher-fingerprints')),null);assert(!bodies.join('').includes('1234567890123'));assert.equal(page.url(),base+'/app');
 await page.screenshot({path:'web-desktop-handoff.png',fullPage:true,mask:[page.locator('#pin'),page.locator('#handoff-qr')]});
 await page.locator('#pin').fill('1234567890124');await hidden(page,'#phone-handoff');assert.equal(await page.locator('#handoff-qr').evaluate(c=>c.width),0);
 await page.clock.install();await page.locator('#topup').click();await visible(page,'#phone-handoff');await page.clock.fastForward(120001);await hidden(page,'#phone-handoff');await page.clock.resume();
 // An old history response must not overwrite a more recent refresh.
 const oldHistory=hold(page,'/api/web/history');await page.locator('[data-tab=history]').click();await oldHistory.ready;await page.unroute('**/api/web/history');await page.locator('#refresh-history').click();await page.locator('#history-list').getByText('topup outcome · digicel',{exact:true}).first().waitFor();oldHistory.release();
 // Two in-flight old-profile responses are deliberately delivered after clear/new profile.
 const history=hold(page,'/api/web/history');await page.locator('#refresh-history').click();await history.ready;
 const profile=hold(page,'/api/web/profile');await page.locator('[data-tab=settings]').click();await page.locator('#phone').fill('70000000');await page.locator('#save-profile').click();await profile.ready;
 const other=await context.newPage();await join(other);assert.equal(await uid(other),original);await other.locator('[data-tab=settings]').click();await other.locator('#sign-out').click();await other.locator('#sign-in').waitFor({state:'visible'});await page.locator('#sign-in').waitFor({state:'visible'});assert.equal(await page.locator('#phone').inputValue(),'');assert.equal(await page.locator('#pin').inputValue(),'');
 await other.locator('#consent').check();await other.locator('#google-button').click();await other.locator('#workspace').waitFor({state:'visible'});await page.locator('#workspace').waitFor({state:'visible'});const replacement=await uid(page);assert.notEqual(replacement,original);
 history.release();profile.release();await page.unroute('**/api/web/history');await page.unroute('**/api/web/profile');await page.locator('#save-profile').waitFor({state:'attached'});await page.waitForFunction(()=>!document.getElementById('save-profile').disabled);
 assert.equal(await uid(page),replacement);assert.equal(await page.locator('#phone').inputValue(),'');assert(!await page.locator('#history-list').textContent().then(x=>x.includes('topup outcome')));await hidden(page,'#phone-handoff');
 assert.deepEqual(errors,[]);assert(!bodies.join('').includes('1234567890123'));await browser.close();console.log('PASS: QR decoded, no voucher upload, expiry/edit clearing, overlapping history, delayed old profile/history and cross-tab clearing');
})().catch(async e=>{console.error(e);if(page)await page.screenshot({path:'web-isolation-failure.png',fullPage:true,mask:[page.locator('#pin'),page.locator('#handoff-qr')]}).catch(()=>{});if(browser)await browser.close();process.exit(1);});
