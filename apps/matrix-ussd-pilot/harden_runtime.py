"""Serve approved public content directly in the gateway's own Nginx host.

Run as root with a reviewed source directory. No DNS, containers, other sites,
application data, administrator credentials or signed APK bytes are changed.
"""
import hashlib,http.client,json,os,pathlib,pwd,re,shutil,socket,ssl,subprocess,sys,time

ROOT=pathlib.Path('/opt/matrix-ussd-gateway')
PUBLIC=pathlib.Path('/var/www/matrix-ussd-public')
DOMAIN='ussd.matrixpng.net'
UNIT='matrix-ussd-gateway.service'
CERT='1bba66776a16d383f8b60913e8f4015fa858cddf496d99105e6ff803b55030ce'

def run(args,timeout=60):
    result=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    if result.returncode:raise RuntimeError(args[0]+': '+result.stderr[-1000:])
    return result.stdout

def main(source):
    os.umask(0o077)
    assert os.getuid()==0 and run(['hostname','-s']).strip()=='srv1380615'
    assert (ROOT/'managed-by-matrix-ussd').is_file()
    assert not PUBLIC.exists() or (PUBLIC/'managed-by-matrix-ussd').is_file(),'Public directory belongs to another application'
    source=source.resolve()
    config=pathlib.Path('/etc/nginx/sites-available')/DOMAIN
    old_config=config.read_text();assert old_config.startswith('# Managed exclusively by Matrix USSD Gateway')
    nginx_pid=run(['systemctl','show','nginx','-p','MainPID','--value']).strip()
    other_configs={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in pathlib.Path('/etc/nginx/sites-enabled').glob('*') if p.is_file() and p.name!=DOMAIN}
    print('Host load:',run(['uptime']).strip(),flush=True)
    print('Gateway state:',run(['systemctl','show',UNIT,'-p','ActiveState','-p','SubState','-p','NRestarts','-p','MemoryCurrent','-p','CPUUsageNSec']).strip(),flush=True)
    # Measure the old request path without blocking recovery on a slow route.
    for route in ('/healthz','/privacy','/'):
        result=subprocess.run(['curl','-sS','-o','/dev/null','--max-time','8','-w','%{http_code} %{time_total}', 'http://127.0.0.1:18080'+route],capture_output=True,text=True)
        print('Before',route,result.stdout.strip(),flush=True)
    print(run(['journalctl','-u',UNIT,'--no-pager','-n','8']),flush=True)
    # Production data is read only. The APKs were signature-checked by publication.
    data=ROOT/'data'
    releases=[]
    for manifest in (data/'releases').glob('*.apk.json'):
        item=json.loads(manifest.read_text());name=item.get('file','')
        if not re.fullmatch(r'matrix-ussd-[0-9]+\.apk',name):continue
        file=data/'releases'/name
        if item.get('package')!='net.matrixpng.ussd' or item.get('certificateSha256')!=CERT:continue
        assert file.is_file() and not file.is_symlink()
        with file.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==item['sha256']
        assert file.stat().st_size==item['size']
        releases.append(item)
    releases=sorted(releases,key=lambda d:int(d['versionCode']),reverse=True)[:3]
    assert len(releases)==3 and len({item['versionCode'] for item in releases})==3
    stamp=time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())
    backup=ROOT/'backups'/('performance-'+stamp);backup.mkdir(parents=True,exist_ok=True)
    (backup/'nginx-before.conf').write_text(old_config)
    previous_backend=(ROOT/'current').resolve()
    previous_public=(PUBLIC/'current').resolve() if (PUBLIC/'current').is_symlink() else None
    PUBLIC.mkdir(exist_ok=True);PUBLIC.chmod(0o755)
    (PUBLIC/'managed-by-matrix-ussd').write_text('Matrix USSD public pages and verified downloads\n')
    static=PUBLIC/'releases'/stamp;static.mkdir(parents=True)
    for directory in (PUBLIC/'releases',static):directory.chmod(0o755)
    (static/'apks').mkdir();(static/'apks').chmod(0o755)
    for item in releases:
        destination=static/'apks'/item['file']
        shutil.copyfile(data/'releases'/item['file'],destination);destination.chmod(0o644)
    sys.path.insert(0,str(source))
    import server
    server.releases=lambda:[server.release_details(item) for item in releases]
    class Export(server.H):
        def __init__(self,path):self.path=path;self.output=None
        def view(self,title,body,status=200):
            assert status==200
            self.output=server.page(title,body,self.path)
        def send(self,status,body,kind='text/plain',extra=None):
            assert status==200
            self.output=body.encode() if isinstance(body,str) else body
    routes={'/':'index.html','/app':'app.html','/signin':'signin.html','/download':'download.html','/features':'features.html','/guide':'guide.html','/help':'help.html','/about':'about.html','/privacy':'privacy.html','/terms':'terms.html','/cookies':'cookies.html','/accessibility':'accessibility.html','/vouchers':'vouchers.html','/api/releases':'releases.json'}
    for route,filename in routes.items():
        exporter=Export(route);exporter.do_GET();assert exporter.output
        target=static/filename;target.write_bytes(exporter.output);target.chmod(0o644)
    # Stage backend files, with all credentials and data continuing at existing paths.
    account=pwd.getpwnam('matrixussd-gw')
    backend=ROOT/'releases'/('performance-'+stamp);backend.mkdir()
    backend.chmod(0o750);os.chown(backend,0,account.pw_gid)
    for name in ('server.py','web_ui.py','web_companion.py','web_app_ui.py','device_access.py','test_gateway.py'):
        shutil.copyfile(source/name,backend/name);(backend/name).chmod(0o640);os.chown(backend/name,0,account.pw_gid)
    (backend/'.env').symlink_to(ROOT/'runtime.env')
    shutil.copytree(source/'assets',static/'app-assets')
    for directory,_,files in os.walk(static/'app-assets'):
        pathlib.Path(directory).chmod(0o755)
        for name in files:(pathlib.Path(directory)/name).chmod(0o644)
    # Static assets bypass Python; the backend keeps a copy for development only.
    shutil.copytree(source/'assets',backend/'assets')
    for directory,_,files in os.walk(backend/'assets'):
        pathlib.Path(directory).chmod(0o750);os.chown(directory,0,account.pw_gid)
        for name in files:
            file=pathlib.Path(directory)/name;file.chmod(0o640);os.chown(file,0,account.pw_gid)

    common='''  add_header Strict-Transport-Security "max-age=2592000" always;
  add_header X-Content-Type-Options "nosniff" always;
  add_header Referrer-Policy "strict-origin-when-cross-origin" always;
'''
    basic="default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    interactive="default-src 'none'; script-src 'self' https://accounts.google.com/gsi/client https://www.gstatic.com/firebasejs/ 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style; connect-src 'self' https://accounts.google.com/gsi/ https://identitytoolkit.googleapis.com https://securetoken.googleapis.com https://mxussd.firebaseapp.com; frame-src https://accounts.google.com/gsi/ https://mxussd.firebaseapp.com; img-src 'self' blob: data: https://*.gstatic.com; worker-src 'self' blob:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    if not server.GOOGLE_AUTH_ENABLED:interactive="default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' blob: data:; worker-src 'self' blob:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    locations=[]
    for route,filename in routes.items():
        kind='application/json' if filename.endswith('.json') else 'text/html'
        policy=interactive if route in ('/','/app','/signin') else basic
        aliases=[route,route+'/'] if route in ('/download','/app','/signin') else [route]
        for location in aliases:
            locations.append(' location = '+location+' {\n  root '+str(PUBLIC/'current')+';\n  try_files /'+filename+' =404;\n  types {}\n  default_type '+kind+';\n'+common+'  add_header Cache-Control "public, max-age=30, must-revalidate" always;\n  add_header Cross-Origin-Opener-Policy "same-origin-allow-popups" always;\n  add_header Content-Security-Policy "'+policy+'" always;\n }\n')
    locations.append(' location ^~ /app-assets/ {\n  root '+str(PUBLIC/'current')+';\n  try_files $uri =404;\n'+common+'  add_header Cache-Control "public, max-age=300, must-revalidate" always;\n  add_header Content-Security-Policy "'+interactive+'" always;\n }\n')
    for item in releases:
        locations.append(' location = /download/'+item['file']+' {\n  root '+str(PUBLIC/'current')+';\n  try_files /apks/'+item['file']+' =404;\n  types {}\n  default_type application/vnd.android.package-archive;\n'+common+'  add_header Cache-Control "public, max-age=31536000, immutable" always;\n  add_header Content-Disposition \'attachment; filename="'+item['file']+'"\' always;\n }\n')
    template='''# Managed exclusively by Matrix USSD Gateway
server {
 listen 80; listen [::]:80;
 server_name ussd.matrixpng.net;
 return 308 https://ussd.matrixpng.net$request_uri;
}
server {
 listen 443 ssl; listen [::]:443 ssl;
 server_name ussd.matrixpng.net;
 ssl_certificate /etc/letsencrypt/live/ussd.matrixpng.net/fullchain.pem;
 ssl_certificate_key /etc/letsencrypt/live/ussd.matrixpng.net/privkey.pem;
 ssl_protocols TLSv1.2 TLSv1.3;
 add_header Strict-Transport-Security "max-age=2592000" always;
 charset utf-8;
 error_log /var/log/nginx/matrix-ussd-error.log warn;
 sendfile on;
 client_max_body_size 32k;
'''+''.join(locations)+''' location / {
  proxy_pass http://127.0.0.1:18080;
  proxy_set_header Host $host;
  proxy_set_header X-Real-IP $remote_addr;
  proxy_set_header X-Forwarded-Proto https;
  proxy_connect_timeout 5s;
  proxy_read_timeout 35s;
 }
}
'''
    def switch(path,target):
        temporary=path.with_name(path.name+'-next');temporary.unlink(missing_ok=True);temporary.symlink_to(target);temporary.replace(path)
    try:
        switch(PUBLIC/'current',static)
        config.write_text(template);config.chmod(0o644)
        run(['nginx','-t']);run(['systemctl','reload','nginx'],120)
        # Static pages become available before restarting only the small private API.
        for route in ('/','/download','/privacy','/api/releases'):
            for attempt in range(20):
                headers=run(['curl','-fsS','-D','-','-o','/dev/null','--max-time','10','--resolve',DOMAIN+':443:127.0.0.1','https://'+DOMAIN+route])
                if 'cache-control: public' in headers.lower():break
                if attempt==19:raise RuntimeError('New static routing did not become active: '+route)
                time.sleep(0.5)
            print('PASS: static delivery active',route,flush=True)
        switch(ROOT/'current',backend)
        run(['systemctl','restart',UNIT],120)
        for attempt in range(90):
            try:
                result=run(['curl','-fsS','--max-time','3','http://127.0.0.1:18080/healthz'],5)
                if json.loads(result).get('status')=='ok':break
            except Exception:pass
            if attempt==89:raise RuntimeError('Private gateway API did not become ready')
            time.sleep(1)
        assert run(['systemctl','show','nginx','-p','MainPID','--value']).strip()==nginx_pid
        assert all(pathlib.Path(p).is_file() and hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()==h for p,h in other_configs.items()),'Unrelated Nginx configuration changed'
        # Confirm real TLS and the existing admin session flow without printing secrets.
        class Origin(http.client.HTTPSConnection):
            def connect(self):self.sock=self._context.wrap_socket(socket.create_connection(('127.0.0.1',443),timeout=15),server_hostname=self.host)
        def request(method,path,body=None,headers=None):
            connection=Origin(DOMAIN,timeout=15,context=ssl.create_default_context())
            try:
                connection.request(method,path,body,headers or {});r=connection.getresponse();return r.status,dict(r.getheaders()),r.read()
            finally:connection.close()
        import urllib.parse
        env=dict(line.split('=',1) for line in (ROOT/'runtime.env').read_text().splitlines() if '=' in line)
        status,headers,_=request('POST','/login',urllib.parse.urlencode({'password':env['ADMIN_PASSWORD']}),{'Origin':'https://'+DOMAIN,'Content-Type':'application/x-www-form-urlencoded'})
        assert status==303 and 'Secure; HttpOnly' in headers['Set-Cookie']
        admin={'Cookie':headers['Set-Cookie'].split(';')[0],'Origin':'https://'+DOMAIN}
        assert request('GET','/admin',headers=admin)[0]==200
        assert request('POST','/logout','',admin)[0]==303
        assert request('GET','/api/device')[0]==401
        for iteration in range(3):
            for route in ('/','/download','/privacy','/api/releases','/healthz'):
                print('Checking response',iteration,route,flush=True)
                measurement=run(['curl','-fsS','-o','/dev/null','--max-time','10','--resolve',DOMAIN+':443:127.0.0.1','-w','%{http_code} %{time_total}','https://'+DOMAIN+route]).strip()
                print('PASS response',iteration,route,measurement,flush=True)
    except Exception:
        error_log=pathlib.Path('/var/log/nginx/matrix-ussd-error.log')
        if error_log.is_file():print(error_log.read_text()[-4000:],flush=True)
        config.write_text(old_config)
        if previous_public:switch(PUBLIC/'current',previous_public)
        switch(ROOT/'current',previous_backend)
        subprocess.run(['nginx','-t'],capture_output=True)
        subprocess.run(['systemctl','reload','nginx'],capture_output=True,timeout=120)
        subprocess.run(['systemctl','restart',UNIT],capture_output=True,timeout=120)
        raise
    receipt=dict(origin='https://'+DOMAIN,publicDelivery='nginx static files',api='isolated Python service',releaseHashes='verified once before publication; cached by file fingerprint in API',otherNginxPreserved=True,nginxMasterPreserved=True,containersModified=False,dnsChanged=False,versions=[item['version'] for item in releases])
    (ROOT/'performance-receipt.json').write_text(json.dumps(receipt,indent=2))
    print('PASS: public pages and APKs bypass Python; admin/API accepted; other applications preserved',flush=True)
    print(json.dumps(receipt),flush=True)

if __name__=='__main__':main(pathlib.Path(sys.argv[1]))

