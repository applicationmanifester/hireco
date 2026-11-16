import json
import re
import html

with open('public/data/jobs.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

def clean_html(text):
    if not text:
        return ''
    text = html.unescape(text)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text

cleaned = 0
for j in data['jobs']:
    d = j.get('description', '')
    if '<' in d or '&' in d or '"' in d:
        c = clean_html(d)
        if c != d:
            j['description'] = c
            cleaned += 1

print(f"Cleaned {cleaned} job descriptions")

with open('public/data/jobs.json', 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False)
print("Saved cleaned public/data/jobs.json")
