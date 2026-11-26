import sys, json
sys.path.insert(0,'/jqa'); sys.path.insert(0,'/x/game_backend')
import catalog
cat = catalog.load()
for cid, row in cat._cases.items():
    c = row.case
    inv = c.investigation
    locs = inv.locations if inv else []
    print(cid, c.title[:24], "ev", len(c.evidence), "wit", len(c.witnesses), "loc", len(locs), "clues", sum(len(l.clues) for l in locs), row.status)
out = {}
for cid in sys.argv[1:]:
    c = cat._cases[cid].case
    ev = {e.id: e for e in c.evidence}
    res = {}
    for loc in c.investigation.locations:
        rows = []
        hs = {h['id'] if isinstance(h, dict) else h.id: h for h in (loc.photo.hotspots or [])}
        for cl in loc.clues:
            h = hs.get(cl.id)
            if not h: continue
            g = (lambda k: h[k] if isinstance(h, dict) else getattr(h, k))
            fav = ev[cl.evidence_id].favors if cl.evidence_id in ev else 'neutral'
            rows.append({'id': cl.id, 'tool': cl.tool, 'x': g('x'), 'y': g('y'), 'favors': fav})
        res[loc.id] = rows
    json.dump(res, open(f'/jqa/prod/{cid}_spots.json', 'w'), ensure_ascii=False)
    print(cid, {k: len(v) for k, v in res.items()})
