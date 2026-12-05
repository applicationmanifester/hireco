from app.scrapers.aggregator import run_all
jobs = run_all()
print('SCRAPED ' + str(len(jobs)) + ' jobs')
for j in jobs[:5]:
    print(j.get('source'), '|', j.get('title'), '|', j.get('company'))
