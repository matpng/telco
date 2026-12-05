"""Browser acceptance against an isolated server and genuine signed release fixtures."""
import contextlib, http.client, json, os, pathlib, shutil, tempfile, threading, ssl, subprocess
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright
import server as gateway

def main(releases):
    output=pathlib.Path('ui-acceptance');output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        gateway.DATA=pathlib.Path(temp);(gateway.DATA/'releases').mkdir()
        for source in pathlib.Path(releases).glob('*'):
            if source.suffix in ('.apk','.json'):shutil.copy2(source,gateway.DATA/'releases'/source.name)
        gateway.CERTIFICATE='1bba66776a16d383f8b60913e8f4015fa858cddf496d99105e6ff803b55030ce'
        gateway.PASSWORD='isolated-browser-acceptance-password'
        http=gateway.ThreadingHTTPServer(('127.0.0.1',0),gateway.H)
        certificate=pathlib.Path(temp)/'localhost.crt';key=pathlib.Path(temp)/'localhost.key'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(certificate),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(certificate,key);http.socket=tls.wrap_socket(http.socket,server_side=True)
        origin='https://127.0.0.1:'+str(http.server_port);gateway.ORIGIN=origin
        threading.Thread(target=http.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,**({'executable_path':os.environ['BROWSER_BIN']} if os.getenv('BROWSER_BIN') else {}))
                context=browser.new_context(ignore_https_errors=True) # Isolated localhost test certificate only.
                page=context.new_page()
                failures=[]
                page.on('pageerror',lambda error:failures.append(str(error)))
                routes=['/','/download','/features','/guide','/help','/privacy','/terms','/cookies','/accessibility','/about','/admin','/vouchers']
                for width in (320,390,768,1440):
                    page.set_viewport_size({'width':width,'height':900})
                    for route in routes:
                        response=page.goto(origin+route)
                        assert response.status==200,(width,route,response.status)
                        assert page.locator('h1').count()==1,(width,route,'heading')
                        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),(width,route,'overflow',page.locator('body *').evaluate_all('(els)=>els.filter(e=>e.getBoundingClientRect().right>innerWidth+1).map(e=>({tag:e.tagName,cls:e.className,right:e.getBoundingClientRect().right})).slice(0,12)'))
                    print('PASS: all public routes, width',width)
                page.set_viewport_size({'width':390,'height':844});page.goto(origin+'/')
                page.locator('.mobile-menu summary').click();page.locator('.mobile-links').get_by_role('link',name='Downloads').click()
                assert page.locator('.release-card').count()==3
                page.screenshot(path=str(output/'downloads-mobile.png'),full_page=True)
                page.emulate_media(color_scheme='dark',reduced_motion='reduce');page.goto(origin+'/privacy')
                assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
                page.screenshot(path=str(output/'privacy-dark-mobile.png'),full_page=True)
                page.emulate_media(color_scheme='light');page.set_viewport_size({'width':1440,'height':1000});page.goto(origin+'/')
                page.screenshot(path=str(output/'home-desktop.png'),full_page=True)
                # Exercise actual administrator form and mobile cards, never a production account.
                page.goto(origin+'/admin');page.get_by_label('Administrator password').fill(gateway.PASSWORD)
                page.get_by_role('button',name='Sign in').click();page.wait_for_url(origin+'/admin')
                assert page.get_by_role('heading',name='Gateway administration',exact=True).is_visible()
                page.get_by_label('Device name').fill('Responsive acceptance fixture')
                page.get_by_role('button',name='Create device token').click()
                assert page.locator('code').inner_text()
                page.get_by_role('link',name='Back to administration').click()
                with gateway.db() as connection:
                    connection.execute('INSERT INTO results VALUES(?,?,?,?,?,?)',('responsive-fixture','fixture-device','*120#','received','Responsive acceptance fixture. No SIM request.',0))
                page.reload();page.set_viewport_size({'width':320,'height':844})
                page.screenshot(path=str(output/'admin-mobile.png'),full_page=True)
                assert not page.evaluate('document.documentElement.scrollWidth>innerWidth'),page.locator('body *').evaluate_all('(els)=>els.filter(e=>e.getBoundingClientRect().right>innerWidth+1).map(e=>({tag:e.tagName,cls:e.className,right:e.getBoundingClientRect().right})).slice(0,12)')
                assert page.locator('.results td.response').inner_text().startswith('Responsive acceptance fixture')
                page.screenshot(path=str(output/'admin-mobile.png'),full_page=True)
                page.get_by_role('button',name='Sign out').click()
                page.goto(origin+'/admin');assert page.get_by_role('heading',name='Administrator login').is_visible()
                assert not failures,failures
                browser.close()
                print('PASS: mobile navigation, genuine release cards, dark mode, admin forms, mobile results and logout')
        finally:http.shutdown();http.server_close()

if __name__=='__main__':
    import sys
    main(sys.argv[1])
