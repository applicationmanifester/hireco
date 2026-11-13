from curl_cffi import requests as cfreq
from bs4 import BeautifulSoup
r = cfreq.get('https://www.techjobs.com/jobs?q=python', impersonate='chrome124', timeout=20)
soup = BeautifulSoup(r.text, 'lxml')
for sel in ['div.job', 'div.listing', 'article', 'li', 'div.result']:
    els = soup.select(sel)
    if els and len(els) > 3:
        print(sel, '->', len(els))
        print('sample:', els[0].get_text(strip=True)[:80])
        break

