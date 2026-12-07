"""Loopback-only browser test host; never imported or deployed by the service."""
import os
if os.getenv('MXUSSD_UI_FIXTURE')!='1':raise SystemExit('Isolated UI test opt-in required')
import json,pathlib,subprocess,tempfile,time
from unittest.mock import patch
from google.auth import crypt,jwt
import server
directory=tempfile.TemporaryDirectory();root=pathlib.Path(directory.name)
key=root/'key';cert=root/'cert'
subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=ui-test'],check=True,capture_output=True)
signer=crypt.RSASigner.from_string(key.read_bytes(),key_id='ui-test')
class Reply:status=200;data=json.dumps({'ui-test':cert.read_text()}).encode()
transport=patch('google.auth.transport.requests.Request',return_value=lambda *a,**k:Reply());transport.start()
server.DATA=root/'data';server.DATA.mkdir();(server.DATA/'releases').mkdir()
server.GOOGLE_AUTH_ENABLED=os.getenv('MXUSSD_UI_MODE')!='device';server.PASSWORD='isolated-ui-test-password-only';server.GOOGLE_CLIENT_ID='ui-test.apps.googleusercontent.com';server.ORIGIN='http://localhost:8767'
class Fixture(server.H):
 def do_POST(self):
  if self.path=='/fixture/token':
   d=json.loads(self.rfile.read(int(self.headers['Content-Length'])));now=int(time.time())
   value={'iss':'https://accounts.google.com','aud':server.GOOGLE_CLIENT_ID,'sub':'ui-test-user','email':'ui@example.invalid','email_verified':True,'name':'UI acceptance','iat':now,'exp':now+300,'nonce':d['nonce']}
   return self.send(200,json.dumps({'token':jwt.encode(signer,value).decode()}),'application/json')
  return super().do_POST()
server.ThreadingHTTPServer(('127.0.0.1',8767),Fixture).serve_forever()
