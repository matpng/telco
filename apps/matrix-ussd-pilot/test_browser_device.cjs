const {chromium}=require('playwright'),assert=require('node:assert/strict');let page,browser;
(async()=>{
 browser=await chromium.launch({headless:true,...(process.env.MXUSSD_CHROMIUM?{executablePath:process.env.MXUSSD_CHROMIUM}:{})});const context=await browser.newContext({viewport:{width:390,height:844},colorScheme:'dark'});page=await context.newPage();const requests=[],errors=[];page.on('request',r=>requests.push(r.url()));page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://localhost:8767/app');await page.locator('#consent').check();await page.getByRole('button',{name:'Continue',exact:true}).click();await page.locator('#workspace').waitFor({state:'visible'});
 assert.match(await page.locator('#account-name').textContent(),/^App user /);
 await page.getByRole('button',{name:'Top up',exact:true}).click();await page.locator('#upload').setInputFiles('web/test-voucher.png');await page.waitForFunction(()=>document.getElementById('pin').value==='1234567890123',null,{timeout:90000});assert.equal(await page.locator('#topup').isEnabled(),true);
 await page.screenshot({path:'web-device-acceptance.png',fullPage:true,mask:[page.locator('#pin')]});await page.locator('#pin').fill('123');assert.equal(await page.locator('#topup').isEnabled(),false);
 await page.waitForFunction(()=>Object.keys(localStorage).filter(x=>x.startsWith('mx-events:')).every(x=>JSON.parse(localStorage.getItem(x)).length===0),null,{timeout:15000});
 await page.getByRole('button',{name:'History',exact:true}).click();await page.locator('#history-list').getByText('scan result').waitFor({timeout:15000});
 await page.getByRole('button',{name:'Settings',exact:true}).click();await page.locator('#phone').fill('70000000');await page.locator('#save-profile').click();await page.getByText('Mobile number saved.',{exact:false}).waitFor();
 await page.locator('#sign-out').click();await page.locator('#sign-in').waitFor({state:'visible'});assert.equal(await page.locator('#pin').inputValue(),'');assert.equal(requests.filter(x=>/accounts\.google\.com|gstatic\.com|googleapis\.com|firebaseapp\.com/.test(x)).length,0);assert.deepEqual(errors,[]);
 await browser.close();console.log('PASS: no Google requests or login, mobile dark web app, real local OCR, history, profile and local clearing');
})().catch(async e=>{console.error(e);if(page){console.error('SCAN',await page.locator('#scan-progress').textContent().catch(()=>''));await page.screenshot({path:'web-device-failure.png',fullPage:true}).catch(()=>{});}if(browser)await browser.close();process.exit(1)});
