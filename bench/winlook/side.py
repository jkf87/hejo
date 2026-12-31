import sys
from PIL import Image
mac=Image.open(sys.argv[1]).convert('RGB'); win=Image.open(sys.argv[2]).convert('RGB')
col=int(sys.argv[4]) if len(sys.argv)>4 else 0
def c(im): w=im.width//2; return im.crop((col*w,0,col*w+w,2080))
a,b=c(mac),c(win)
W=1200; a=a.resize((W,int(a.height*W/a.width)),Image.LANCZOS); b=b.resize((W,int(b.height*W/b.width)),Image.LANCZOS)
out=Image.new('RGB',(W*2,max(a.height,b.height)),'white'); out.paste(a,(0,0)); out.paste(b,(W,0)); out.save(sys.argv[3]); print(out.size)
