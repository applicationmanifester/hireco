/**
 * Hireco Global Application Script v4.0
 * Handles theme, mobile nav, user menu, auth state, and global utilities
 */
(function() {
  'use strict';

  // ===== THEME MANAGEMENT =====
  const themeToggle = document.getElementById('theme-toggle');
  const themeIconLight = document.getElementById('theme-icon-light');
  const themeIconDark = document.getElementById('theme-icon-dark');
  const html = document.documentElement;

  function applyTheme(theme, persist) {
    const isDark = theme === 'dark';
    // Keep html AND body state identical to auth-sync.js (hirecoTheme.set)
    // so the two engines never disagree about classes/attributes.
    html.classList.toggle('dark', isDark);
    html.classList.toggle('light', !isDark);
    html.setAttribute('data-theme', theme);
    if (document.body) {
      document.body.classList.toggle('dark', isDark);
      document.body.classList.toggle('light', !isDark);
      document.body.setAttribute('data-theme', theme);
    }
    if (themeIconLight) themeIconLight.style.display = isDark ? 'none' : 'block';
    if (themeIconDark) themeIconDark.style.display = isDark ? 'block' : 'none';
    // Only persist when the user explicitly chooses (toggle), never on init.
    if (persist) localStorage.setItem('theme', theme);
  }

  // Initialize from localStorage or system preference (without locking it in)
  const savedTheme = localStorage.getItem('theme');
  const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
  applyTheme(savedTheme || (prefersDark ? 'dark' : 'light'), false);

  // Listen for system theme changes
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (e) => {
    if (!localStorage.getItem('theme')) {
      applyTheme(e.matches ? 'dark' : 'light');
    }
  });

  themeToggle?.addEventListener('click', () => {
    const newTheme = html.classList.contains('dark') ? 'light' : 'dark';
    applyTheme(newTheme, true); // explicit user choice — persist it
  });

  // ===== MOBILE NAVIGATION =====
  const mobileMenuBtn = document.getElementById('mobile-menu-btn');
  const mobileNav = document.getElementById('mobile-nav');

  mobileMenuBtn?.addEventListener('click', () => {
    const isOpen = mobileNav.classList.toggle('open');
    mobileMenuBtn.setAttribute('aria-expanded', isOpen);
    mobileMenuBtn.innerHTML = isOpen 
      ? '<i class="fa-solid fa-xmark" aria-hidden="true"></i>' 
      : '<i class="fa-solid fa-bars" aria-hidden="true"></i>';
    document.body.style.overflow = isOpen ? 'hidden' : '';
  });

  // Close mobile nav on link click
  mobileNav?.querySelectorAll('a').forEach(link => {
    link.addEventListener('click', () => {
      mobileNav.classList.remove('open');
      mobileMenuBtn.setAttribute('aria-expanded', 'false');
      mobileMenuBtn.innerHTML = '<i class="fa-solid fa-bars" aria-hidden="true"></i>';
      document.body.style.overflow = '';
    });
  });

  // Close mobile nav on outside click
  document.addEventListener('click', (e) => {
    if (mobileNav?.classList.contains('open') && 
        !mobileNav.contains(e.target) && 
        !mobileMenuBtn?.contains(e.target)) {
      mobileNav.classList.remove('open');
      mobileMenuBtn.setAttribute('aria-expanded', 'false');
      mobileMenuBtn.innerHTML = '<i class="fa-solid fa-bars" aria-hidden="true"></i>';
      document.body.style.overflow = '';
    }
  });

  // ===== USER MENU =====
  const userBtn = document.getElementById('user-btn');
  const userDropdown = document.getElementById('user-dropdown');

  userBtn?.addEventListener('click', (e) => {
    e.stopPropagation();
    const isOpen = userDropdown.classList.toggle('open');
    userBtn.setAttribute('aria-expanded', isOpen);
  });

  // Close user dropdown on outside click
  document.addEventListener('click', (e) => {
    if (userDropdown?.classList.contains('open') && 
        !userDropdown.contains(e.target) && 
        !userBtn?.contains(e.target)) {
      userDropdown.classList.remove('open');
      userBtn?.setAttribute('aria-expanded', 'false');
    }
  });

  // ===== AUTH STATE MANAGEMENT =====
  async function checkAuthState() {
    try {
      const res = await fetch('/api/auth/me');
      if (res.ok) {
        const data = await res.json();
        updateUserUI(data.user);
        return data.user;
      }
    } catch (err) {
      console.log('Auth check failed:', err);
    }
    updateUserUI(null);
    return null;
  }

  function updateUserUI(user) {
    const userName = document.getElementById('user-name');
    const userAvatar = document.getElementById('user-avatar');
    const btnSignin = document.getElementById('btn-signin');
    const btnSignup = document.getElementById('btn-signup');
    const btnProfile = document.getElementById('btn-profile');
    const btnSettings = document.getElementById('btn-settings');
    const btnAdmin = document.getElementById('btn-admin');
    const btnSignout = document.getElementById('btn-signout');
    const dividerAdmin = document.getElementById('divider-admin');
    const dividerSignout = document.getElementById('divider-signout');
    const mobileSignin = document.getElementById('mobile-signin');
    const mobileSignup = document.getElementById('mobile-signup');

    if (user) {
      // Signed in
      if (userName) userName.textContent = user.name || user.email?.split('@')[0] || 'User';
      if (userAvatar) userAvatar.textContent = Hireco.getInitials(user.name || user.email || 'U');
      
      [btnSignin, btnSignup, mobileSignin, mobileSignup].forEach(el => el && (el.style.display = 'none'));
      [btnProfile, btnSettings, btnSignout, dividerSignout].forEach(el => el && (el.style.display = ''));
      
      if (user.is_admin) {
        [btnAdmin, dividerAdmin].forEach(el => el && (el.style.display = ''));
      } else {
        [btnAdmin, dividerAdmin].forEach(el => el && (el.style.display = 'none'));
      }
    } else {
      // Signed out
      if (userName) userName.textContent = 'Sign in';
      if (userAvatar) userAvatar.textContent = '?';
      
      [btnSignin, btnSignup, mobileSignin, mobileSignup].forEach(el => el && (el.style.display = ''));
      [btnProfile, btnSettings, btnAdmin, btnSignout, dividerAdmin, dividerSignout].forEach(el => el && (el.style.display = 'none'));
    }
  }

  // Sign out handler
  const btnSignout = document.getElementById('btn-signout');
  btnSignout?.addEventListener('click', async () => {
    try {
      await fetch('/api/auth/logout', { method: 'POST' });
      updateUserUI(null);
      Hireco.showToast('Signed Out', 'You have been signed out', 'success');
      // Reload if on protected page
      if (window.location.pathname !== '/' && window.location.pathname !== '/feed' && window.location.pathname !== '/companies') {
        setTimeout(() => window.location.reload(), 1000);
      }
    } catch (err) {
      Hireco.showToast('Error', 'Failed to sign out', 'error');
    }
  });

  // ===== GLOBAL EVENT LISTENERS =====
  // Handle save/unsave buttons globally
  document.addEventListener('click', async (e) => {
    const saveBtn = e.target.closest('.save-job-btn');
    if (saveBtn) {
      const jobId = saveBtn.dataset.jobId;
      const isSaved = saveBtn.querySelector('i')?.classList.contains('fa-solid');
      
      try {
        const res = await fetch('/api/save-job', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ job_id: jobId, save: !isSaved })
        });
        const data = await res.json();
        
        if (data.success) {
          const icon = saveBtn.querySelector('i');
          const text = saveBtn.querySelector('span');
          icon.classList.toggle('fa-solid', !isSaved);
          icon.classList.toggle('fa-regular', isSaved);
          if (text) text.textContent = !isSaved ? 'Saved' : 'Save';
          saveBtn.setAttribute('aria-label', (!isSaved ? 'Unsave' : 'Save') + ' job');
          saveBtn.title = !isSaved ? 'Unsave job' : 'Save job';
          Hireco.showToast(!isSaved ? 'Saved' : 'Removed', !isSaved ? 'Job added to saved' : 'Job removed from saved', 'success');
        } else if (data.error === 'unauthorized') {
          Hireco.showToast('Sign In Required', 'Please sign in to save jobs', 'warning');
          setTimeout(() => window.location.href = '/login', 1500);
        }
      } catch (err) {
        Hireco.showToast('Error', 'Failed to update saved job', 'error');
      }
    }

    // Track job globally
    const trackBtn = e.target.closest('.track-job-btn');
    if (trackBtn) {
      const jobId = trackBtn.dataset.jobId;
      try {
        const res = await fetch('/api/track-job', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ job_id: jobId })
        });
        const data = await res.json();
        if (data.success) {
          Hireco.showToast('Tracking', 'Job added to your application tracker', 'success');
        } else if (data.error === 'unauthorized') {
          Hireco.showToast('Sign In Required', 'Please sign in to track jobs', 'warning');
          setTimeout(() => window.location.href = '/login', 1500);
        }
      } catch (err) {
        Hireco.showToast('Error', 'Failed to track job', 'error');
      }
    }
  });

  // ===== KEYBOARD NAVIGATION =====
  // Trap focus in modals
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      // Close modals
      document.querySelectorAll('.modal-overlay.open').forEach(modal => {
        modal.classList.remove('open');
      });
      // Close mobile nav
      if (mobileNav?.classList.contains('open')) {
        mobileNav.classList.remove('open');
        mobileMenuBtn.setAttribute('aria-expanded', 'false');
        mobileMenuBtn.innerHTML = '<i class="fa-solid fa-bars" aria-hidden="true"></i>';
        document.body.style.overflow = '';
      }
      // Close user dropdown
      if (userDropdown?.classList.contains('open')) {
        userDropdown.classList.remove('open');
        userBtn?.setAttribute('aria-expanded', 'false');
      }
    }
  });

  // ===== INITIALIZE =====
  document.addEventListener('DOMContentLoaded', () => {
    checkAuthState();
    
    // Add smooth scroll behavior for anchor links
    document.querySelectorAll('a[href^="#"]').forEach(anchor => {
      anchor.addEventListener('click', function(e) {
        const targetId = this.getAttribute('href');
        if (targetId === '#') return;
        const target = document.querySelector(targetId);
        if (target) {
          e.preventDefault();
          target.scrollIntoView({ behavior: 'smooth', block: 'start' });
          target.focus({ preventScroll: true });
        }
      });
    });
  });

  // Expose utilities globally
  window.Hireco = window.Hireco || {
    showToast: function(title, message, type = 'info') {
      const container = document.getElementById('toast-container');
      if (!container) return;
      const toast = document.createElement('div');
      toast.className = `toast ${type}`;
      toast.innerHTML = `
        <div class="toast-icon">
          <i class="fa-solid ${type === 'success' ? 'fa-check-circle' : type === 'error' ? 'fa-triangle-exclamation' : type === 'warning' ? 'fa-exclamation-triangle' : 'fa-circle-info'}" aria-hidden="true"></i>
        </div>
        <div class="toast-content">
          <div class="toast-title">${title}</div>
          <div class="toast-message">${message}</div>
        </div>
        <button class="toast-close" aria-label="Dismiss"><i class="fa-solid fa-xmark" aria-hidden="true"></i></button>
      `;
      toast.querySelector('.toast-close').addEventListener('click', () => toast.remove());
      container.appendChild(toast);
      setTimeout(() => toast.remove(), 5000);
    },
    
    formatDate: function(dateStr) {
      if (!dateStr) return '';
      const date = new Date(dateStr);
      return date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
    },
    
    getInitials: function(name) {
      return name?.split(' ').map(n => n[0]).join('').toUpperCase().slice(0, 2) || '?';
    }
  };
})();