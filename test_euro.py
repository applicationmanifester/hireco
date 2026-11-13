from curl_cffi import requests as cfreq
from bs4 import BeautifulSoup
r = cfreq.get('https://eurojobs.com/search?q=python', impersonate='chrome124', timeout=20)
soup = BeautifulSoup(r.text, 'lxml')
articles = soup.select('article')
print('articles:', len(articles))
if articles:
    a = articles[0]
    print('text:', a.get_text(' | ', strip=True)[:300])
    print('---')
    links = a.find_all('a', href=True)
    for l in links:
        print('link:', l.get('href')[:80], '|', l.get_text(strip=True)[:40])

