"""Real signatures through Google's verifier with local test certificates; no live Google account."""
import json,pathlib,subprocess,tempfile,time,unittest
from unittest.mock import patch
from google.auth import crypt,jwt
import server

class GoogleVerifierTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory=tempfile.TemporaryDirectory();root=pathlib.Path(cls.directory.name)
        key=root/'key.pem';cert=root/'cert.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=isolated-test'],check=True,capture_output=True)
        cls.signer=crypt.RSASigner.from_string(key.read_bytes(),key_id='local-test')
        cls.certificate=cert.read_text()
    @classmethod
    def tearDownClass(cls):cls.directory.cleanup()
    def token(self,**changes):
        now=int(time.time())
        claims={'iss':'https://accounts.google.com','aud':'123.apps.googleusercontent.com','sub':'verified-subject','email':'test@example.com','email_verified':True,'iat':now,'exp':now+300,'nonce':'a'*43}
        claims.update(changes);return jwt.encode(self.signer,claims).decode()
    def verify(self,token):
        class Reply:status=200;data=json.dumps({'local-test':self.certificate}).encode()
        with patch.object(server,'GOOGLE_CLIENT_ID','123.apps.googleusercontent.com'),patch('google.auth.transport.requests.Request',return_value=lambda *a,**kw:Reply()):return server.verify_google_token(token)
    def test_valid_signature_and_claims(self):self.assertEqual(self.verify(self.token())['sub'],'verified-subject')
    def test_wrong_audience_issuer_expiry_and_unverified_email_rejected(self):
        for changes in ({'aud':'other.apps.googleusercontent.com'},{'iss':'https://attacker.example'},{'exp':int(time.time())-100},{'email_verified':False}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.verify(self.token(**changes))
    def test_forged_signature_rejected(self):
        token=self.token();parts=token.split('.');parts[2]=('A' if parts[2][0]!='A' else 'B')+parts[2][1:]
        with self.assertRaises(ValueError):self.verify('.'.join(parts))
if __name__=='__main__':unittest.main()
