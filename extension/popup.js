/* Hireco One-Click Save — popup logic (Manifest V3). */

const DEFAULT_BASE = 'http://127.0.0.1:8000';

async function getBaseUrl() {
  const { hirecoBaseUrl } = await chrome.storage.local.get('hirecoBaseUrl');
  return (hirecoBaseUrl || DEFAULT_BASE).replace(/\/+$/, '');
}

async function getTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab || {};
}

function splitTitle(raw) {
  // Heuristic: many boards write "Job Title at Company" or "Company | Job Title".
  const t = (raw || '').trim();
  const at = t.split(/\s+at\s+/i);
  if (at.length === 2) return { title: at[0].trim(), company: at[1].split('|')[0].trim() };
  const pipe = t.split('|');
  if (pipe.length >= 2) return { company: pipe[0].trim(), title: pipe.slice(1).join('|').trim() };
  return { title: t, company: '' };
}

async function init() {
  const tab = await getTab();
  const guess = splitTitle(tab.title || '');
  document.getElementById('title').value = guess.title.slice(0, 200);
  document.getElementById('company').value = guess.company.slice(0, 120);
  document.getElementById('location').value = '';
  document.getElementById('baseUrl').value = await getBaseUrl();
}

async function save() {
  const btn = document.getElementById('save');
  const msg = document.getElementById('msg');
  const baseUrl = (document.getElementById('baseUrl').value || DEFAULT_BASE).trim().replace(/\/+$/, '');
  await chrome.storage.local.set({ hirecoBaseUrl: baseUrl });

  const tab = await getTab();
  const body = {
    title: document.getElementById('title').value.trim() || (tab.title || 'Untitled role'),
    company: document.getElementById('company').value.trim() || 'Unknown',
    location: document.getElementById('location').value.trim() || 'Unknown',
    job_type: 'full-time',
    work_mode: document.getElementById('work_mode').value,
    category: 'other',
    salary: document.getElementById('salary').value.trim(),
    description: `Saved from ${tab.url || ''}`,
    url: tab.url || '#',
    skills: '',
    source: 'extension',
  };

  btn.disabled = true;
  msg.textContent = 'Saving…';
  msg.className = '';

  try {
    const res = await fetch(`${baseUrl}/api/save-job`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const json = await res.json();
    if (json.success) {
      msg.textContent = '✓ Saved to Hireco';
      msg.className = 'ok';
    } else {
      msg.textContent = json.message || 'Save failed';
      msg.className = 'err';
    }
  } catch (e) {
    msg.textContent = 'Could not reach Hireco — is it running on ' + baseUrl + '?';
    msg.className = 'err';
  } finally {
    btn.disabled = false;
  }
}

document.getElementById('save').addEventListener('click', save);
init();
