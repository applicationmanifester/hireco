from curl_cffi import requests as cfreq
from bs4 import BeautifulSoup
r = cfreq.get('https://www.workatastartup.com/jobs', impersonate='chrome124', timeout=20)
soup = BeautifulSoup(r.text, 'lxml')
scripts = soup.find_all('script')
for s in scripts:
    t = s.string or ''
    if len(t) > 5000:
        print(t[:500])
        print('---')
        print(t[-300:])

