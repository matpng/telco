"""Fetch exact local OCR/QR packages, verify npm SHA-512, copy selected assets."""
import base64,hashlib,io,json,pathlib,tarfile,urllib.request
ROOT=pathlib.Path(__file__).parent/'assets'/'ocr'
PACKAGES=[
 ('tesseract.js','7.0.0','sha512-exPBkd+z+wM1BuMkx/Bjv43OeLBxhL5kKWsz/9JY+DXcXdiBjiAch0V49QR3oAJqCaL5qURE0vx9Eo+G5YE7mA=='),
 ('tesseract.js-core','7.0.0','sha512-WnNH518NzmbSq9zgTPeoF8c+xmilS8rFIl1YKbk/ptuuc7p6cLNELNuPAzcmsYw450ca6bLa8j3t0VAtq435Vw=='),
 ('@tesseract.js-data/eng','1.0.0','sha512-mbTumm6KQPUHyzTPQaF3ObXYnx0SqqfV2nabqFVQBwD6Kl7PhGSLSzOlfFTWy0P3BjghaSKA2W9GB19Jk+ZcTg=='),
 ('qrcode-generator','2.0.4','sha512-mZSiP6RnbHl4xL2Ap5HfkjLnmxfKcPWpWe/c+5XxCuetEenqmNFf1FH/ftXPCtFG5/TDobjsjz6sSNL0Sr8Z9g==')]
def main():
 ROOT.mkdir(parents=True,exist_ok=True)
 for name,version,integrity in PACKAGES:
  with urllib.request.urlopen('https://registry.npmjs.org/'+name+'/'+version,timeout=30) as response:package=json.load(response)
  assert package['dist']['integrity']==integrity
  url=package['dist']['tarball'];assert url.startswith('https://registry.npmjs.org/')
  with urllib.request.urlopen(url,timeout=90) as response:data=response.read()
  assert 'sha512-'+base64.b64encode(hashlib.sha512(data).digest()).decode()==integrity
  with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as archive:
   selected={}
   if name=='tesseract.js':
    for file in ('tesseract.min.js','worker.min.js','tesseract.min.js.LICENSE.txt','worker.min.js.LICENSE.txt'):selected['package/dist/'+file]=file
   elif name=='tesseract.js-core':
    for member in archive:
     if member.isfile() and member.name.startswith('package/tesseract-core') and member.name.endswith(('.wasm','.wasm.js')):selected[member.name]='core/'+pathlib.PurePosixPath(member.name).name
   elif name=='qrcode-generator':selected={'package/dist/qrcode.js':'qrcode.js','package/README.md':'qrcode-README.txt'}
   else:selected['package/4.0.0_best_int/eng.traineddata.gz']='lang/eng.traineddata.gz'
   for source,target in selected.items():
    member=archive.getmember(source);assert member.isfile();out=ROOT/target;out.parent.mkdir(exist_ok=True,parents=True);out.write_bytes(archive.extractfile(member).read())
 manifest={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in ROOT.rglob('*') if p.is_file() and p.name!='sha256.json'}
 (ROOT/'sha256.json').write_text(json.dumps(manifest,indent=2)+'\n');print('PASS: pinned, integrity-checked local OCR assets',len(manifest))
if __name__=='__main__':main()
