import json, sys, collections
log = json.load(open(sys.argv[1]))
where = collections.defaultdict(list)
for fn, st in log['steps'].items():
    for t in st.get('tiny', []) + ['TAP ' + x for x in st.get('taps', [])]:
        where[t.rsplit(':',1)[0] if not t.startswith('TAP') else t.rsplit(':',1)[0]].append(fn.split('_',1)[1][:-4])
for k, v in sorted(where.items()):
    print(k, '=>', sorted(set(v))[:6])
