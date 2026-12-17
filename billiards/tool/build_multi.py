import base64,os
d=os.path.dirname(os.path.abspath(__file__));r=os.path.dirname(d)
t=open(os.path.join(d,'template_multi.html')).read()
b=lambda f,m:f'data:{m};base64,'+base64.b64encode(open(os.path.join(r,f),'rb').read()).decode()
t=t.replace('__TABLE__',b('table_h.webp','image/webp')).replace('__CUE__',b('sfx_cue.mp3','audio/mpeg')).replace('__BALL__',b('sfx_ball.mp3','audio/mpeg')).replace('__CUSH__',b('sfx_cushion.mp3','audio/mpeg'))
open(os.path.join(d,'멀티당구포지션재생기.html'),'w').write(t)
import json
vi=json.load(open(os.path.join(r,'voice','voice.json'),encoding='utf8'))
V={k:b(os.path.join('voice',f),'audio/mpeg') for k,f in vi.items()}
t=open(os.path.join(d,'멀티당구포지션재생기.html')).read().replace("'__VOICE__'",json.dumps(V,ensure_ascii=False))
open(os.path.join(d,'멀티당구포지션재생기.html'),'w').write(t)
