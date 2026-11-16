/**
 * Hireco Feed Page JavaScript
 * Handles filtering, sorting, view modes, save/track/share actions, infinite scroll
 */
(function() {
  'use strict';

  // ===== STATE MANAGEMENT =====
  const FeedState = {
    currentView: 'grid',
    currentSort: 'newest',
    currentTab: 'all',
    jobs: [],
    filteredJobs: [],
    displayedCount: 0,
    jobsPerPage: 12,
    isLoading: false,
    hasMore: true,
    activeFilters: {}
  };

  // ===== DOM ELEMENTS =====
  const elements = {
    jobGrid: document.getElementById('job-grid'),
    loadMoreBtn: document.getElementById('load-more-btn'),
    loadingSpinner: document.getElementById('loading-spinner'),
    sortSelect: document.getElementById('sort-select'),
    viewButtons: document.querySelectorAll('.view-btn'),
    tabs: document.querySelectorAll('.tab[data-tab]'),
    filterToggle: document.getElementById('filter-toggle'),
    filterForm: document.getElementById('filter-form'),
    filterInputs: document.querySelectorAll('#feed-filter-form select, #feed-filter-form input[name="q"]'),
    searchInput: document.getElementById('search-input'),
    toastContainer: null
  };

  // ===== INITIALIZATION =====
  function init() {
    // Initialize toast container
    createToastContainer();
    
    // Parse initial state from DOM
    parseInitialState();
    
    // Setup event listeners
    setupEventListeners();
    
    // Initial render
    filterAndSortJobs();
    renderJobs();
    
    // Setup infinite scroll observer
    setupIntersectionObserver();
    
    // Setup keyboard shortcuts
    setupKeyboardShortcuts();
  }

  function createToastContainer() {
    if (!document.querySelector('.toast-container')) {
      const container = document.createElement('div');
      container.className = 'toast-container';
      document.body.appendChild(container);
      elements.toastContainer = container;
    } else {
      elements.toastContainer = document.querySelector('.toast-container');
    }
  }

  function parseInitialState() {
    // Get initial jobs from DOM
    const jobCards = document.querySelectorAll('.job-card');
    FeedState.jobs = Array.from(jobCards).map(card => ({
      element: card,
      uid: card.dataset.jobUid,
      category: card.dataset.category,
      workMode: card.dataset.workMode,
      jobType: card.dataset.jobType,
      verified: card.dataset.verified === 'true',
      promoted: card.dataset.promoted === 'true',
      company: card.dataset.company,
      salary: parseSalary(card.dataset.salary),
      postedDate: parseDate(card.dataset.postedDate),
      title: card.querySelector('.job-link')?.textContent || '',
      description: card.querySelector('.job-card-description')?.textContent || ''
    }));
    
    // Get active filters from URL
    const urlParams = new URLSearchParams(window.location.search);
    FeedState.activeFilters = {
      q: urlParams.get('q') || '',
      category: urlParams.get('category') || '',
      work_mode: urlParams.get('work_mode') || '',
      job_type: urlParams.get('job_type') || ''
    };
    
    // Get sort from URL or default
    FeedState.currentSort = urlParams.get('sort') || 'newest';
    if (elements.sortSelect) elements.sortSelect.value = FeedState.currentSort;
    
    // Get active tab
    const activeTab = document.querySelector('.tab.active');
    if (activeTab) FeedState.currentTab = activeTab.dataset.tab;
  }

  function parseSalary(salaryStr) {
    if (!salaryStr) return 0;
    // Extract numeric value from salary string (e.g., "₹12-18 LPA" -> 1800000)
    const matches = salaryStr.match(/[\d,.]+/g);
    if (!matches) return 0;
    const nums = matches.map(m => parseFloat(m.replace(/,/g, '')));
    const max = Math.max(...nums);
    // Assume LPA if no period specified
    return salaryStr.toLowerCase().includes('month') ? max * 100000 : max * 100000;
  }

  function parseDate(dateStr) {
    if (!dateStr) return 0;
    // Try to parse various date formats
    const date = new Date(dateStr);
    return isNaN(date.getTime()) ? 0 : date.getTime();
  }

  function setupEventListeners() {
    // Sort change
    elements.sortSelect?.addEventListener('change', handleSortChange);
    
    // View mode buttons
    elements.viewButtons.forEach(btn => {
      btn.addEventListener('click', () => handleViewChange(btn.dataset.view));
    });
    
    // Tab switching
    elements.tabs.forEach(tab => {
      tab.addEventListener('click', () => handleTabChange(tab.dataset.tab));
    });
    
    // Filter toggle
    elements.filterToggle?.addEventListener('click', toggleFilterPanel);
    
    // Form submit - prevent default for AJAX-like behavior
    const filterForm = document.getElementById('feed-filter-form');
    filterForm?.addEventListener('submit', handleFilterSubmit);
    
    // Real-time search with debounce
    let searchDebounce = null;
    elements.searchInput?.addEventListener('input', (e) => {
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(() => {
        FeedState.activeFilters.q = e.target.value;
        filterAndSortJobs();
        renderJobs();
      }, 300);
    });
    
    // Delegated event listeners for job actions
    elements.jobGrid?.addEventListener('click', handleJobAction);
    
    // Window scroll for infinite scroll fallback
    window.addEventListener('scroll', handleScroll);
  }

  function handleSortChange(e) {
    FeedState.currentSort = e.target.value;
    FeedState.displayedCount = 0;
    filterAndSortJobs();
    renderJobs();
    updateURL();
  }

  function handleViewChange(view) {
    FeedState.currentView = view;
    FeedState.displayedCount = 0;
    
    // Update button states
    elements.viewButtons.forEach(btn => {
      const isActive = btn.dataset.view === view;
      btn.classList.toggle('active', isActive);
      btn.setAttribute('aria-pressed', isActive);
    });
    
    // Update grid data attribute
    elements.jobGrid?.setAttribute('data-view', view);
    
    renderJobs();
  }

  function handleTabChange(tab) {
    FeedState.currentTab = tab;
    FeedState.displayedCount = 0;
    
    // Update tab states
    elements.tabs.forEach(t => {
      const isActive = t.dataset.tab === tab;
      t.classList.toggle('active', isActive);
      t.setAttribute('aria-selected', isActive);
    });
    
    filterAndSortJobs();
    renderJobs();
  }

  function toggleFilterPanel() {
    const isExpanded = elements.filterToggle.getAttribute('aria-expanded') === 'true';
    elements.filterToggle.setAttribute('aria-expanded', !isExpanded);
    elements.filterForm?.classList.toggle('collapsed', isExpanded);
    
    const icon = elements.filterToggle.querySelector('i');
    const text = elements.filterToggle.childNodes[1]; // text node
    if (icon) {
      icon.className = isExpanded ? 'fa-solid fa-chevron-up' : 'fa-solid fa-chevron-down';
    }
    if (text) {
      text.textContent = isExpanded ? ' Expand' : ' Collapse';
    }
  }

  function handleFilterSubmit(e) {
    e.preventDefault();
    
    const formData = new FormData(e.target);
    FeedState.activeFilters = {
      q: formData.get('q') || '',
      category: formData.get('category') || '',
      work_mode: formData.get('work_mode') || '',
      job_type: formData.get('job_type') || ''
    };
    
    FeedState.displayedCount = 0;
    filterAndSortJobs();
    renderJobs();
    updateURL();
  }

  function handleJobAction(e) {
    const saveBtn = e.target.closest('.save-job-btn');
    const trackBtn = e.target.closest('.track-job-btn');
    const shareBtn = e.target.closest('.share-job-btn');
    
    if (saveBtn) handleSaveJob(saveBtn);
    else if (trackBtn) handleTrackJob(trackBtn);
    else if (shareBtn) handleShareJob(shareBtn);
  }

  async function handleSaveJob(btn) {
    const jobId = btn.dataset.jobId;
    const icon = btn.querySelector('i');
    const text = btn.querySelector('.btn-text');
    const isSaved = icon.classList.contains('fa-solid');
    
    // Optimistic UI update
    icon.classList.toggle('fa-solid', !isSaved);
    icon.classList.toggle('fa-regular', isSaved);
    if (text) text.textContent = !isSaved ? 'Saved' : 'Save';
    btn.setAttribute('aria-label', (!isSaved ? 'Unsave' : 'Save') + ' job');
    
    try {
      const res = await fetch('/api/save-job', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_id: jobId, save: !isSaved })
      });
      const data = await res.json();
      
      if (data.success) {
        showToast(!isSaved ? 'Saved' : 'Removed', 
          !isSaved ? 'Job added to saved jobs' : 'Job removed from saved jobs', 
          'success');
      } else if (data.error === 'unauthorized') {
        // Revert optimistic update
        icon.classList.toggle('fa-solid', isSaved);
        icon.classList.toggle('fa-regular', !isSaved);
        if (text) text.textContent = isSaved ? 'Saved' : 'Save';
        showToast('Sign In Required', 'Please sign in to save jobs', 'warning');
        setTimeout(() => window.location.href = '/login', 1500);
      } else {
        throw new Error(data.message || 'Failed to update saved job');
      }
    } catch (err) {
      // Revert on error
      icon.classList.toggle('fa-solid', isSaved);
      icon.classList.toggle('fa-regular', !isSaved);
      if (text) text.textContent = isSaved ? 'Saved' : 'Save';
      showToast('Error', 'Failed to update saved job', 'error');
    }
  }

  async function handleTrackJob(btn) {
    const jobId = btn.dataset.jobId;
    
    try {
      const res = await fetch('/api/track-job', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_id: jobId })
      });
      const data = await res.json();
      
      if (data.success) {
        showToast('Tracking', 'Job added to your application tracker', 'success');
      } else if (data.error === 'unauthorized') {
        showToast('Sign In Required', 'Please sign in to track jobs', 'warning');
        setTimeout(() => window.location.href = '/login', 1500);
      } else {
        throw new Error(data.message || 'Failed to track job');
      }
    } catch (err) {
      showToast('Error', 'Failed to track job', 'error');
    }
  }

  function handleShareJob(btn) {
    const jobId = btn.dataset.jobId;
    const job = FeedState.jobs.find(j => j.uid === jobId);
    if (!job) return;
    
    const jobUrl = `${window.location.origin}/job/${jobId}`;
    const jobTitle = job.title;
    const company = job.company;
    
    // Check for Web Share API support
    if (navigator.share && navigator.canShare) {
      navigator.share({
        title: `${jobTitle} at ${company}`,
        text: `Check out this job: ${jobTitle} at ${company}`,
        url: jobUrl
      }).catch(err => {
        if (err.name !== 'AbortError') showShareModal(jobUrl, jobTitle, company);
      });
    } else {
      showShareModal(jobUrl, jobTitle, company);
    }
  }

  function showShareModal(url, title, company) {
    // Remove existing modal
    const existing = document.querySelector('.share-modal');
    if (existing) existing.remove();
    
    const modal = document.createElement('div');
    modal.className = 'share-modal';
    modal.innerHTML = `
      <div class="share-modal-content">
        <div class="share-modal-header">
          <h3 class="share-modal-title">Share "${escapeHtml(title)}" at ${escapeHtml(company)}</h3>
          <button class="share-modal-close" aria-label="Close"><i class="fa-solid fa-xmark"></i></button>
        </div>
        <div class="share-options">
          <button class="share-option" data-platform="linkedin">
            <i class="fa-brands fa-linkedin" aria-hidden="true"></i> LinkedIn
          </button>
          <button class="share-option" data-platform="twitter">
            <i class="fa-brands fa-x-twitter" aria-hidden="true"></i> X (Twitter)
          </button>
          <button class="share-option" data-platform="email">
            <i class="fa-solid fa-envelope" aria-hidden="true"></i> Email
          </button>
          <button class="share-option" data-platform="whatsapp">
            <i class="fa-brands fa-whatsapp" aria-hidden="true"></i> WhatsApp
          </button>
        </div>
        <div class="share-link-section">
          <label class="share-link-label" for="share-link">Copy Link</label>
          <div class="share-link-input">
            <input type="text" id="share-link" value="${escapeHtml(url)}" readonly>
            <button class="btn btn-primary btn-sm" id="copy-link"><i class="fa-solid fa-copy"></i></button>
          </div>
        </div>
      </div>
    `;
    
    document.body.appendChild(modal);
    
    // Animate in
    requestAnimationFrame(() => modal.classList.add('active'));
    
    // Event listeners
    modal.querySelector('.share-modal-close')?.addEventListener('click', () => closeShareModal(modal));
    modal.addEventListener('click', (e) => { if (e.target === modal) closeShareModal(modal); });
    
    modal.querySelectorAll('.share-option').forEach(opt => {
      opt.addEventListener('click', () => shareToPlatform(opt.dataset.platform, url, title, company));
    });
    
    modal.querySelector('#copy-link')?.addEventListener('click', async () => {
      await copyToClipboard(url);
      showToast('Copied', 'Link copied to clipboard', 'success');
      closeShareModal(modal);
    });
    
    // Focus trap
    modal.querySelector('.share-modal-close')?.focus();
    document.addEventListener('keydown', handleModalKeydown);
  }

  function closeShareModal(modal) {
    modal.classList.remove('active');
    setTimeout(() => modal.remove(), 200);
    document.removeEventListener('keydown', handleModalKeydown);
  }

  function handleModalKeydown(e) {
    if (e.key === 'Escape') {
      const modal = document.querySelector('.share-modal');
      if (modal) closeShareModal(modal);
    }
  }

  function shareToPlatform(platform, url, title, company) {
    const encodedUrl = encodeURIComponent(url);
    const encodedText = encodeURIComponent(`${title} at ${company}`);
    let shareUrl = '';
    
    switch (platform) {
      case 'linkedin':
        shareUrl = `https://www.linkedin.com/sharing/share-offsite/?url=${encodedUrl}`;
        break;
      case 'twitter':
        shareUrl = `https://twitter.com/intent/tweet?url=${encodedUrl}&text=${encodedText}`;
        break;
      case 'email':
        shareUrl = `mailto:?subject=${encodeURIComponent(`Job: ${title} at ${company}`)}&body=${encodeURIComponent(`Check out this job: ${title} at ${company}\n\n${url}`)}`;
        break;
      case 'whatsapp':
        shareUrl = `https://wa.me/?text=${encodedText} ${encodedUrl}`;
        break;
    }
    
    if (shareUrl) {
      window.open(shareUrl, '_blank', 'noopener,noreferrer');
      const modal = document.querySelector('.share-modal');
      if (modal) closeShareModal(modal);
    }
  }

  async function copyToClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    } else {
      // Fallback
      const textarea = document.createElement('textarea');
      textarea.value = text;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
    }
  }

  function filterAndSortJobs() {
    let filtered = [...FeedState.jobs];
    
    // Apply tab filter
    switch (FeedState.currentTab) {
      case 'verified':
        filtered = filtered.filter(j => j.verified);
        break;
      case 'remote':
        filtered = filtered.filter(j => j.workMode === 'remote');
        break;
    }
    
    // Apply search filter (client-side for real-time feel)
    if (FeedState.activeFilters.q) {
      const query = FeedState.activeFilters.q.toLowerCase();
      filtered = filtered.filter(j => 
        j.title.toLowerCase().includes(query) ||
        j.company.toLowerCase().includes(query) ||
        j.description.toLowerCase().includes(query) ||
        j.category.toLowerCase().includes(query)
      );
    }
    
    // Apply category filter
    if (FeedState.activeFilters.category) {
      filtered = filtered.filter(j => j.category?.toLowerCase() === FeedState.activeFilters.category.toLowerCase());
    }
    
    // Apply work mode filter
    if (FeedState.activeFilters.work_mode) {
      filtered = filtered.filter(j => j.workMode?.toLowerCase() === FeedState.activeFilters.work_mode.toLowerCase());
    }
    
    // Apply job type filter
    if (FeedState.activeFilters.job_type) {
      filtered = filtered.filter(j => j.jobType?.toLowerCase() === FeedState.activeFilters.job_type.toLowerCase());
    }
    
    // Apply sorting
    filtered.sort((a, b) => {
      switch (FeedState.currentSort) {
        case 'newest':
          return b.postedDate - a.postedDate;
        case 'oldest':
          return a.postedDate - b.postedDate;
        case 'salary_desc':
          return b.salary - a.salary;
        case 'salary_asc':
          return a.salary - b.salary;
        case 'company':
          return a.company.localeCompare(b.company);
        case 'verified':
          return b.verified - a.verified || b.postedDate - a.postedDate;
        default:
          return 0;
      }
    });
    
    FeedState.filteredJobs = filtered;
    FeedState.hasMore = filtered.length > FeedState.displayedCount + FeedState.jobsPerPage;
  }

  function renderJobs() {
    if (!elements.jobGrid) return;
    
    const jobsToShow = FeedState.filteredJobs.slice(0, FeedState.displayedCount + FeedState.jobsPerPage);
    
    // If first render or view changed, rebuild
    if (FeedState.displayedCount === 0 || elements.jobGrid.dataset.view !== FeedState.currentView) {
      elements.jobGrid.innerHTML = '';
      FeedState.displayedCount = 0;
    }
    
    // Append new jobs
    const fragment = document.createDocumentFragment();
    for (let i = FeedState.displayedCount; i < jobsToShow.length; i++) {
      const job = jobsToShow[i];
      if (job.element && job.element.parentNode) {
        // Reuse existing element
        fragment.appendChild(job.element);
      } else {
        // Create new element (for future infinite scroll)
        const card = createJobCardElement(job);
        fragment.appendChild(card);
      }
      FeedState.displayedCount++;
    }
    
    elements.jobGrid.appendChild(fragment);
    
    // Update load more button visibility
    updateLoadMoreVisibility();
    
    // Animate in new cards
    animateNewCards();
  }

  function createJobCardElement(job) {
    // This would be used for infinite scroll from API
    // For now, we rely on server-rendered cards
    const div = document.createElement('div');
    div.className = 'job-card';
    div.innerHTML = '<div class="loading-placeholder">Loading...</div>';
    return div;
  }

  function animateNewCards() {
    const newCards = elements.jobGrid.querySelectorAll('.job-card:not(.animated)');
    newCards.forEach((card, index) => {
      card.classList.add('animated');
      card.style.animationDelay = `${index * 30}ms`;
    });
  }

  function updateLoadMoreVisibility() {
    if (elements.loadMoreBtn && elements.loadingSpinner) {
      if (FeedState.hasMore && !FeedState.isLoading) {
        elements.loadMoreBtn.style.display = 'inline-flex';
        elements.loadingSpinner.style.display = 'none';
      } else if (FeedState.isLoading) {
        elements.loadMoreBtn.style.display = 'none';
        elements.loadingSpinner.style.display = 'inline-flex';
      } else {
        elements.loadMoreBtn.style.display = 'none';
        elements.loadingSpinner.style.display = 'none';
      }
    }
  }

  function setupIntersectionObserver() {
    if (!elements.loadMoreBtn) return;
    
    const observer = new IntersectionObserver((entries) => {
      entries.forEach(entry => {
        if (entry.isIntersecting && FeedState.hasMore && !FeedState.isLoading) {
          loadMoreJobs();
        }
      });
    }, { rootMargin: '200px' });
    
    observer.observe(elements.loadMoreBtn);
  }

  function handleScroll() {
    // Fallback for browsers without IntersectionObserver
    if (elements.loadMoreBtn && FeedState.hasMore && !FeedState.isLoading) {
      const rect = elements.loadMoreBtn.getBoundingClientRect();
      if (rect.top < window.innerHeight + 200) {
        loadMoreJobs();
      }
    }
  }

  function loadMoreJobs() {
    FeedState.isLoading = true;
    updateLoadMoreVisibility();
    
    // Simulate loading delay for smooth UX
    setTimeout(() => {
      FeedState.displayedCount += FeedState.jobsPerPage;
      FeedState.isLoading = false;
      FeedState.hasMore = FeedState.filteredJobs.length > FeedState.displayedCount;
      renderJobs();
    }, 300);
  }

  function updateURL() {
    const url = new URL(window.location);
    
    // Update filter params
    Object.entries(FeedState.activeFilters).forEach(([key, value]) => {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    });
    
    // Update sort param
    if (FeedState.currentSort !== 'newest') {
      url.searchParams.set('sort', FeedState.currentSort);
    } else {
      url.searchParams.delete('sort');
    }
    
    // Update tab param
    if (FeedState.currentTab !== 'all') {
      url.searchParams.set('tab', FeedState.currentTab);
    } else {
      url.searchParams.delete('tab');
    }
    
    window.history.replaceState({}, '', url);
  }

  function setupKeyboardShortcuts() {
    document.addEventListener('keydown', (e) => {
      // Only trigger when not in input
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.tagName === 'SELECT') return;
      
      switch (e.key) {
        case 's': // Sort
          e.preventDefault();
          elements.sortSelect?.focus();
          break;
        case 'v': // View toggle
          e.preventDefault();
          cycleView();
          break;
        case 'f': // Filter focus
          e.preventDefault();
          elements.searchInput?.focus();
          break;
        case 'Escape': // Clear filters
          clearFilters();
          break;
      }
    });
  }

  function cycleView() {
    const views = ['grid', 'list', 'compact'];
    const currentIndex = views.indexOf(FeedState.currentView);
    const nextView = views[(currentIndex + 1) % views.length];
    handleViewChange(nextView);
  }

  function clearFilters() {
    FeedState.activeFilters = { q: '', category: '', work_mode: '', job_type: '' };
    FeedState.displayedCount = 0;
    
    // Reset form
    elements.filterInputs.forEach(input => input.value = '');
    
    filterAndSortJobs();
    renderJobs();
    updateURL();
  }

  // ===== TOAST NOTIFICATIONS =====
  function showToast(title, message, type = 'info') {
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.innerHTML = `
      <div class="toast-icon">
        <i class="fa-solid ${getToastIcon(type)}" aria-hidden="true"></i>
      </div>
      <div class="toast-content">
        <div class="toast-title">${escapeHtml(title)}</div>
        <div class="toast-message">${escapeHtml(message)}</div>
      </div>
      <button class="toast-close" aria-label="Dismiss"><i class="fa-solid fa-xmark"></i></button>
    `;
    
    toast.querySelector('.toast-close')?.addEventListener('click', () => removeToast(toast));
    
    elements.toastContainer.appendChild(toast);
    
    // Auto-remove after 5 seconds
    setTimeout(() => removeToast(toast), 5000);
  }

  function getToastIcon(type) {
    switch (type) {
      case 'success': return 'fa-check-circle';
      case 'warning': return 'fa-triangle-exclamation';
      case 'error': return 'fa-circle-exclamation';
      default: return 'fa-circle-info';
    }
  }

  function removeToast(toast) {
    toast.style.animation = 'slideInRight 0.3s ease reverse';
    setTimeout(() => toast.remove(), 300);
  }

  // ===== UTILITIES =====
  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  // ===== START =====
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  // Expose for debugging
  window.HirecoFeed = {
    state: FeedState,
    showToast,
    filterAndSortJobs,
    renderJobs
  };
})();