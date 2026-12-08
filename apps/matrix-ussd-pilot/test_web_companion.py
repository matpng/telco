"""HTTP identity, replay, lost-response and per-user scope checks."""
import json,uuid,time
from unittest.mock import patch
from test_gateway import GatewayHTTPTest,gateway

class WebCompanionTest(GatewayHTTPTest):
 def setUp(self):
  self.tokens={};self.patches=[patch.object(gateway,'GOOGLE_AUTH_ENABLED',True),patch.object(gateway,'GOOGLE_CLIENT_ID','123.apps.googleusercontent.com'),patch.object(gateway,'verify_google_token',side_effect=lambda token:self.tokens[token])]
  for p in self.patches:p.start()
  gateway.ACTIVITY_RATE.clear()
 def tearDown(self):
  for p in reversed(self.patches):p.stop()
 def boot(self,cookie=''):
  code,headers,body=self.request('GET','/api/web/session',headers={'Cookie':cookie});self.assertEqual(code,200,body)
  return json.loads(body),headers.get('Set-Cookie',cookie).split(';')[0]
 def sign(self,subject=None):
  d,cookie=self.boot();token='fixture-'+str(uuid.uuid4());self.tokens[token]={'sub':subject or str(uuid.uuid4()),'name':'Web test','email':'web@example.com','email_verified':True,'nonce':d['nonce']}
  h={'Origin':gateway.ORIGIN,'Cookie':cookie,'Content-Type':'application/json','X-Mx-CSRF':d['csrf']};p={'id_token':token,'provider':'google','consent':True,'challenge':d['challenge']}
  r=self.request('POST','/api/web/auth/google',json.dumps(p),h);self.assertEqual(r[0],200,r[2]);return cookie,h,p,r[1]['Set-Cookie'].split(';')[0],json.loads(r[2])
 def test_cookie_csrf_replay_recovery_and_logout(self):
  cookie,h,p,signed,data=self.sign();self.assertNotEqual(cookie,signed)
  self.assertEqual(self.request('POST','/api/web/auth/google',json.dumps(p),h)[0],401)
  d,new=self.boot(cookie);self.assertEqual(d['profile']['user_id'],data['profile']['user_id']);self.assertNotEqual(new,cookie)
  h={'Origin':gateway.ORIGIN,'Cookie':new,'Content-Type':'application/json','X-Mx-CSRF':d['csrf']}
  self.assertEqual(self.request('POST','/api/web/profile','{}',{**h,'Origin':'https://attacker.example'})[0],403)
  self.assertEqual(self.request('POST','/api/web/profile','{}',{**h,'X-Mx-CSRF':'wrong'})[0],403)
  self.assertEqual(self.request('POST','/api/web/logout','{}',h)[0],200)
  self.assertEqual(self.request('GET','/api/web/history',headers={'Cookie':new})[0],401)
 def test_verified_subject_links_android_and_status_recovers(self):
  subject=str(uuid.uuid4());_,_,_,_,data=self.sign(subject);h={'Authorization':'Bearer '+str(uuid.uuid4())+'.'+'x'*43,'Content-Type':'application/json'}
  nonce=json.loads(self.request('POST','/api/auth/challenge','{}',h)[2])['nonce'];token='native-'+str(uuid.uuid4())+'x'*100;self.tokens[token]={'sub':subject,'name':'Android','email':'web@example.com','email_verified':True,'nonce':nonce}
  native=json.loads(self.request('POST','/api/auth/google',json.dumps({'id_token':token}),h)[2]);self.assertEqual(native['user_id'],data['profile']['user_id'])
  self.assertEqual(json.loads(self.request('POST','/api/auth/status','{}',h)[2])['user_id'],native['user_id'])
  self.assertEqual(json.loads(self.request('POST','/api/auth/challenge','{}',h)[2])['provider'],'google')
  self.assertEqual(self.request('POST','/api/auth/status','{}',{**h,'Authorization':'Bearer '+str(uuid.uuid4())+'.'+'x'*43})[0],401)
 def test_own_activity_redaction_and_retention(self):
  _,_,_,cookie,data=self.sign();d,cookie=self.boot(cookie);h={'Origin':gateway.ORIGIN,'Cookie':cookie,'Content-Type':'application/json','X-Mx-CSRF':d['csrf']};p={'id':str(uuid.uuid4()),'event':'scan_result','state':'recognized','screen':'topup','network':'digicel'}
  for _ in range(2):self.assertEqual(self.request('POST','/api/web/events',json.dumps(p),h)[0],200)
  for bad in ({'pin':'1234567890123'},{'state':'1234567890123'}):self.assertEqual(self.request('POST','/api/web/events',json.dumps({**p,**bad}),h)[0],400)
  self.assertEqual(len(json.loads(self.request('GET','/api/web/history',headers=h)[2])['events']),1)
  self.assertEqual(self.request('GET','/admin/activity',headers=h)[0],401)
  _,_,_,other,_=self.sign();self.assertEqual(json.loads(self.request('GET','/api/web/history',headers={'Cookie':other})[2])['events'],[])
  self.assertEqual(self.request('POST','/api/web/delete','{}',h)[0],404)
  with gateway.activity_db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM app_activity WHERE user_id=?',(data['profile']['user_id'],)).fetchone()[0],1)
 def test_google_admin_requires_explicit_allowlist_and_logout_revokes(self):
  _,_,_,cookie,_=self.sign()
  self.assertEqual(self.request('GET','/admin/activity',headers={'Cookie':cookie})[0],401)
  with patch.object(gateway,'GOOGLE_ADMIN_EMAILS',{'web@example.com'}):
   self.assertEqual(self.request('GET','/admin/activity',headers={'Cookie':cookie})[0],200)
   with gateway.activity_db() as c:c.execute('UPDATE web_sessions SET created=? WHERE user_id=(SELECT user_id FROM web_sessions WHERE token_hash=?)',(int(time.time())-3601,__import__('web_companion').digest(cookie.split('=')[1])))
   self.assertEqual(self.request('GET','/admin/activity',headers={'Cookie':cookie})[0],401)
   self.assertEqual(self.request('GET','/api/web/history',headers={'Cookie':cookie})[0],200)
   self.assertEqual(self.request('POST','/logout','',{'Cookie':cookie,'Origin':gateway.ORIGIN})[0],303)
   self.assertEqual(self.request('GET','/admin/activity',headers={'Cookie':cookie})[0],401)
 def test_consent_nonce_and_public_assets(self):
  d,cookie=self.boot();h={'Origin':gateway.ORIGIN,'Cookie':cookie,'Content-Type':'application/json','X-Mx-CSRF':d['csrf']};self.tokens['bad']={'sub':'invalid','nonce':'wrong'};p={'id_token':'bad','challenge':d['challenge'],'consent':False}
  self.assertEqual(self.request('POST','/api/web/auth/google',json.dumps(p),h)[0],400)
  self.assertEqual(self.request('POST','/api/web/auth/google',json.dumps({**p,'consent':True}),h)[0],401)
  for path in ('/','/app','/signin','/app-assets/app.js','/app-assets/app.css','/app-assets/policy.js'):self.assertEqual(self.request('GET',path)[0],200,path)
  self.assertEqual(self.request('GET','/app-assets/../server.py')[0],404)
  self.assertNotIn('accounts.google.com',self.request('GET','/privacy')[1]['Content-Security-Policy'])
  self.assertIn('https://accounts.google.com/gsi/client',self.request('GET','/app')[1]['Content-Security-Policy'])
if __name__=='__main__':
 import unittest;unittest.main()
