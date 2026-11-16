/**
 * Hireco Community Feed - Enhanced Interactive JavaScript
 * Features: View modes, sorting, filtering, infinite scroll, save/track/share, compare, toasts
 */

(function() {
  'use strict';

  // ============ STATE MANAGEMENT ============
  const state = {
    viewMode: 'grid',
    sortMode: 'newest',
    activeTab: 'all',
    currentPage: 1,
    totalPages: 1,
    isLoading: false,
    savedJobs: new Set(),
    trackedJobs: new Set(),
    compareJobs: [],
    maxCompare: 4,
    jobsData: [],
    originalJobs: [],
  };

  // ============ DOM ELEMENTS ============
  const elements = {
    jobGrid: document.querySelector('.job-grid'),
    viewButtons: document.querySelectorAll('.view-btn'),
    sortSelect: document.getElementById('sort-select'),
    tabs: document.querySelectorAll('.tab[data-tab]'),
    filterToggle: document.getElementById('filter-toggle'),
    filterForm: document.getElementById('filter-form'),
    loadMoreBtn: document.getElementById('load-more-btn'),
    loadingSpinner: document.getElementById('loading-spinner'),
    filterFormEl: document.getElementById('feed-filter-form'),
    searchInput: document.getElementById('search-input'),
    resultsCount: document.querySelector('[role="toolbar"] .fs-sm'),
    compareBar: null,
    compareBarItems: null,
    compareBarCount: null,
    toastContainer: null,
  };

  // ============ INITIALIZATION ============
  function init() {
    cacheElements();
    restoreState();
    bindEvents();
    initializeToasts();
    initializeCompareBar();
    applyViewMode(state.viewMode);
    applySort(state.sortMode);
    updateActiveTab(state.activeTab);
    updateResultsCount();
    observeInfiniteScroll();
    console.log('[Feed] Initialized successfully');
  }

  function cacheElements() {
    elements.jobGrid = document.querySelector('.job-grid');
    elements.viewButtons = document.querySelectorAll('.view-btn');
    elements.sortSelect = document.getElementById('sort-select');
    elements.tabs = document.querySelectorAll('.tab[data-tab]');
    elements.filterToggle = document.getElementById('filter-toggle');
    elements.filterForm = document.getElementById('filter-form');
    elements.loadMoreBtn = document.getElementById('load-more-btn');
    elements.loadingSpinner = document.getElementById('loading-spinner');
    elements.filterFormEl = document.getElementById('feed-filter-form');
    elements.searchInput = document.getElementById('search-input');
    elements.resultsCount = document.querySelector('[role="toolbar"] .fs-sm');
    
    // Extract job data from DOM
    if (elements.jobGrid) {
      const cards = elements.jobGrid.querySelectorAll('.job-card');
      state.jobsData = Array.from(cards).map(card => extractJobData(card));
      state.originalJobs = [...state.jobsData];
    }
  }

  function extractJobData(card) {
    return {
      uid: card.dataset.jobUid,
      title: card.querySelector('.job-link')?.textContent?.trim() || '',
      company: card.querySelector('.company-link')?.textContent?.trim() || card.querySelector('.job-card-company')?.textContent?.trim() || '',
      category: card.dataset.category || '',
      workMode: card.dataset.workMode || '',
      jobType: card.dataset.jobType || '',
      verified: card.dataset.verified === 'true',
      promoted: card.dataset.promoted === 'true',
      companyName: card.dataset.company || '',
      salaryMin: parseInt(card.dataset.salaryMin) || 0,
      salaryMax: parseInt(card.dataset.salaryMax) || 0,
      experienceMin: parseInt(card.dataset.experienceMin) || 0,
      experienceMax: parseInt(card.dataset.experienceMax) || 0,
      postedDate: card.dataset.postedDate || '',
      postedAgo: card.dataset.postedAgo || '',
      applicationCount: parseInt(card.dataset.applicationCount) || 0,
      responseRate: parseInt(card.dataset.responseRate) || 0,
      skills: (card.dataset.skills || '').split(',').filter(s => s),
      element: card,
      url: card.querySelector('.job-link')?.href || '',
    };
  }

  // ============ STATE PERSISTENCE ============
  function restoreState() {
    try {
      const saved = JSON.parse(localStorage.getItem('hireco_feed_state') || '{}');
      state.viewMode = saved.viewMode || 'grid';
      state.sortMode = saved.sortMode || 'newest';
      state.activeTab = saved.activeTab || 'all';
      state.savedJobs = new Set(saved.savedJobs || []);
      state.trackedJobs = new Set(saved.trackedJobs || []);
      state.compareJobs = saved.compareJobs || [];
      
      // Update UI to match restored state
      updateSaveButtons();
      updateTrackButtons();
      updateCompareBar();
    } catch (e) {
      console.warn('[Feed] Failed to restore state:', e);
    }
  }

  function saveState() {
    try {
      localStorage.setItem('hireco_feed_state', JSON.stringify({
        viewMode: state.viewMode,
        sortMode: state.sortMode,
        activeTab: state.activeTab,
        savedJobs: Array.from(state.savedJobs),
        trackedJobs: Array.from(state.trackedJobs),
        compareJobs: state.compareJobs,
      }));
    } catch (e) {
      console.warn('[Feed] Failed to save state:', e);
    }
  }

  // ============ EVENT BINDING ============
  function bindEvents() {
    // View mode buttons
    elements.viewButtons.forEach(btn => {
      btn.addEventListener('click', () => {
        const mode = btn.dataset.view;
        if (mode && mode !== state.viewMode) {
          setViewMode(mode);
        }
      });
    });

    // Sort select
    if (elements.sortSelect) {
      elements.sortSelect.addEventListener('change', (e) => {
        setSortMode(e.target.value);
      });
    }

    // Tabs
    elements.tabs.forEach(tab => {
      tab.addEventListener('click', () => {
        const tabValue = tab.dataset.tab;
        if (tabValue && tabValue !== state.activeTab) {
          setActiveTab(tabValue);
        }
      });
    });

    // Filter toggle
    if (elements.filterToggle && elements.filterForm) {
      elements.filterToggle.addEventListener('click', () => {
        const expanded = elements.filterToggle.getAttribute('aria-expanded') === 'true';
        elements.filterToggle.setAttribute('aria-expanded', !expanded);
        elements.filterForm.classList.toggle('collapsed', expanded);
        elements.filterToggle.innerHTML = expanded 
          ? '<i class="fa-solid fa-chevron-down" aria-hidden="true"></i> Expand'
          : '<i class="fa-solid fa-chevron-up" aria-hidden="true"></i> Collapse';
      });
    }

    // Load more button
    if (elements.loadMoreBtn) {
      elements.loadMoreBtn.addEventListener('click', loadMoreJobs);
    }

    // Form submission (for filter persistence)
    if (elements.filterFormEl) {
      elements.filterFormEl.addEventListener('submit', (e) => {
        // Let form submit naturally, but save scroll position
        sessionStorage.setItem('feed_scroll', window.scrollY);
      });
    }

    // Job card delegation events
    if (elements.jobGrid) {
      elements.jobGrid.addEventListener('click', handleJobCardClick);
    }

    // Expand description buttons
    document.addEventListener('click', (e) => {
      if (e.target.closest('.expand-desc-btn')) {
        toggleDescription(e.target.closest('.expand-desc-btn'));
      }
      if (e.target.closest('.show-all-skills')) {
        showSkillsModal(e.target.closest('.show-all-skills'));
      }
      if (e.target.closest('.skills-modal-close') || e.target.closest('.skills-modal-overlay')) {
        closeSkillsModal(e.target.closest('.skills-modal-overlay'));
      }
    });

    // Keyboard navigation
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        closeAllModals();
      }
    });

    // Restore scroll position
    const savedScroll = sessionStorage.getItem('feed_scroll');
    if (savedScroll) {
      window.scrollTo(0, parseInt(savedScroll));
      sessionStorage.removeItem('feed_scroll');
    }

    // Before unload - save state
    window.addEventListener('beforeunload', saveState);
  }

  // ============ JOB CARD INTERACTIONS ============
  function handleJobCardClick(e) {
    const card = e.target.closest('.job-card');
    if (!card) return;

    const jobUid = card.dataset.jobUid;
    if (!jobUid) return;

    // Save button
    if (e.target.closest('.save-job-btn')) {
      e.preventDefault();
      e.stopPropagation();
      toggleSaveJob(jobUid, card);
      return;
    }

    // Track button
    if (e.target.closest('.track-job-btn')) {
      e.preventDefault();
      e.stopPropagation();
      toggleTrackJob(jobUid, card);
      return;
    }

    // Share button
    if (e.target.closest('.share-job-btn')) {
      e.preventDefault();
      e.stopPropagation();
      shareJob(jobUid, card);
      return;
    }

    // Compare button
    if (e.target.closest('.compare-job-btn')) {
      e.preventDefault();
      e.stopPropagation();
      toggleCompareJob(jobUid, card);
      return;
    }
  }

  function toggleSaveJob(jobUid, card) {
    const btn = card.querySelector('.save-job-btn');
    const icon = btn?.querySelector('i');
    const text = btn?.querySelector('.btn-text');
    
    if (state.savedJobs.has(jobUid)) {
      state.savedJobs.delete(jobUid);
      btn?.setAttribute('aria-label', 'Save job');
      btn?.setAttribute('title', 'Save job');
      icon?.classList.replace('fa-solid', 'fa-regular');
      if (text) text.textContent = 'Save';
      showToast('Removed from saved jobs', 'info');
    } else {
      state.savedJobs.add(jobUid);
      btn?.setAttribute('aria-label', 'Unsave job');
      btn?.setAttribute('title', 'Unsave job');
      icon?.classList.replace('fa-regular', 'fa-solid');
      if (text) text.textContent = 'Saved';
      showToast('Job saved successfully!', 'success');
    }
    saveState();
    syncSaveStatus(jobUid);
  }

  function toggleTrackJob(jobUid, card) {
    const btn = card.querySelector('.track-job-btn');
    const icon = btn?.querySelector('i');
    const text = btn?.querySelector('.btn-text');
    
    if (state.trackedJobs.has(jobUid)) {
      state.trackedJobs.delete(jobUid);
      btn?.setAttribute('aria-label', 'Track application');
      btn?.setAttribute('title', 'Track application');
      icon?.classList.replace('fa-solid', 'fa-regular');
      if (text) text.textContent = 'Track';
      showToast('Removed from application tracker', 'info');
    } else {
      state.trackedJobs.add(jobUid);
      btn?.setAttribute('aria-label', 'Untrack application');
      btn?.setAttribute('title', 'Untrack application');
      icon?.classList.replace('fa-regular', 'fa-solid');
      if (text) text.textContent = 'Tracking';
      showToast('Added to application tracker!', 'success');
    }
    saveState();
  }

  function shareJob(jobUid, card) {
    const job = state.jobsData.find(j => j.uid === jobUid);
    if (!job) return;

    const shareUrl = job.url || window.location.origin + '/job/' + jobUid;
    const shareTitle = `${job.title} at ${job.company}`;
    const shareText = `Check out this job: ${shareTitle}`;

    // Try Web Share API first
    if (navigator.share) {
      navigator.share({
        title: shareTitle,
        text: shareText,
        url: shareUrl,
      }).catch(err => {
        if (err.name !== 'AbortError') {
          fallbackShare(shareUrl, shareTitle);
        }
      });
      return;
    }

    fallbackShare(shareUrl, shareTitle);
  }

  function fallbackShare(url, title) {
    // Create share modal
    const modal = createShareModal(url, title);
    document.body.appendChild(modal);
    requestAnimationFrame(() => modal.classList.add('active'));
  }

  function createShareModal(url, title) {
    const modal = document.createElement('div');
    modal.className = 'share-modal';
    modal.innerHTML = `
      <div class="share-modal-content">
        <div class="share-modal-header">
          <h3 class="share-modal-title">Share "${escapeHtml(title)}"</h3>
          <button type="button" class="share-modal-close" aria-label="Close"><i class="fa-solid fa-xmark"></i></button>
        </div>
        <div class="share-options">
          <button type="button" class="share-option" data-platform="linkedin"><i class="fa-brands fa-linkedin"></i> LinkedIn</button>
          <button type="button" class="share-option" data-platform="twitter"><i class="fa-brands fa-twitter"></i> Twitter</button>
          <button type="button" class="share-option" data-platform="email"><i class="fa-solid fa-envelope"></i> Email</button>
          <button type="button" class="share-option" data-platform="copy"><i class="fa-solid fa-link"></i> Copy Link</button>
        </div>
        <div class="share-link-section">
          <label class="share-link-label">Direct Link</label>
          <div class="share-link-input">
            <input type="text" value="${escapeHtml(url)}" readonly aria-label="Job link">
            <button type="button" class="btn btn-sm btn-primary copy-link-btn"><i class="fa-solid fa-copy"></i></button>
          </div>
        </div>
      </div>
    `;

    // Close handlers
    modal.querySelector('.share-modal-close').addEventListener('click', () => closeShareModal(modal));
    modal.addEventListener('click', (e) => { if (e.target === modal) closeShareModal(modal); });
    
    // Platform share handlers
    modal.querySelectorAll('.share-option').forEach(btn => {
      btn.addEventListener('click', () => handlePlatformShare(btn.dataset.platform, url, title, modal));
    });

    modal.querySelector('.copy-link-btn').addEventListener('click', () => copyToClipboard(url, modal));

    return modal;
  }

  function closeShareModal(modal) {
    modal.classList.remove('active');
    setTimeout(() => modal.remove(), 200);
  }

  function handlePlatformShare(platform, url, title, modal) {
    let shareUrl = '';
    const encodedUrl = encodeURIComponent(url);
    const encodedTitle = encodeURIComponent(title);

    switch (platform) {
      case 'linkedin':
        shareUrl = `https://www.linkedin.com/sharing/share-offsite/?url=${encodedUrl}`;
        break;
      case 'twitter':
        shareUrl = `https://twitter.com/intent/tweet?text=${encodedTitle}&url=${encodedUrl}`;
        break;
      case 'email':
        shareUrl = `mailto:?subject=${encodedTitle}&body=${encodeURIComponent('Check out this job: ' + url)}`;
        break;
      case 'copy':
        copyToClipboard(url, modal);
        return;
    }

    if (shareUrl) {
      window.open(shareUrl, '_blank', 'width=600,height=400');
      closeShareModal(modal);
      showToast('Opening share dialog...', 'info');
    }
  }

  function copyToClipboard(text, modal) {
    navigator.clipboard.writeText(text).then(() => {
      showToast('Link copied to clipboard!', 'success');
      if (modal) closeShareModal(modal);
    }).catch(() => {
      showToast('Failed to copy link', 'error');
    });
  }

  function toggleCompareJob(jobUid, card) {
    const job = state.jobsData.find(j => j.uid === jobUid);
    if (!job) return;

    const index = state.compareJobs.findIndex(j => j.uid === jobUid);
    const btn = card.querySelector('.compare-job-btn');
    const icon = btn?.querySelector('i');
    const text = btn?.querySelector('.btn-text');

    if (index >= 0) {
      // Remove from compare
      state.compareJobs.splice(index, 1);
      btn?.classList.remove('active');
      btn?.setAttribute('aria-label', 'Add to compare');
      btn?.setAttribute('title', 'Add to compare');
      icon?.classList.replace('fa-solid', 'fa-regular');
      if (text) text.textContent = 'Compare';
      showToast('Removed from comparison', 'info');
    } else {
      // Add to compare
      if (state.compareJobs.length >= state.maxCompare) {
        showToast(`You can compare up to ${state.maxCompare} jobs at a time`, 'warning');
        return;
      }
      state.compareJobs.push(job);
      btn?.classList.add('active');
      btn?.setAttribute('aria-label', 'Remove from compare');
      btn?.setAttribute('title', 'Remove from compare');
      icon?.classList.replace('fa-regular', 'fa-solid');
      if (text) text.textContent = 'Comparing';
      showToast('Added to comparison', 'success');
    }
    saveState();
    updateCompareBar();
  }

  function updateCompareBar() {
    if (!elements.compareBar) return;

    const count = state.compareJobs.length;
    elements.compareBar.classList.toggle('visible', count > 0);

    if (elements.compareBarItems) {
      elements.compareBarItems.innerHTML = state.compareJobs.map(job => `
        <div class="compare-bar-item" data-uid="${job.uid}">
          ${escapeHtml(job.title)} at ${escapeHtml(job.company)}
          <button type="button" aria-label="Remove ${escapeHtml(job.title)} from comparison"><i class="fa-solid fa-xmark"></i></button>
        </div>
      `).join('');

      // Add remove handlers
      elements.compareBarItems.querySelectorAll('button').forEach(btn => {
        btn.addEventListener('click', (e) => {
          const uid = e.target.closest('.compare-bar-item')?.dataset.uid;
          if (uid) removeFromCompare(uid);
        });
      });
    }

    if (elements.compareBarCount) {
      elements.compareBarCount.textContent = count;
    }
  }

  function removeFromCompare(jobUid) {
    const index = state.compareJobs.findIndex(j => j.uid === jobUid);
    if (index >= 0) {
      state.compareJobs.splice(index, 1);
      saveState();
      updateCompareBar();
      
      // Update button state on card
      const card = elements.jobGrid?.querySelector(`[data-job-uid="${jobUid}"]`);
      const btn = card?.querySelector('.compare-job-btn');
      const icon = btn?.querySelector('i');
      const text = btn?.querySelector('.btn-text');
      btn?.classList.remove('active');
      icon?.classList.replace('fa-solid', 'fa-regular');
      if (text) text.textContent = 'Compare';
    }
  }

  function initializeCompareBar() {
    // Create compare bar if not exists
    if (!document.querySelector('.compare-bar')) {
      const bar = document.createElement('div');
      bar.className = 'compare-bar';
      bar.innerHTML = `
        <div class="compare-bar-content">
          <div class="compare-bar-items" aria-label="Jobs in comparison"></div>
          <div class="compare-bar-actions">
            <button type="button" class="btn btn-outline btn-sm" id="clear-compare"><i class="fa-solid fa-trash me-1"></i> Clear All</button>
            <button type="button" class="btn btn-primary btn-sm" id="do-compare"><i class="fa-solid fa-scale-balanced me-1"></i> Compare (<span id="compare-count">0</span>)</button>
          </div>
        </div>
      `;
      document.body.appendChild(bar);
      elements.compareBar = bar;
      elements.compareBarItems = bar.querySelector('.compare-bar-items');
      elements.compareBarCount = bar.querySelector('#compare-count');

      bar.querySelector('#clear-compare').addEventListener('click', clearCompare);
      bar.querySelector('#do-compare').addEventListener('click', openCompareView);
    } else {
      elements.compareBar = document.querySelector('.compare-bar');
      elements.compareBarItems = elements.compareBar.querySelector('.compare-bar-items');
      elements.compareBarCount = elements.compareBar.querySelector('#compare-count');
    }

    updateCompareBar();
  }

  function clearCompare() {
    state.compareJobs.forEach(job => {
      const card = elements.jobGrid?.querySelector(`[data-job-uid="${job.uid}"]`);
      const btn = card?.querySelector('.compare-job-btn');
      const icon = btn?.querySelector('i');
      const text = btn?.querySelector('.btn-text');
      btn?.classList.remove('active');
      icon?.classList.replace('fa-solid', 'fa-regular');
      if (text) text.textContent = 'Compare';
    });
    state.compareJobs = [];
    saveState();
    updateCompareBar();
    showToast('Comparison cleared', 'info');
  }

  function openCompareView() {
    if (state.compareJobs.length < 2) {
      showToast('Select at least 2 jobs to compare', 'warning');
      return;
    }
    // Store comparison data and navigate
    sessionStorage.setItem('hireco_compare_jobs', JSON.stringify(state.compareJobs.map(j => ({
      uid: j.uid,
      title: j.title,
      company: j.company,
      url: j.url,
    }))));
    window.location.href = '/compare-jobs';
  }

  // ============ VIEW MODE ============
  function setViewMode(mode) {
    state.viewMode = mode;
    applyViewMode(mode);
    saveState();
    showToast(`${mode.charAt(0).toUpperCase() + mode.slice(1)} view activated`, 'info');
  }

  function applyViewMode(mode) {
    if (!elements.jobGrid) return;
    elements.jobGrid.dataset.view = mode;

    elements.viewButtons.forEach(btn => {
      const isActive = btn.dataset.view === mode;
      btn.classList.toggle('active', isActive);
      btn.setAttribute('aria-pressed', isActive);
    });
  }

  // ============ SORTING ============
  function setSortMode(mode) {
    state.sortMode = mode;
    applySort(mode);
    saveState();
    showToast(`Sorted by ${getSortLabel(mode)}`, 'info');
  }

  function getSortLabel(mode) {
    const labels = {
      newest: 'Newest First',
      oldest: 'Oldest First',
      salary_desc: 'Salary: High to Low',
      salary_asc: 'Salary: Low to High',
      company: 'Company A-Z',
      verified: 'Verified First',
    };
    return labels[mode] || mode;
  }

  function applySort(mode) {
    if (!elements.jobGrid) return;

    const cards = Array.from(elements.jobGrid.querySelectorAll('.job-card'));
    
    cards.sort((a, b) => {
      const jobA = extractJobData(a);
      const jobB = extractJobData(b);

      switch (mode) {
        case 'newest':
          return comparePostedDate(jobB, jobA);
        case 'oldest':
          return comparePostedDate(jobA, jobB);
        case 'salary_desc':
          return (jobB.salaryMax || jobB.salaryMin) - (jobA.salaryMax || jobA.salaryMin);
        case 'salary_asc':
          return (jobA.salaryMin || jobA.salaryMax) - (jobB.salaryMin || jobB.salaryMax);
        case 'company':
          return jobA.company.localeCompare(jobB.company);
        case 'verified':
          return (jobB.verified === jobA.verified) ? 0 : jobB.verified ? 1 : -1;
        default:
          return 0;
      }
    });

    // Re-append in sorted order with stagger animation
    cards.forEach((card, index) => {
      card.style.animationDelay = `${index * 30}ms`;
      card.style.opacity = '0';
      card.style.transform = 'translateY(10px)';
      elements.jobGrid.appendChild(card);
      // Trigger reflow
      card.offsetHeight;
      card.style.opacity = '';
      card.style.transform = '';
    });

    // Update sort select
    if (elements.sortSelect) {
      elements.sortSelect.value = mode;
    }
  }

  function comparePostedDate(a, b) {
    // Try postedAgo first (relative time)
    if (a.postedAgo && b.postedAgo) {
      return parseRelativeTime(b.postedAgo) - parseRelativeTime(a.postedAgo);
    }
    // Fallback to postedDate
    if (a.postedDate && b.postedDate) {
      return new Date(b.postedDate) - new Date(a.postedDate);
    }
    return 0;
  }

  function parseRelativeTime(str) {
    const match = str.match(/(\d+)\s*(day|week|month|hour|min)/i);
    if (!match) return 0;
    const value = parseInt(match[1]);
    const unit = match[2].toLowerCase();
    const multipliers = { min: 1, hour: 60, day: 1440, week: 10080, month: 43200 };
    return value * (multipliers[unit] || 1);
  }

  // ============ TABS ============
  function setActiveTab(tab) {
    state.activeTab = tab;
    updateActiveTab(tab);
    saveState();
    filterJobsByTab(tab);
  }

  function updateActiveTab(tab) {
    elements.tabs.forEach(t => {
      const isActive = t.dataset.tab === tab;
      t.classList.toggle('active', isActive);
      t.setAttribute('aria-selected', isActive);
    });
  }

  function filterJobsByTab(tab) {
    if (!elements.jobGrid) return;

    const cards = elements.jobGrid.querySelectorAll('.job-card');
    let visibleCount = 0;

    cards.forEach(card => {
      const verified = card.dataset.verified === 'true';
      const workMode = card.dataset.workMode;
      let show = true;

      switch (tab) {
        case 'verified':
          show = verified;
          break;
        case 'remote':
          show = workMode === 'remote';
          break;
        case 'promoted':
          show = card.dataset.promoted === 'true';
          break;
        case 'saved':
          show = state.savedJobs.has(card.dataset.jobUid);
          break;
        default: // 'all'
          show = true;
      }

      card.style.display = show ? '' : 'none';
      if (show) visibleCount++;
    });

    updateResultsCount(visibleCount);
    updateLoadMoreVisibility();
  }

  // ============ INFINITE SCROLL / LOAD MORE ============
  function observeInfiniteScroll() {
    if (!elements.loadMoreBtn) return;

    const observer = new IntersectionObserver((entries) => {
      entries.forEach(entry => {
        if (entry.isIntersecting && !state.isLoading && state.currentPage < state.totalPages) {
          loadMoreJobs();
        }
      });
    }, { rootMargin: '200px' });

    observer.observe(elements.loadMoreBtn);
  }

  async function loadMoreJobs() {
    if (state.isLoading || state.currentPage >= state.totalPages) return;

    state.isLoading = true;
    elements.loadMoreBtn.style.display = 'none';
    elements.loadingSpinner.style.display = 'flex';

    try {
      const params = new URLSearchParams(window.location.search);
      params.set('page', state.currentPage + 1);

      const response = await fetch(`${window.location.pathname}?${params}`, {
        headers: { 'X-Requested-With': 'XMLHttpRequest' },
      });

      if (!response.ok) throw new Error('Failed to load more jobs');

      const html = await response.text();
      const parser = new DOMParser();
      const doc = parser.parseFromString(html, 'text/html');

      const newCards = doc.querySelectorAll('.job-card');
      const newPagination = doc.querySelector('.pagination');

      newCards.forEach((card, index) => {
        card.style.animationDelay = `${index * 30}ms`;
        card.style.opacity = '0';
        card.style.transform = 'translateY(10px)';
        elements.jobGrid.appendChild(card);
        card.offsetHeight;
        card.style.opacity = '';
        card.style.transform = '';
        
        // Extract and store job data
        state.jobsData.push(extractJobData(card));
      });

      // Update pagination info
      if (newPagination) {
        const pageInfo = newPagination.dataset;
        state.currentPage = parseInt(pageInfo.currentPage) || state.currentPage;
        state.totalPages = parseInt(pageInfo.totalPages) || state.totalPages;
      } else {
        state.currentPage++;
      }

      // Re-apply current tab filter
      filterJobsByTab(state.activeTab);
      updateResultsCount();

    } catch (error) {
      console.error('[Feed] Load more failed:', error);
      showToast('Failed to load more jobs', 'error');
    } finally {
      state.isLoading = false;
      elements.loadingSpinner.style.display = 'none';
      updateLoadMoreVisibility();
    }
  }

  function updateLoadMoreVisibility() {
    if (!elements.loadMoreBtn) return;
    const hasMore = state.currentPage < state.totalPages;
    const hasVisibleJobs = elements.jobGrid?.querySelector('.job-card:not([style*="display: none"])');
    elements.loadMoreBtn.style.display = (hasMore && hasVisibleJobs) ? 'inline-flex' : 'none';
  }

  // ============ RESULTS COUNT ============
  function updateResultsCount(count) {
    if (!elements.resultsCount) return;
    const visibleCards = elements.jobGrid?.querySelectorAll('.job-card:not([style*="display: none"])') || [];
    const actualCount = count !== undefined ? count : visibleCards.length;
    elements.resultsCount.textContent = `${actualCount} result${actualCount !== 1 ? 's' : ''}`;
  }

  // ============ SAVE/TRACK SYNC ============
  function updateSaveButtons() {
    state.savedJobs.forEach(jobUid => {
      const card = elements.jobGrid?.querySelector(`[data-job-uid="${jobUid}"]`);
      if (card) {
        const btn = card.querySelector('.save-job-btn');
        const icon = btn?.querySelector('i');
        const text = btn?.querySelector('.btn-text');
        btn?.setAttribute('aria-label', 'Unsave job');
        btn?.setAttribute('title', 'Unsave job');
        icon?.classList.replace('fa-regular', 'fa-solid');
        if (text) text.textContent = 'Saved';
      }
    });
  }

  function updateTrackButtons() {
    state.trackedJobs.forEach(jobUid => {
      const card = elements.jobGrid?.querySelector(`[data-job-uid="${jobUid}"]`);
      if (card) {
        const btn = card.querySelector('.track-job-btn');
        const icon = btn?.querySelector('i');
        const text = btn?.querySelector('.btn-text');
        btn?.setAttribute('aria-label', 'Untrack application');
        btn?.setAttribute('title', 'Untrack application');
        icon?.classList.replace('fa-regular', 'fa-solid');
        if (text) text.textContent = 'Tracking';
      }
    });
  }

  function syncSaveStatus(jobUid) {
    // Could sync with server via API
    fetch('/api/save-job', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_id: jobUid, saved: state.savedJobs.has(jobUid) }),
    }).catch(() => {}); // Silent fail
  }

  // ============ DESCRIPTION TOGGLE ============
  function toggleDescription(btn) {
    const expanded = btn.getAttribute('aria-expanded') === 'true';
    const descContainer = btn.closest('.job-card-description');
    const preview = descContainer?.querySelector('.description-preview');
    const full = descContainer?.querySelector('.description-full');
    const icon = btn.querySelector('i');

    btn.setAttribute('aria-expanded', !expanded);
    
    if (expanded) {
      preview.style.display = '-webkit-box';
      full.hidden = true;
      btn.innerHTML = '<i class="fa-solid fa-chevron-down" aria-hidden="true"></i> Show more';
    } else {
      preview.style.display = 'block';
      full.hidden = false;
      btn.innerHTML = '<i class="fa-solid fa-chevron-up" aria-hidden="true"></i> Show less';
    }
  }

  // ============ SKILLS MODAL ============
  function showSkillsModal(btn) {
    const jobUid = btn.dataset.jobUid;
    const modal = document.getElementById(`skills-modal-${jobUid}`);
    if (modal) {
      modal.hidden = false;
      requestAnimationFrame(() => modal.classList.add('active'));
      document.body.style.overflow = 'hidden';
    }
  }

  function closeSkillsModal(overlay) {
    if (overlay) {
      overlay.classList.remove('active');
      setTimeout(() => {
        overlay.hidden = true;
        document.body.style.overflow = '';
      }, 200);
    }
  }

  function closeAllModals() {
    document.querySelectorAll('.skills-modal-overlay:not([hidden]), .share-modal.active').forEach(modal => {
      if (modal.classList.contains('share-modal')) {
        modal.classList.remove('active');
        setTimeout(() => modal.remove(), 200);
      } else {
        modal.classList.remove('active');
        setTimeout(() => { modal.hidden = true; document.body.style.overflow = ''; }, 200);
      }
    });
  }

  // ============ TOAST NOTIFICATIONS ============
  function initializeToasts() {
    if (!document.querySelector('.toast-container')) {
      const container = document.createElement('div');
      container.className = 'toast-container';
      container.setAttribute('role', 'region');
      container.setAttribute('aria-label', 'Notifications');
      container.setAttribute('aria-live', 'polite');
      document.body.appendChild(container);
      elements.toastContainer = container;
    } else {
      elements.toastContainer = document.querySelector('.toast-container');
    }
  }

  function showToast(message, type = 'info', title = '') {
    if (!elements.toastContainer) initializeToasts();

    const icons = {
      success: 'fa-check-circle',
      error: 'fa-circle-exclamation',
      warning: 'fa-triangle-exclamation',
      info: 'fa-circle-info',
    };

    const titles = {
      success: 'Success',
      error: 'Error',
      warning: 'Warning',
      info: 'Info',
    };

    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    toast.setAttribute('role', 'alert');
    toast.innerHTML = `
      <div class="toast-icon"><i class="fa-solid ${icons[type]}" aria-hidden="true"></i></div>
      <div class="toast-content">
        ${title ? `<div class="toast-title">${escapeHtml(title)}</div>` : ''}
        <div class="toast-message">${escapeHtml(message)}</div>
      </div>
      <button type="button" class="toast-close" aria-label="Dismiss"><i class="fa-solid fa-xmark" aria-hidden="true"></i></button>
    `;

    toast.querySelector('.toast-close').addEventListener('click', () => removeToast(toast));
    elements.toastContainer.appendChild(toast);

    // Auto-dismiss after 5 seconds
    setTimeout(() => removeToast(toast), 5000);
  }

  function removeToast(toast) {
    toast.style.animation = 'slideInRight 0.3s ease reverse';
    setTimeout(() => toast.remove(), 300);
  }

  // ============ UTILITY FUNCTIONS ============
  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  // ============ EXPORT FOR DEBUGGING ============
  window.HirecoFeed = {
    state,
    elements,
    showToast,
    setViewMode,
    setSortMode,
    setActiveTab,
    loadMoreJobs,
  };

  // ============ INIT ============
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();