"""Isolated systemd deployment. Run as root on srv1380615; Docker is not used.

Arguments: reviewed source directory, directory containing the three verified APKs.
Cloudflare credentials stay on the VPS; no secret values are printed.
"""
import datetime,hashlib,http.client,ipaddress,json,os,pathlib,pwd,re,secrets,shutil,socket,ssl,subprocess,sys,time,urllib.parse,urllib.request

HOST="76.13.190.157"; DOMAIN="ussd.matrixpng.net"; ORIGIN="https://"+DOMAIN
ROOT=pathlib.Path("/opt/matrix-ussd-gateway")
UNIT="matrix-ussd-gateway.service"
SERVICE_USER="matrixussd-gw"
def run(args,timeout=30):
    p=subprocess.run(args,text=True,capture_output=True,timeout=timeout)
    if p.returncode: raise RuntimeError(args[0]+" failed: "+p.stderr[-1000:])
    return p.stdout
def environment(path):
    return dict(line.split("=",1) for line in path.read_text().splitlines() if line and not line.startswith("#") and "=" in line)
def main(source,apks):
    os.umask(0o077)
    assert os.getuid()==0 and run(["hostname","-s"]).strip()=="srv1380615"
    source=source.resolve();apks=apks.resolve()
    # The independent system service does not call Docker or alter any container.
    nginx_pid=run(["systemctl","show","nginx","-p","MainPID","--value"]).strip()
    assert nginx_pid not in ("","0")
    marker_path=ROOT/"managed-by-matrix-ussd"
    assert not ROOT.exists() or marker_path.is_file(),"Existing directory is not managed by this deployer"
    assert not (pathlib.Path("/etc/systemd/system")/UNIT).exists() or marker_path.is_file(),"Existing service unit is not managed by this deployer"
    if not marker_path.exists():
        check=socket.socket();check.settimeout(2)
        assert check.connect_ex(("127.0.0.1",18080))!=0,"The isolated gateway port is already occupied"
        check.close()
    assert shutil.which("certbot"),"Existing certificate tooling is unavailable"
    def source_hash(directory):
        return hashlib.sha256(b"".join((directory/name).read_bytes() for name in ("server.py","web_ui.py") if (directory/name).is_file())).hexdigest()
    old_source_hash=source_hash(ROOT/"current") if (ROOT/"current/server.py").is_file() else None
    old_runtime_text=(ROOT/"runtime.env").read_text() if (ROOT/"runtime.env").is_file() else None
    def local_health():
        connection=http.client.HTTPConnection("127.0.0.1",18080,timeout=5)
        try:
            connection.request("GET","/healthz");response=connection.getresponse()
            return response.status==200 and json.loads(response.read()).get("status")=="ok"
        except Exception:return False
        finally:connection.close()
    already_healthy=local_health()

    credential=pathlib.Path("/root/.cloudflare.ini")
    token=next(line.split("=",1)[1].strip().strip("\"'") for line in credential.read_text().splitlines() if "=" in line and line.split("=",1)[0].strip()=="dns_cloudflare_api_token")
    def api(path,method="GET",body=None):
        req=urllib.request.Request("https://api.cloudflare.com/client/v4"+path,method=method,data=None if body is None else json.dumps(body).encode(),headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=25) as r: data=json.load(r)
        assert data.get("success"),"Cloudflare rejected this operation"
        return data["result"]
    zones=api("/zones?name=matrixpng.net");assert len(zones)==1
    zone=zones[0]["id"]
    def public_dns(name,kind):
        for endpoint in ("https://cloudflare-dns.com/dns-query?", "https://dns.google/resolve?"):
            try:
                query=urllib.request.Request(endpoint+urllib.parse.urlencode({"name":name,"type":kind}),headers={"Accept":"application/dns-json"})
                with urllib.request.urlopen(query,timeout=10) as response: answer=json.load(response)
                if answer.get("Status")==0 and answer.get("Answer"):return answer["Answer"]
            except Exception:pass
        return []
    public_ns={r["data"].lower().rstrip(".") for r in public_dns("matrixpng.net","NS") if r.get("type")==2}
    expected_ns={value.lower().rstrip(".") for value in zones[0].get("name_servers",[])}
    assert public_ns and public_ns==expected_ns,"Public DNS delegation differs from the authorised Cloudflare zone"
    records=api("/zones/"+zone+"/dns_records?per_page=500")
    targets=[r for r in records if r["name"]==DOMAIN and r["type"] in ("A","AAAA","CNAME")]
    assert not targets or (len(targets)==1 and targets[0]["type"] in ("A","CNAME")),"Inspect conflicting records for the USSD subdomain before changing them"
    assert all((source/name).is_file() for name in ("server.py","web_ui.py","test_gateway.py"))
    manifests=[]
    for p in apks.glob("*.apk.json"):
        item=json.loads(p.read_text());file=apks/item["file"]
        assert item["package"]=="net.matrixpng.ussd" and file.parent==apks and file.is_file() and not file.is_symlink()
        assert hashlib.file_digest(open(file,"rb"),"sha256").hexdigest()==item["sha256"]
        manifests.append(item)
    assert len(manifests)>=3 and len({m["versionCode"] for m in manifests})>=3
    manifests=sorted(manifests,key=lambda m:int(m["versionCode"]),reverse=True)[:3]
    certificates={m["certificateSha256"] for m in manifests};assert len(certificates)==1
    certificate=certificates.pop();assert len(certificate)==64
    run([sys.executable,str(source/"test_gateway.py")])
    try:
        account=pwd.getpwnam(SERVICE_USER)
        assert marker_path.is_file(),"Existing service account belongs to another deployment"
    except KeyError:
        run(["useradd","--system","--user-group","--home-dir","/nonexistent","--no-create-home","--shell","/usr/sbin/nologin",SERVICE_USER])
        account=pwd.getpwnam(SERVICE_USER)
    print("PASS: existing Nginx, Cloudflare zone, Python source and signed release receipts",flush=True)
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ROOT.mkdir(exist_ok=True);ROOT.chmod(0o750);os.chown(ROOT,0,account.pw_gid)
    marker_path.write_text("Matrix USSD Gateway\n")
    backup=ROOT/"backups"/stamp;backup.mkdir(parents=True)
    (backup/"dns-before.json").write_text(json.dumps(records,indent=2))
    (backup/"nginx-master-before.txt").write_text(nginx_pid+"\n")
    configs={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in pathlib.Path("/etc/nginx/sites-enabled").glob("*") if p.is_file() and p.name!=DOMAIN}
    (backup/"nginx-before-hashes.json").write_text(json.dumps(configs,indent=2))
    data=ROOT/"data";data.mkdir(exist_ok=True);os.chown(data,account.pw_uid,account.pw_gid);data.chmod(0o700)
    releases=data/"releases";releases.mkdir(exist_ok=True);os.chown(releases,account.pw_uid,account.pw_gid)
    for item in manifests:
        existing=releases/item["file"]
        assert not existing.exists() or hashlib.file_digest(open(existing,"rb"),"sha256").hexdigest()==item["sha256"],"Published versionCode already has a different APK"
        for filename in (item["file"],item["file"]+".json"):
            shutil.copy2(apks/filename,releases/filename);os.chown(releases/filename,account.pw_uid,account.pw_gid)
    release=ROOT/"releases"/stamp;release.mkdir(parents=True)
    for directory in (ROOT/"releases",release):directory.chmod(0o750);os.chown(directory,0,account.pw_gid)
    for name in ("server.py","web_ui.py","test_gateway.py"):
        shutil.copy2(source/name,release/name);(release/name).chmod(0o640);os.chown(release/name,0,account.pw_gid)
    envpath=ROOT/"runtime.env"
    oldenv=environment(envpath) if envpath.exists() else {}
    assert not oldenv.get("RELEASE_CERTIFICATE_SHA256") or oldenv["RELEASE_CERTIFICATE_SHA256"]==certificate,"Signing identity changed unexpectedly"
    password=oldenv.get("ADMIN_PASSWORD") or secrets.token_urlsafe(40)
    envpath.write_text("PUBLIC_ORIGIN="+ORIGIN+"\nADMIN_PASSWORD="+password+"\nRELEASE_CERTIFICATE_SHA256="+certificate+"\nDATA_DIR="+str(data)+"\nBIND_HOST=127.0.0.1\nPORT=18080\n")
    envpath.chmod(0o600);(release/".env").symlink_to(envpath)
    current=ROOT/"current"
    previous_release=current.resolve() if current.is_symlink() else None
    temporary=ROOT/"next";temporary.unlink(missing_ok=True);temporary.symlink_to(release);temporary.replace(current)
    unit_path=pathlib.Path("/etc/systemd/system")/UNIT
    assert not unit_path.exists() or marker_path.is_file()
    unit_path.write_text("""[Unit]
Description=Matrix USSD Gateway isolated web service
After=network.target
[Service]
Type=simple
User=matrixussd-gw
Group=matrixussd-gw
WorkingDirectory=/opt/matrix-ussd-gateway/current
EnvironmentFile=/opt/matrix-ussd-gateway/runtime.env
ExecStart=/usr/bin/python3 /opt/matrix-ussd-gateway/current/server.py
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
CapabilityBoundingSet=
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
ReadWritePaths=/opt/matrix-ussd-gateway/data
CPUQuota=25%
MemoryMax=128M
TasksMax=64
[Install]
WantedBy=multi-user.target
""")
    unit_path.chmod(0o644)
    run(["systemctl","--no-reload","enable",UNIT],120)
    if not (already_healthy and old_source_hash==source_hash(source) and old_runtime_text==envpath.read_text()):
        run(["systemctl","restart",UNIT],120)
    for attempt in range(180):
        if local_health():break
        if attempt==179:raise RuntimeError("Dedicated gateway did not become ready")
        time.sleep(1)
    print("PASS: isolated backend readiness",flush=True)
    certificate_path=pathlib.Path("/etc/letsencrypt/live")/DOMAIN/"fullchain.pem"
    certificate_fresh=certificate_path.is_file() and subprocess.run(["openssl","x509","-checkend","2592000","-noout","-in",str(certificate_path)],capture_output=True,timeout=30).returncode==0
    if not certificate_fresh:
        run(["certbot","certonly","--non-interactive","--dns-cloudflare","--dns-cloudflare-credentials",str(credential),"--dns-cloudflare-propagation-seconds","60","--cert-name",DOMAIN,"-d",DOMAIN,"--keep-until-expiring"],240)
    config=pathlib.Path("/etc/nginx/sites-available")/DOMAIN
    enabled=pathlib.Path("/etc/nginx/sites-enabled")/DOMAIN
    marker="# Managed exclusively by Matrix USSD Gateway\n"
    old=config.read_text() if config.exists() else None
    assert old is None or old.startswith(marker),"Existing virtual host is not managed by this deployer"
    assert not enabled.exists() or enabled.resolve()==config
    if old is not None:(backup/"nginx-ussd-before.conf").write_text(old)
    template=marker+'''server {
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
 client_max_body_size 32k;
 location / {
  proxy_pass http://127.0.0.1:18080;
  proxy_set_header Host $host;
  proxy_set_header X-Real-IP $remote_addr;
  proxy_set_header X-Forwarded-Proto https;
  proxy_connect_timeout 5s;
  proxy_read_timeout 20s;
 }
}
'''
    newly_enabled=not enabled.exists()
    changed=None
    try:
        config.write_text(template);config.chmod(0o644)
        if newly_enabled:enabled.symlink_to(config)
        run(["nginx","-t"]);run(["systemctl","reload","nginx"],120)
        for attempt in range(15):
            try:
                run(["curl","-fsS","--max-time","6","--resolve",DOMAIN+":443:127.0.0.1",ORIGIN+"/healthz"]);break
            except Exception:
                if attempt==14:raise
                time.sleep(1)
        class OriginConnection(http.client.HTTPSConnection):
            def connect(self):
                self.sock=self._context.wrap_socket(socket.create_connection(("127.0.0.1",443),timeout=10),server_hostname=self.host)
        def origin_request(method,path,body=None,headers=None):
            c=OriginConnection(DOMAIN,timeout=10,context=ssl.create_default_context())
            try:
                c.request(method,path,body,headers or {})
                r=c.getresponse();return r.status,dict(r.getheaders()),r.read()
            finally:c.close()
        assert origin_request("GET","/healthz")[0]==200
        assert origin_request("GET","/api/device")[0]==401
        code,headers,_=origin_request("POST","/login",urllib.parse.urlencode({"password":password}),{"Origin":ORIGIN,"Content-Type":"application/x-www-form-urlencoded"})
        assert code==303 and "Secure; HttpOnly" in headers["Set-Cookie"]
        admin={"Cookie":headers["Set-Cookie"].split(";")[0],"Origin":ORIGIN}
        code,_,body=origin_request("POST","/admin/devices",urllib.parse.urlencode({"name":"Deployment self-test "+stamp}),admin)
        assert code==200
        testtoken=re.search(rb"<code>([A-Za-z0-9_-]+)</code>",body)[1].decode()
        device_headers={"Authorization":"Bearer "+testtoken,"Content-Type":"application/json"}
        code,_,body=origin_request("GET","/api/device",headers=device_headers);assert code==200
        did=json.loads(body)["id"]
        sample=json.dumps({"id":"deployment-"+stamp,"command":"*120#","status":"received","response":"Deployment API self-test. No SIM request was sent."})
        assert origin_request("POST","/api/results",sample,device_headers)[0]==200
        assert origin_request("POST","/api/results",sample,device_headers)[0]==200
        assert origin_request("POST","/admin/revoke",urllib.parse.urlencode({"id":did}),admin)[0]==303
        assert origin_request("GET","/api/device",headers=device_headers)[0]==401
        assert origin_request("POST","/logout","",admin)[0]==303
        code,_,body=origin_request("GET","/api/releases");assert code==200
        published=json.loads(body)["releases"];assert len(published)==3
        for item in published:
            code,_,content=origin_request("GET","/download/"+item["file"])
            assert code==200 and hashlib.sha256(content).hexdigest()==item["sha256"]
        print("PASS: origin HTTPS, admin login/logout, device enrollment/revocation, authenticated and rejected uploads, three APK downloads and checksums",flush=True)
        try: proxy=api("/zones/"+zone+"/settings/ssl").get("value") in ("full","strict")
        except Exception:proxy=False
        payload=dict(type="A",name=DOMAIN,content=HOST,ttl=300,proxied=proxy)
        if targets:
            changed=api("/zones/"+zone+"/dns_records/"+targets[0]["id"],"PATCH",payload)
        else:changed=api("/zones/"+zone+"/dns_records","POST",payload)
        after=api("/zones/"+zone+"/dns_records?per_page=500")
        fields=("id","type","name","content","ttl","proxied","priority")
        def others(rows):return sorted(json.dumps({k:r.get(k) for k in fields},sort_keys=True) for r in rows if r["name"]!=DOMAIN)
        assert others(records)==others(after),"Unrelated DNS changed concurrently"
        assert all(pathlib.Path(p).is_file() and hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()==digest for p,digest in configs.items()),"Unrelated Nginx virtual host changed"
        assert run(["systemctl","show","nginx","-p","MainPID","--value"]).strip()==nginx_pid,"Nginx master changed unexpectedly"
        for attempt in range(96):
            try:
                addresses=[r["data"] for r in public_dns(DOMAIN,"A") if r.get("type")==1]
                assert addresses,"New public A record has not propagated"
                address=str(ipaddress.IPv4Address(addresses[0]))
                resolve=DOMAIN+":443:"+address
                health=json.loads(run(["curl","-fsS","--max-time","10","--resolve",resolve,ORIGIN+"/healthz"]))
                public=json.loads(run(["curl","-fsS","--max-time","10","--resolve",resolve,ORIGIN+"/api/releases"]))
                assert health.get("status")=="ok" and len(public.get("releases",[]))==3
                assert {item["sha256"] for item in public["releases"]}=={item["sha256"] for item in manifests}
                break
            except Exception:
                if attempt==95:raise
                time.sleep(5)
        print("PASS: public HTTPS and three release metadata records",flush=True)
    except Exception:
        if changed:
            if targets:api("/zones/"+zone+"/dns_records/"+targets[0]["id"],"PATCH",{k:targets[0][k] for k in ("type","name","content","ttl","proxied")})
            else:api("/zones/"+zone+"/dns_records/"+changed["id"],"DELETE")
        if newly_enabled:enabled.unlink(missing_ok=True)
        if old is None:config.unlink(missing_ok=True)
        else:config.write_text(old)
        if subprocess.run(["nginx","-t"],capture_output=True).returncode==0:subprocess.run(["systemctl","reload","nginx"],capture_output=True)
        raise
    hook=pathlib.Path("/etc/letsencrypt/renewal-hooks/deploy/matrix-ussd-nginx-reload.sh")
    hook.parent.mkdir(parents=True,exist_ok=True)
    hook.write_text('#!/bin/sh\nset -eu\nif [ "${RENEWED_LINEAGE:-}" = /etc/letsencrypt/live/ussd.matrixpng.net ]; then /usr/sbin/nginx -t && /usr/bin/systemctl reload nginx; fi\n')
    hook.chmod(0o755)
    receipt=dict(timestamp=stamp,origin=ORIGIN,admin=ORIGIN+"/admin",versions=sorted([m["version"] for m in manifests]),existingContainersModified=False,nginxMasterPreserved=True,unrelatedDNSPreserved=True,unrelatedNginxPreserved=True,physicalSIMValidation="pending")
    (ROOT/"deployment-receipt.json").write_text(json.dumps(receipt,indent=2))
    (ROOT/"administrator-access.txt").write_text("Matrix USSD Gateway administrator\n"+ORIGIN+"/admin\nPassword: "+password+"\n")
    print(json.dumps(receipt),flush=True)

if __name__=="__main__": main(pathlib.Path(sys.argv[1]),pathlib.Path(sys.argv[2]))
