import urllib.request, json

r = urllib.request.urlopen('http://127.0.0.1:8000/api/v1/facilities/')
data = json.loads(r.read())
print(f'Facilities in DB: {len(data)}')
for f in data:
    print(f'  - {f["name"]} (status={f["status"]}, id={f["id"]})')
