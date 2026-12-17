import base64,os
d=os.path.dirname(os.path.abspath(__file__));r=os.path.dirname(d)
t=open(os.path.join(d,'template_multi.html')).read()
b=lambda f,m:f'data:{m};base64,'+base64.b64encode(open(os.path.join(r,f),'rb').read()).decode()
t=t.replace('__TABLE__',b('table.webp','image/webp')).replace('__CUE__',b('sfx_cue.mp3','audio/mpeg')).replace('__BALL__',b('sfx_ball.mp3','audio/mpeg')).replace('__CUSH__',b('sfx_cushion.mp3','audio/mpeg'))
open(os.path.join(d,'멀티당구포지션재생기.html'),'w').write(t)
