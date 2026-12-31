import json,random,sys,collections
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'brain/src'))
from hejo.namecheck import target_name, _cut_think, _PLAN_ONE
rows=[]
index = Path(sys.argv[2]) if len(sys.argv)>2 else ROOT / 'bench/namecheck/files_2026-12-28.txt'
for f in index.read_text(encoding='utf-8').splitlines():
    data = ROOT / 'bench/local/results/kormo' / f.strip()
    for s in json.loads(data.read_text(encoding='utf-8')):
        if s['name']=='click': rows.append((f.strip(), s['step'], s.get('text') or s.get('think') or ''))
got=[(f,st,target_name(t),t) for f,st,t in rows]
hit=[g for g in got if g[2]]
print('clicks',len(rows),'extracted',len(hit), round(len(hit)/len(rows)*100,1))
# why misses
c=collections.Counter()
for f,st,n,t in got:
    if n: continue
    m=_PLAN_ONE.search(_cut_think(t))
    c['noplan' if not m else ('quote' if any(q in m.group(1) for q in '“"「') else 'noquote')]+=1
print(c)
mode=sys.argv[1] if len(sys.argv)>1 else ''
if mode=='miss':
    random.seed(3)
    for f,st,n,t in random.sample([g for g in got if not g[2]],25):
        m=_PLAN_ONE.search(_cut_think(t)); print('-', m.group(1)[:140] if m else 'NOPLAN '+_cut_think(t)[-200:].replace('\n',' '))
if mode=='sample':
    random.seed(20261228)
    for i,(f,st,n,t) in enumerate(random.sample(hit,60)):
        m=_PLAN_ONE.search(_cut_think(t))
        print(i, f, st, '|', m.group(1)[:110], '=>', n)
