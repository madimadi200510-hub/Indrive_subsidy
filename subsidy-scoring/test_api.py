import urllib.request, json

r = urllib.request.urlopen('http://localhost:8000/api/applicants?per_page=3')
d = json.loads(r.read())
print('Total:', d['total'])
print('Pages:', d['pages'])
for p in d['data'][:3]:
    print('  score=', p['score'], 'region=', p['region'], 'dir=', p['direction'][:30])

r2 = urllib.request.urlopen('http://localhost:8000/api/charts/directions')
dirs = json.loads(r2.read())
print('Top direction:', dirs[0])

r3 = urllib.request.urlopen('http://localhost:8000/api/filters')
filters = json.loads(r3.read())
print('Regions count:', len(filters['regions']))
print('Directions count:', len(filters['directions']))
