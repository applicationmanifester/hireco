/* ============================================================
   Hireco enhancements — progressive, page-aware, no framework.
   Every initializer bails out when its elements are absent.
   ============================================================ */
(function () {
  'use strict';

  const $  = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));

  const toast = (title, message, type = 'info') => {
    if (window.Hireco?.showToast) window.Hireco.showToast(title, message, type);
    else console.log(`[Hireco] ${title}: ${message}`);
  };

  /* ---------------- Fit gauges + breakdown ---------------- */
  function skillTokens() {
    return (localStorage.getItem('hireco_user_skills') || '')
      .toLowerCase().split(/[\s,]+/).map(s => s.trim()).filter(s => s.length > 1);
  }

  function fitBreakdown(card, pct) {
    const tokens = skillTokens();
    if (!tokens.length) return null;
    const title = (card.dataset.title || '').toLowerCase();
    const skills = (card.dataset.skills || '').toLowerCase();
    const desc = (card.dataset.description || '').toLowerCase();
    const titleHit = tokens.filter(t => title.includes(t)).length / tokens.length;
    const skillHit = tokens.filter(t => skills.includes(t)).length / tokens.length;
    const textHit = tokens.filter(t => desc.includes(t)).length / tokens.length;
    return {
      overall: pct,
      skills: Math.round(skillHit * 100),
      title: Math.round(titleHit * 100),
      text: Math.round(textHit * 100),
    };
  }

  let fitPopover;
  function ensurePopover() {
    if (fitPopover) return fitPopover;
    fitPopover = document.createElement('div');
    fitPopover.className = 'fit-popover';
    document.body.appendChild(fitPopover);
    return fitPopover;
  }

  function initFitGauges() {
    const badges = $$('.skill-match-badge:not(.hidden)');
    if (!badges.length) return false;
    badges.forEach(badge => {
      if (badge.querySelector('.fit-gauge')) return;
      const m = (badge.textContent || '').match(/(\d+)%/);
      if (!m) return;
      const pct = Math.min(100, Math.max(0, parseInt(m[1], 10)));
      const color = pct >= 70 ? 'var(--color-success)' : pct >= 40 ? 'var(--color-primary)' : '#f59e0b';
      const gauge = document.createElement('span');
      gauge.className = 'fit-gauge';
      gauge.style.setProperty('--pct', pct);
      gauge.style.setProperty('--fit-color', color);
      gauge.innerHTML = `<span>${pct}</span>`;
      badge.insertBefore(gauge, badge.firstChild);

      const show = () => {
        const card = badge.closest('.job-card-modern, .job-card');
        const b = fitBreakdown(card, pct);
        if (!b) return;
        const pop = ensurePopover();
        pop.innerHTML = `
          <h4><i class="fa-solid fa-bolt text-blue-500 mr-2"></i>Why this fits</h4>
          ${[['Skills', b.skills], ['Role / title', b.title], ['Description', b.text]].map(([label, val]) => `
            <div class="fit-bar-row"><span>${label}</span>
              <div class="fit-bar-track"><div class="fit-bar-fill" style="width:${val}%"></div></div>
              <b>${val}%</b></div>`).join('')}
          <div class="fit-note">Overall ${b.overall}% · based on the skills you saved in the Smart Skill Matcher.</div>`;
        const r = gauge.getBoundingClientRect();
        pop.style.left = `${Math.min(window.innerWidth - 270, Math.max(8, r.left - 20))}px`;
        pop.style.top = `${r.bottom + 10}px`;
        pop.classList.add('show');
      };
      const hide = () => fitPopover?.classList.remove('show');
      gauge.addEventListener('mouseenter', show);
      gauge.addEventListener('mouseleave', hide);
      gauge.addEventListener('focus', show);
      gauge.addEventListener('blur', hide);
      gauge.tabIndex = 0;
      gauge.setAttribute('role', 'img');
      gauge.setAttribute('aria-label', `${pct} percent match. Press Tab for breakdown.`);
    });
    return true;
  }

  /* ---------------- Salary landscape charts ---------------- */
  function numericSalary(raw) {
    const s = String(raw || '');
    const nums = (s.match(/\d+(?:\.\d+)?/g) || []).map(Number).filter(n => n > 0 && n < 1000);
    if (!nums.length) return 0;
    return nums.reduce((a, b) => a + b, 0) / nums.length; // midpoint of "12–20"
  }

  function initSalaryCharts() {
    const rows = $$('.salary-chart-row[data-salary]');
    if (!rows.length) return;
    const values = rows.map(r => numericSalary(r.dataset.salary));
    const max = Math.max(...values, 1);
    rows.forEach((row, i) => {
      const fill = $('.salary-chart-fill', row);
      if (fill) setTimeout(() => { fill.style.width = `${Math.max(6, values[i] / max * 100)}%`; }, 120 + i * 70);
      if (values[i] === max) row.classList.add('top-payer');
    });
    const label = $('.salary-highlight-name');
    const value = $('.salary-highlight-value');
    const best = rows[values.indexOf(max)];
    if (label && best) label.textContent = $('.salary-chart-label span', best)?.textContent || '—';
    if (value && best) value.textContent = best.dataset.salary.trim();
  }

  /* ---------------- Kanban tracker ---------------- */
  let kanbanStatuses = [];

  function updateTrackerStatus(id, status, note) {
    const payload = {};
    if (status !== undefined && status !== null) payload.status = status;
    if (note !== undefined && note !== null) payload.note = note;
    return fetch(`/api/tracked/${encodeURIComponent(id)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(r => r.json());
  }

  function refreshCounts() {
    $$('.kanban-column').forEach(col => {
      const n = $$('.kanban-card:not(.hidden)', col).length;
      const c = $('.count', col);
      if (c) c.textContent = n;
    });
  }

  function initKanban() {
    const board = $('#kanban-board');
    const searchInput = $('#tracker-search');
    const addModal = $('#add-tracked-modal');
    const openAddBtn = $('#open-add-tracked');
    const closeAddBtn = $('#close-add-tracked');
    const addForm = $('#add-tracked-form');

    if (openAddBtn && addModal) {
      openAddBtn.addEventListener('click', () => addModal.classList.remove('hidden'));
      closeAddBtn?.addEventListener('click', () => addModal.classList.add('hidden'));
      addModal.addEventListener('click', e => {
        if (e.target === addModal) addModal.classList.add('hidden');
      });
    }

    if (addForm) {
      addForm.addEventListener('submit', async e => {
        e.preventDefault();
        const fd = new FormData(addForm);
        const payload = {
          title: (fd.get('title') || '').toString().trim(),
          company: (fd.get('company') || '').toString().trim(),
          location: (fd.get('location') || '').toString().trim(),
          url: (fd.get('url') || '').toString().trim() || '#',
          status: (fd.get('status') || 'applied').toString(),
          note: (fd.get('note') || '').toString().trim(),
          source: 'manual',
        };
        if (!payload.title) return toast('Required', 'Please enter a job title', 'warning');
        try {
          const res = await fetch('/api/track-job', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          const data = await res.json();
          if (data.success) {
            toast('Added', 'Application added to tracker', 'success');
            window.location.reload();
          } else {
            toast('Error', data.message || 'Could not add application', 'error');
          }
        } catch (_) {
          toast('Error', 'Could not add application', 'error');
        }
      });
    }

    if (!board) return;
    kanbanStatuses = $$('.kanban-column').map(c => c.dataset.status);
    refreshCounts();

    if (searchInput) {
      searchInput.addEventListener('input', () => {
        const q = searchInput.value.trim().toLowerCase();
        $$('.kanban-card', board).forEach(card => {
          const text = (card.textContent || '').toLowerCase();
          card.classList.toggle('hidden', Boolean(q && !text.includes(q)));
        });
        refreshCounts();
      });
    }

    let dragging = null;
    $$('.kanban-card', board).forEach(card => {
      card.setAttribute('draggable', 'true');
      card.addEventListener('dragstart', e => {
        dragging = card;
        card.classList.add('dragging');
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData('text/plain', card.dataset.id || '');
      });
      card.addEventListener('dragend', () => {
        card.classList.remove('dragging');
        $$('.kanban-column').forEach(c => c.classList.remove('drop-target'));
        dragging = null;
      });
    });

    $$('.kanban-column', board).forEach(col => {
      col.addEventListener('dragover', e => { e.preventDefault(); col.classList.add('drop-target'); });
      col.addEventListener('dragleave', e => {
        if (!col.contains(e.relatedTarget)) col.classList.remove('drop-target');
      });
      col.addEventListener('drop', async e => {
        e.preventDefault();
        col.classList.remove('drop-target');
        if (!dragging) return;
        const status = col.dataset.status;
        const movedId = dragging.dataset.id;
        const select = $('.status-select', dragging);
        if (select) select.value = status;
        col.querySelector('.kanban-cards').appendChild(dragging);
        refreshCounts();
        dragging = null;
        try {
          const data = await updateTrackerStatus(movedId, status);
          if (data.success !== false) toast('Moved', `Application marked as ${status}`, 'success');
          else toast('Error', data.message || 'Could not update status', 'error');
        } catch (_) { toast('Error', 'Could not update status', 'error'); }
      });
    });

    board.addEventListener('change', async e => {
      const select = e.target.closest('.status-select');
      if (!select) return;
      const card = select.closest('.kanban-card');
      const status = select.value;
      const target = $(`.kanban-column[data-status="${status}"] .kanban-cards`);
      if (card && target) { target.appendChild(card); refreshCounts(); }
      try {
        const data = await updateTrackerStatus(select.dataset.id, status);
        if (data.success !== false) toast('Updated', `Status changed to ${status}`, 'success');
      } catch (_) { toast('Error', 'Could not update status', 'error'); }
    });

    board.addEventListener('click', async e => {
      const noteBtn = e.target.closest('.edit-note-btn');
      if (noteBtn) {
        const card = noteBtn.closest('.kanban-card');
        const id = noteBtn.dataset.id;
        const noteEl = $('.card-note-text', card);
        const current = noteEl ? noteEl.dataset.rawNote || '' : '';
        const next = prompt('Add or edit application note (e.g., interview date, recruiter name):', current);
        if (next === null) return;
        try {
          const data = await updateTrackerStatus(id, null, next.trim());
          if (data.success !== false) {
            if (noteEl) {
              noteEl.dataset.rawNote = next.trim();
              noteEl.textContent = next.trim() ? `“${next.trim()}”` : '';
              noteEl.classList.toggle('hidden', !next.trim());
            }
            toast('Saved', 'Application note updated', 'success');
          } else {
            toast('Error', data.message || 'Could not save note', 'error');
          }
        } catch (_) { toast('Error', 'Could not save note', 'error'); }
        return;
      }

      const btn = e.target.closest('.remove-btn');
      if (!btn) return;
      if (!confirm('Remove this application from your tracker?')) return;
      try {
        const res = await fetch(`/api/tracked/${encodeURIComponent(btn.dataset.id)}`, {
          method: 'DELETE',
        });
        const data = await res.json();
        if (data.success) {
          btn.closest('.kanban-card')?.remove();
          refreshCounts();
          toast('Removed', 'Application removed from tracker', 'success');
        }
      } catch (_) { toast('Error', 'Could not remove application', 'error'); }
    });
  }

  /* ---------------- Compare on the search results grid ---------------- */
  function cardData(card) {
    return {
      uid: card.dataset.jobId || card.dataset.jobUid || '',
      title: card.dataset.title || $('h3 a', card)?.textContent?.trim() || '',
      company: card.dataset.company || '',
      location: $('.fa-location-dot', card)?.parentElement?.textContent?.trim() || '',
      salary: $('.job-card-salary, .text-emerald-600', card)?.textContent?.trim() || '',
      skills: card.dataset.skills || '',
      url: $('h3 a', card)?.href || $('a[href^="http"]', card)?.href || '',
    };
  }

  function initGridCompare() {
    const grid = $('#jobs-grid');
    if (!grid) return; // feed page has its own compare implementation

    const ensureButtons = () => {
      $$('.job-card-modern', grid).forEach(card => {
        if ($('.compare-job-btn', card)) return;
        const footer = $('.track-job-btn', card)?.parentElement;
        if (!footer) return;
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'job-action-btn compare-job-btn';
        btn.title = 'Add to compare';
        btn.setAttribute('aria-label', 'Add to compare');
        btn.setAttribute('data-tip', 'Compare up to 3 jobs');
        btn.innerHTML = '<i class="fa-solid fa-scale-balanced" aria-hidden="true"></i><span>Compare</span>';
        footer.appendChild(btn);
      });
    };
    ensureButtons();
    new MutationObserver(() => { ensureButtons(); initFitGauges(); }).observe(grid, { childList: true, subtree: true });

    let selected = [];
    try { selected = JSON.parse(sessionStorage.getItem('hireco_compare_jobs') || '[]'); } catch (_) { selected = []; }

    grid.addEventListener('click', e => {
      const btn = e.target.closest('.compare-job-btn');
      if (!btn) return;
      e.preventDefault();
      const card = btn.closest('.job-card-modern, .job-card');
      if (!card) return;
      const job = cardData(card);
      const i = selected.findIndex(j => j.uid === job.uid);
      if (i >= 0) selected.splice(i, 1);
      else if (selected.length >= 3) { toast('Compare limit', 'You can compare up to 3 jobs', 'warning'); return; }
      else selected.push(job);
      const added = i < 0;
      btn.classList.toggle('on', added);
      btn.title = added ? 'Remove from compare' : 'Add to compare';
      btn.setAttribute('aria-label', btn.title);
      btn.setAttribute('data-tip', added ? 'Remove from comparison' : 'Compare up to 3 jobs');
      $('span', btn) && ($('span', btn).textContent = added ? 'Added' : 'Compare');
      sessionStorage.setItem('hireco_compare_jobs', JSON.stringify(selected));
      toast(i < 0 ? 'Added to compare' : 'Removed', `${selected.length} of 3 selected`, 'success');
    });
  }

  /* ---------------- Sticky search ---------------- */
  function initStickySearch() {
    const bar = $('#sticky-search');
    if (!bar) return;
    const hero = $('.hero-v3, .hero');
    const threshold = () => (hero ? hero.offsetHeight - 160 : 420);
    const onScroll = () => bar.classList.toggle('show', window.scrollY > threshold());
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
    $('#sticky-search-form')?.addEventListener('submit', e => {
      e.preventDefault();
      const q = $('#sticky-q')?.value.trim() || '';
      const loc = $('#sticky-location')?.value.trim() || '';
      const p = new URLSearchParams();
      if (q) p.set('q', q);
      if (loc) p.set('location', loc);
      window.location.href = '/' + (p.toString() ? '?' + p : '');
    });
  }

  /* ---------------- Mobile bottom nav ---------------- */
  function initBottomNav() {
    const more = $('#bottom-nav-more');
    more?.addEventListener('click', () => $('#mobile-menu-btn')?.click());
    if (window.matchMedia('(display-mode: standalone)').matches) document.body.classList.add('pwa-mode');
  }

  /* ---------------- Resume match wizard ---------------- */
  function initResumeWizard() {
    const wizard = $('#resume-wizard');
    if (!wizard) return;

    const steps = $$('.wizard-step', wizard);
    const panels = $$('.wizard-panel', wizard);
    const progress = $('.wizard-progress > div', wizard);
    let current = 1;
    let resumeId = sessionStorage.getItem('hireco_resume_id') || '';

    const go = (step, scroll = true) => {
      current = step;
      steps.forEach((s, i) => {
        s.classList.toggle('active', i + 1 === step);
        s.classList.toggle('done', i + 1 < step);
      });
      panels.forEach(p => p.classList.toggle('active', p.dataset.step === String(step)));
      if (progress) progress.style.width = `${(step / 3) * 100}%`;
      if (scroll) wizard.scrollIntoView({ behavior: 'smooth', block: 'start' });
    };

    $$('[data-goto]', wizard).forEach(b => b.addEventListener('click', () => go(Number(b.dataset.goto))));

    const fileInput = $('#wizard-file');
    const dropzone = $('#wizard-dropzone');
    dropzone?.addEventListener('click', () => fileInput?.click());
    dropzone?.addEventListener('dragover', e => { e.preventDefault(); dropzone.classList.add('dragover'); });
    dropzone?.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
    dropzone?.addEventListener('drop', e => {
      e.preventDefault(); dropzone.classList.remove('dragover');
      if (e.dataTransfer.files.length && fileInput) { fileInput.files = e.dataTransfer.files; upload(); }
    });
    fileInput?.addEventListener('change', () => { if (fileInput.files.length) upload(); });

    async function upload() {
      if (!fileInput?.files?.length) return;
      const status = $('#wizard-upload-status');
      if (status) status.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Reading your resume…';
      const fd = new FormData();
      fd.append('file', fileInput.files[0]);
      try {
        const res = await fetch('/api/resume/upload', { method: 'POST', body: fd });
        const data = await res.json();
        if (!res.ok || !data.success) throw new Error(data.detail || data.message || 'Upload failed');
        resumeId = data.resume_id;
        sessionStorage.setItem('hireco_resume_id', resumeId);
        $('#wizard-summary').innerHTML = `
          <div class="resume-summary">
            <div class="summary-chip"><i class="fa-solid fa-user-check"></i> ${esc(data.suggested_role || 'Role detected')}</div>
            <div class="summary-chip"><i class="fa-solid fa-briefcase"></i> ${esc(data.seniority || 'Seniority detected')}</div>
            <div class="summary-chip"><i class="fa-solid fa-clock"></i> ${esc(data.experience_years ?? 0)} years experience</div>
            <div class="summary-chip"><i class="fa-solid fa-list-check"></i> ${(data.skills || []).length} skills found</div>
          </div>
          <div class="match-tags">${(data.skills || []).slice(0, 14).map(s => `<span class="t have">${esc(s)}</span>`).join('')}</div>`;
        if (status) status.textContent = 'Resume ready. Let’s find your matches.';
        go(2);
      } catch (err) {
        if (status) status.textContent = err.message || 'Upload failed';
        toast('Upload failed', err.message || 'Please try again', 'error');
      }
    }

    $('#wizard-find')?.addEventListener('click', async () => {
      if (!resumeId) { toast('Resume needed', 'Upload a resume first', 'warning'); return; }
      const btn = $('#wizard-find');
      btn.disabled = true;
      btn.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin mr-2"></i> Scoring jobs…';
      const topN = Number($('#wizard-topn')?.value || 20);
      try {
        const res = await fetch(`/api/resume/match-jobs?resume_id=${encodeURIComponent(resumeId)}&user_id=1&top_n=${topN}`);
        const data = await res.json();
        if (!res.ok || !data.success) throw new Error(data.detail || 'Matching failed');
        renderMatches(data.results || []);
        go(3);
      } catch (err) {
        toast('Matching failed', err.message || 'Please try again', 'error');
      } finally {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles mr-2"></i> Find My Matches';
      }
    });

    function renderMatches(results) {
      const box = $('#wizard-results');
      $('#wizard-result-count').textContent = `${results.length} matched ${results.length === 1 ? 'role' : 'roles'}`;
      if (!results.length) {
        box.innerHTML = '<div class="empty-state"><h3 class="empty-state-title">No matches yet</h3><p class="empty-state-message">Try a different resume or broaden your skills.</p></div>';
        return;
      }
      box.innerHTML = results.map(r => {
        const pct = Math.round(Number(r.fit_score) || 0);
        const color = pct >= 70 ? 'var(--color-success)' : pct >= 40 ? 'var(--color-primary)' : '#f59e0b';
        return `<article class="match-result">
          <div class="fit-gauge" style="--pct:${pct};--fit-color:${color}" aria-label="${pct}% fit"><span>${pct}</span></div>
          <div>
            <h4>${esc(r.job_title || 'Untitled role')}</h4>
            <div class="co">${esc(r.company || 'Unknown company')}${r.location ? ' · ' + esc(r.location) : ''}</div>
            <div class="match-tags">
              ${(r.matched_skills || []).slice(0, 6).map(s => `<span class="t have">${esc(s)}</span>`).join('')}
              ${(r.missing_skills || []).slice(0, 4).map(s => `<span class="t miss">+ ${esc(s)}</span>`).join('')}
            </div>
          </div>
          ${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener" class="btn btn-primary btn-sm"><i class="fa-solid fa-arrow-up-right-from-square ml-1"></i> View</a>` : ''}
        </article>`;
      }).join('');
    }

    if (resumeId) {
      const hint = $('#wizard-resume-hint');
      if (hint) {
        hint.innerHTML = 'You already have a resume ready. <button type="button" class="btn-link" data-goto="2">Continue to matches →</button>';
        $('[data-goto="2"]', hint)?.addEventListener('click', () => go(2));
      }
    }
    go(1, false);
  }

  /* ---------------- Boot ---------------- */
  const boot = () => {
    initFitGauges();
    initSalaryCharts();
    initKanban();
    initGridCompare();
    initStickySearch();
    initBottomNav();
    initResumeWizard();
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
