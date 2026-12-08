"""Synthetic OCR fixture, containing no purchased voucher."""
from PIL import Image,ImageDraw,ImageFont
from pathlib import Path
im=Image.new('RGB',(1100,350),'white');draw=ImageDraw.Draw(im)
font='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
for position,text,size in [((40,25),'Digicel - OCR TEST ONLY',38),((40,100),'Voucher PIN',36),((40,180),'1234 5678 90123',66)]:draw.text(position,text,fill='black',font=ImageFont.truetype(font,size))
im.save(Path(__file__).with_name('test-voucher.png'))
