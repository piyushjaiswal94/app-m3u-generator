import json,re,time,urllib.request,urllib.parse
from pathlib import Path
root=Path(__file__).resolve().parent
lines=(root/'playlists/samsungtvplus_us.m3u').read_text().splitlines()
cache_path=root/'samsung_us_commons_logos.json'
existing=json.loads(cache_path.read_text()) if cache_path.exists() else {}
items=[]
for l in lines:
 if l.startswith('#EXTINF') and 'tvg-logo=""' in l:
  name=extinf_name(l)
  if name not in existing: items.append(name)
def extinf_name(line):
    quoted = False
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == "," and not quoted:
            return line[index + 1:].strip()
    return ""


def query(params):
 params.update(action='query',format='json')
 url='https://en.wikipedia.org/w/api.php?'+urllib.parse.urlencode(params)
 for attempt in range(4):
  try:
   req=urllib.request.Request(url,headers={'User-Agent':'GloriaIesuStudioLogoIndex/1.0 (https://github.com/piyushjaiswal94/app-m3u-generator)'})
   with urllib.request.urlopen(req,timeout=30) as r: data=json.load(r)
   time.sleep(.5); return data['query']
  except Exception as e:
   if attempt==3: raise
   time.sleep(2**attempt)
def key(x): return ''.join(c.lower() for c in x if c.isalnum())
aliases={'10 TAMPA BAY':'10 Tampa Bay','11ALIVE':'11Alive','12NEWS':'12News'}
candidates={}
for start in range(0,len(items),20):
 batch=items[start:start+20]
 q=query(dict(titles='|'.join(aliases.get(n,n) for n in batch),prop='images|description',imlimit=500,redirects=1))
 redirects={x['from']:x['to'] for k in ('normalized','redirects') for x in q.get(k,[])}
 pages={x['title']:x for x in q['pages'].values()}
 for name in batch:
  title=aliases.get(name,name)
  for _ in range(5):
   if title not in redirects: break
   title=redirects[title]
  page=pages.get(title,{})
  desc=page.get('description','').lower()
  if not any(x in desc for x in ('television station','television channel','tv station','television network')): continue
  images=[x['title'] for x in page.get('images',[]) if 'logo' in x['title'].lower() and
          (key(title) in key(x['title']) or key(name) in key(x['title']))]
  if images:
   images.sort(key=lambda x: (key(name) not in key(x),not x.lower().endswith('.svg'),x))
   candidates[name]=(title,images[0])
print('Station logo candidates',len(candidates))
files=list(dict.fromkeys(x[1] for x in candidates.values()))
metadata={}
for start in range(0,len(files),20):
 q=query(dict(titles='|'.join(files[start:start+20]),prop='imageinfo',iiprop='url|size|extmetadata',iiurlwidth=256))
 for page in q['pages'].values():
  info=page.get('imageinfo',[{}])[0]; meta=info.get('extmetadata',{})
  license=meta.get('LicenseShortName',{}).get('value','')
  if page.get('imagerepository')=='shared' and license=='Public domain' and info.get('thumburl'):
   metadata[page['title']]=(info['thumburl'].split('?')[0],info.get('descriptionurl'),license)
out={}
for name,(title,file) in candidates.items():
 if file in metadata:
  url,source,license=metadata[file]
  out[name]={'url':url,'source':source,'license':license,'station':title}
existing.update(out)
cache_path.write_text(json.dumps(existing,sort_keys=True,indent=2)+'\n')
print('Public domain Commons logos',len(out))
for name in list(out)[:15]: print(name,out[name]['station'])
