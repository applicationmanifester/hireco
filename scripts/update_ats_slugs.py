import json
import re

with open('scripts/verified_slugs.json', 'r') as f:
    verified = json.load(f)

with open('app/scrapers/ats.py', 'r', encoding='utf-8') as f:
    code = f.read()

# Extract existing slugs
gh_curr = re.findall(r'"([a-zA-Z0-9_\-]+)"', code[code.find('GREENHOUSE_SLUGS'):code.find('LEVER_SLUGS')])
lv_curr = re.findall(r'"([a-zA-Z0-9_\-]+)"', code[code.find('LEVER_SLUGS'):code.find('ASHBY_SLUGS')])
ash_curr = re.findall(r'"([a-zA-Z0-9_\-]+)"', code[code.find('ASHBY_SLUGS'):code.find('_BOARD_TIMEOUT')])

merged_gh = sorted(list(set(gh_curr + verified['greenhouse'])))
merged_lv = sorted(list(set(lv_curr + verified['lever'])))
merged_ash = sorted(list(set(ash_curr + verified['ashby'])))

print(f"Total Greenhouse Slugs: {len(merged_gh)}")
print(f"Total Lever Slugs: {len(merged_lv)}")
print(f"Total Ashby Slugs: {len(merged_ash)}")

# Format lists nicely
def format_slug_list(name, slugs):
    lines = [f"{name} = ["]
    chunk = []
    for s in slugs:
        chunk.append(f'"{s}"')
        if len(chunk) == 6:
            lines.append("    " + ", ".join(chunk) + ",")
            chunk = []
    if chunk:
        lines.append("    " + ", ".join(chunk) + ",")
    lines.append("]")
    return "\n".join(lines)

new_gh_text = format_slug_list("GREENHOUSE_SLUGS", merged_gh)
new_lv_text = format_slug_list("LEVER_SLUGS", merged_lv)
new_ash_text = format_slug_list("ASHBY_SLUGS", merged_ash)

# Replace in ats.py
pattern = r'GREENHOUSE_SLUGS\s*=\s*\[[\s\S]*?ASHBY_SLUGS\s*=\s*\[[\s\S]*?\]'
replacement = f"{new_gh_text}\n{new_lv_text}\n{new_ash_text}"

code = re.sub(pattern, replacement, code)

with open('app/scrapers/ats.py', 'w', encoding='utf-8') as f:
    f.write(code)

print("Updated app/scrapers/ats.py successfully with expanded verified company slugs!")
