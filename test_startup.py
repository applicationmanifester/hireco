from curl_cffi import requests as cfreq
from bs4 import BeautifulSoup
r = cfreq.get('https://www.startupjobs.com/jobs', impersonate='chrome124', timeout=20)
soup = BeautifulSoup(r.text, 'lxml')
scripts = soup.find_all('script')
for s in scripts:
    t = s.string or ''
    if len(t) > 5000 and ('job' in t.lower()):
        print('First 300 chars:', t[:300])
        print('---')
        # Try to find any JSON array
        import re
        arrays = re.findall(r'\[[^\]]{50,}\]', t)
        print('num arrays found:', len(arrays))
        if arrays:
            print('first array preview:', arrays[0][:200])
        break

