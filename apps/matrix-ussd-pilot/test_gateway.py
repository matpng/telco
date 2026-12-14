"""HTTP integration checks run against a temporary server and database."""
import http.client, importlib.util, json, re, tempfile, threading, unittest
from unittest.mock import patch
from pathlib import Path
from urllib.parse import urlencode

spec=importlib.util.spec_from_file_location("gateway",Path(__file__).with_name("server.py"))
gateway=importlib.util.module_from_spec(spec);spec.loader.exec_module(gateway)

class GatewayHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory=tempfile.TemporaryDirectory()
        gateway.DATA=Path(cls.directory.name)
        (gateway.DATA/"releases").mkdir()
        gateway.PASSWORD="integration-password-not-a-live-credential"
        gateway.ORIGIN="https://ussd.matrixpng.net"
        cls.server=gateway.ThreadingHTTPServer(("127.0.0.1",0),gateway.H)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.directory.cleanup()
    def request(self,method,path,body=None,headers=None):
        c=http.client.HTTPConnection(*self.server.server_address,timeout=5)
        c.request(method,path,body,headers or {})
        r=c.getresponse();result=(r.status,dict(r.getheaders()),r.read().decode());c.close();return result
    def test_end_to_end_admin_enrollment_results_and_revocation(self):
        self.assertEqual(self.request("GET","/healthz")[0],200)
        self.assertEqual(self.request("HEAD","/healthz")[2],"")
        self.assertIn("Administrator sign-in",self.request("GET","/admin")[2])
        self.assertEqual(self.request("GET","/api/device")[0],401)
        self.assertEqual(self.request("POST","/api/results","{}")[0],401)
        password=urlencode({"password":gateway.PASSWORD})
        self.assertEqual(self.request("POST","/login",password,{"Origin":"https://other.invalid"})[0],403)
        status,headers,_=self.request("POST","/login",password,{"Origin":gateway.ORIGIN})
        self.assertEqual(status,303)
        self.assertIn("Secure; HttpOnly; SameSite=Strict",headers["Set-Cookie"])
        self.assertEqual(headers["Referrer-Policy"],"strict-origin-when-cross-origin")
        cookie=headers["Set-Cookie"].split(";")[0]
        admin={"Origin":gateway.ORIGIN,"Cookie":cookie}
        self.assertEqual(self.request("POST","/admin/devices",urlencode({"name":"Test device"}))[0],403)
        status,_,html=self.request("POST","/admin/devices",urlencode({"name":"Test device"}),admin)
        self.assertEqual(status,200)
        token=re.search(r"<code>([A-Za-z0-9_-]+)</code>",html)[1]
        authorization={"Authorization":"Bearer "+token,"Content-Type":"application/json"}
        status,_,device=self.request("GET","/api/device",headers=authorization)
        self.assertEqual(status,200);did=json.loads(device)["id"]
        with gateway.db() as c:
            self.assertNotEqual(c.execute("SELECT token_hash FROM devices WHERE id=?",(did,)).fetchone()[0],token)
        result={"id":"test-result","device":"spoofed-name","command":"*120#","status":"received","response":"Credit K 2.50 <script>alert(1)</script>"}
        self.assertEqual(self.request("POST","/api/results",json.dumps(result),authorization)[0],200)
        self.assertEqual(self.request("POST","/api/results",json.dumps(result),authorization)[0],200)
        with gateway.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM results WHERE id=?",(did+":test-result",)).fetchone()[0],1)
            self.assertTrue(c.execute("SELECT device FROM results WHERE id=?",(did+":test-result",)).fetchone()[0].startswith(did+":"))
        html=self.request("GET","/admin",headers=admin)[2]
        self.assertIn("&lt;script&gt;",html);self.assertNotIn(token,html)
        result["response"]="different"
        self.assertEqual(self.request("POST","/api/results",json.dumps(result),authorization)[0],409)
        for bad in [[],{"id":2},{**result,"command":"*123*purchase#"},{**result,"status":"invented"}]:
            self.assertEqual(self.request("POST","/api/results",json.dumps(bad),authorization)[0],400)
        self.assertEqual(self.request("POST","/admin/revoke",urlencode({"id":did}),admin)[0],303)
        self.assertEqual(self.request("GET","/api/device",headers=authorization)[0],401)
        self.assertEqual(self.request("POST","/api/results",json.dumps(result),authorization)[0],401)
        self.assertEqual(self.request("POST","/logout","",admin)[0],303)
        self.assertIn("Administrator sign-in",self.request("GET","/admin",headers=admin)[2])
    def test_release_hashing_is_cached_and_changes_are_rejected(self):
        old_certificate=gateway.CERTIFICATE
        gateway.CERTIFICATE="a"*64
        apk=gateway.DATA/"releases"/"cache-test.apk"
        manifest=gateway.DATA/"releases"/"cache-test.json"
        try:
            apk.write_bytes(b"isolated release verification fixture")
            manifest.write_text(json.dumps({"file":apk.name,"package":"net.matrixpng.ussd","certificateSha256":gateway.CERTIFICATE,"versionCode":99,"sha256":gateway.hashlib.sha256(apk.read_bytes()).hexdigest()}))
            with patch.object(gateway.hashlib,"file_digest",wraps=gateway.hashlib.file_digest) as hashing:
                self.assertEqual(len(gateway.releases()),1)
                self.assertEqual(len(gateway.releases()),1)
                self.assertEqual(hashing.call_count,1)
                apk.write_bytes(b"changed without updating approved receipt")
                self.assertEqual(gateway.releases(),[])
                self.assertEqual(hashing.call_count,2)
        finally:
            apk.unlink(missing_ok=True);manifest.unlink(missing_ok=True)
            gateway.CERTIFICATE=old_certificate

    def test_downloads_do_not_invent_releases(self):
        self.assertEqual(json.loads(self.request("GET","/api/releases")[2]),{"releases":[]})
        self.assertEqual(self.request("GET","/download/not-real.apk")[0],404)
        self.assertEqual(self.request("GET","/download/../../server.py")[0],404)
        for route in ["/","/download","/privacy","/terms","/cookies","/accessibility","/about","/features","/guide","/help","/vouchers"]:
            status,headers,_=self.request("GET",route)
            self.assertEqual(status,200);self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])

if __name__=="__main__": unittest.main()

