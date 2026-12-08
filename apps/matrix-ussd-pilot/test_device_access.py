import json,uuid
from unittest.mock import patch
from test_gateway import GatewayHTTPTest,gateway
class DeviceAccessTest(GatewayHTTPTest):
 def setUp(self):self.mode=patch.object(gateway,'GOOGLE_AUTH_ENABLED',False);self.mode.start();gateway.ACTIVITY_RATE.clear()
 def tearDown(self):self.mode.stop()
 def test_native_device_scope_and_no_google(self):
  uid=str(uuid.uuid4());h={'Authorization':'Bearer '+uid+'.'+'x'*43,'Content-Type':'application/json'}
  self.assertEqual(self.request('POST','/api/auth/challenge','{}',h)[0],410)
  self.assertEqual(self.request('POST','/api/auth/google','{}',h)[0],410)
  self.assertEqual(self.request('POST','/api/activity/register','{}',h)[0],400)
  status,_,body=self.request('POST','/api/activity/register',json.dumps({'consent':True}),h);self.assertEqual(status,200);p=json.loads(body);self.assertEqual(p['user_id'],uid);self.assertEqual(p['provider'],'device');self.assertEqual(p['profile']['email'],'')
  other={**h,'Authorization':'Bearer '+uid+'.'+'y'*43};self.assertEqual(self.request('POST','/api/activity/register',json.dumps({'consent':True}),other)[0],409)
  batch={'events':[{'id':str(uuid.uuid4()),'session':str(uuid.uuid4()),'event':'app_open','occurred':1,'data':{'source':'device_profile'}}]}
  self.assertEqual(self.request('POST','/api/activity/events',json.dumps(batch),h)[0],200)
  self.assertEqual(self.request('POST','/api/activity/profile',json.dumps({'name':'User supplied','phone':'70000000','email':'matrixpng@gmail.com'}),h)[0],200)
  with gateway.activity_db() as c:self.assertEqual(c.execute('SELECT name,email,google_sub FROM app_users WHERE id=?',(uid,)).fetchone(),('User supplied','',None))
  self.assertEqual(self.request('GET','/admin/activity',headers=h)[0],401)
 def test_web_device_profile_no_google_or_admin_access(self):
  code,headers,body=self.request('GET','/api/web/session');self.assertEqual(code,200);boot=json.loads(body);self.assertFalse(boot['google_enabled']);self.assertFalse(boot['client_id']);self.assertEqual(boot['firebase'],{})
  h={'Origin':gateway.ORIGIN,'Cookie':headers['Set-Cookie'].split(';')[0],'X-Mx-CSRF':boot['csrf'],'Content-Type':'application/json'}
  self.assertEqual(self.request('POST','/api/web/auth/google',json.dumps({'id_token':'invalid','consent':True,'challenge':boot['challenge']}),h)[0],410)
  status,headers,body=self.request('POST','/api/web/auth/device',json.dumps({'consent':True,'challenge':boot['challenge']}),h);self.assertEqual(status,200,body);p=json.loads(body);self.assertFalse(p['profile']['is_admin']);self.assertEqual(p['profile']['email'],'')
  cookie=headers['Set-Cookie'].split(';')[0]
  with patch.object(gateway,'GOOGLE_ADMIN_EMAILS',{'matrixpng@gmail.com'}):self.assertEqual(self.request('GET','/admin/activity',headers={'Cookie':cookie})[0],401)
  self.assertIn('Administrator password',self.request('GET','/admin')[2]);self.assertNotIn('Continue with Google',self.request('GET','/')[2])
 def device(self):
  code,headers,body=self.request('GET','/api/web/session');boot=json.loads(body)
  h={'Origin':gateway.ORIGIN,'Cookie':headers['Set-Cookie'].split(';')[0],'X-Mx-CSRF':boot['csrf'],'Content-Type':'application/json'}
  code,headers,body=self.request('POST','/api/web/auth/device',json.dumps({'consent':True,'challenge':boot['challenge']}),h);self.assertEqual(code,200,body)
  data=json.loads(body);return data['profile']['user_id'],{**h,'Cookie':headers['Set-Cookie'].split(';')[0],'X-Mx-CSRF':data['csrf'],'X-Mx-Profile':data['profile']['user_id']}
 def test_stale_profile_cannot_read_write_or_log_out_new_profile(self):
  old,first=self.device();new,h=self.device();wrong={**h,'X-Mx-Profile':old}
  for method,path,body in [('GET','/api/web/history',None),('POST','/api/web/profile','{"phone":"70000000"}'),('POST','/api/web/events',json.dumps({'id':str(uuid.uuid4()),'event':'app_open'})),('POST','/api/web/logout','{}')]:
   code,_,data=self.request(method,path,body,wrong);self.assertEqual(code,409,data);self.assertEqual(json.loads(data)['code'],'profile_changed')
  self.assertEqual(self.request('GET','/api/web/history',headers=h)[0],200)
  with gateway.activity_db() as c:self.assertEqual(c.execute('SELECT phone FROM app_users WHERE id=?',(new,)).fetchone()[0],'')
  self.assertEqual(self.request('POST','/api/web/logout','{}',h)[0],200)
  self.assertEqual(self.request('GET','/api/web/history',headers=h)[0],409)
 def test_handoff_event_contains_no_command_and_retry_survives_web_upgrade(self):
  uid,h=self.device();event={'id':str(uuid.uuid4()),'event':'topup_outcome','state':'handoff_ready','network':'digicel','screen':'topup'}
  with gateway.activity_db() as c:
   meta=json.dumps({'source':'web','app_version':'web-0.9.0','state':'handoff_ready','network':'digicel','screen':'topup'})
   c.execute('INSERT INTO app_activity(user_id,event_id,session_id,event,occurred,received,metadata,installation) VALUES(?,?,?,?,?,?,?,?)',(uid,event['id'],uid,event['event'],1,1,meta,uid))
  self.assertEqual(self.request('POST','/api/web/events',json.dumps(event),h)[0],200)
  self.assertEqual(self.request('POST','/api/web/events',json.dumps({**event,'state':'failed'}),h)[0],409)
  self.assertEqual(self.request('POST','/api/web/events',json.dumps({**event,'pin':'1234567890123'}),h)[0],400)
  self.assertEqual(self.request('POST','/api/web/events',json.dumps({**event,'command':'*121*1234567890123#'}),h)[0],400)
if __name__=='__main__':
 import unittest;unittest.main()
