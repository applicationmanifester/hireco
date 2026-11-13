import urllib.request, json
src = json.loads(urllib.request.urlopen('http://127.0.0.1:8000/api/sources').read())
print('sources:', len(src['sources']))
for s in src['sources']:
    r = urllib.request.urlopen('http://127.0.0.1:8000/api/jobs?source=' + s + '&limit=3')
    d = json.loads(r.read())
    print('  ' + s + ': ' + str(d['total']) + ' jobs')

