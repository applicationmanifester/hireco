/**
 * Hireco Universal Auth Sync Engine
 * Keeps user session, navbar state, profile identity, and permissions
 * perfectly synchronized across all pages and browser tabs.
 */

(function () {
  'use strict';

  function getActiveUser() {
    try {
      const user = JSON.parse(localStorage.getItem('hireco_user') || 'null');
      if (!user) return null;
      if (user.is_guest === true || user.provider === 'guest') return null;
      const email = String(user.email || '').toLowerCase().trim();
      if (!email || email.endsWith('@hireco.internal') || email.includes('guest')) return null;
      return user;
    } catch (_) {
      return null;
    }
  }

  function toggleUserDropdown(e) {
    if (e) {
      e.preventDefault();
      e.stopPropagation();
    }
    const menu = document.getElementById('user-dropdown-menu');
    if (menu) menu.classList.toggle('hidden');
  }

  function logoutGlobal() {
    try {
      localStorage.removeItem('hireco_user');
      if (typeof firebase !== 'undefined' && firebase.auth) {
        firebase.auth().signOut().catch(function () {});
      }
    } catch (_) {}
    window.location.reload();
  }

  // Close dropdown on click outside
  document.addEventListener('click', function (e) {
    const dropdown = document.getElementById('nav-user-dropdown');
    const menu = document.getElementById('user-dropdown-menu');
    if (dropdown && menu && !dropdown.contains(e.target)) {
      menu.classList.add('hidden');
    }
  });

  function syncNavbarAuth() {
    const user = getActiveUser();

    // 1. Check if the page has an existing nav-user-dropdown or nav-signin-btn
    let signinBtn = document.getElementById('nav-signin-btn');
    let userDropdown = document.getElementById('nav-user-dropdown');

    // If page only has a plain sign-in link, find the header actions container and upgrade it
    if (!userDropdown) {
      const headerActions = document.querySelector('.header-actions') ||
                            document.querySelector('header .flex.items-center.gap-3') ||
                            document.querySelector('header .flex.items-center.gap-4');

      if (headerActions) {
        // Find existing signin link if any
        const existingSigninLink = headerActions.querySelector('a[href*="/login"]');
        if (existingSigninLink && !existingSigninLink.id) {
          existingSigninLink.id = 'nav-signin-btn';
          signinBtn = existingSigninLink;
        }

        // Create dropdown element
        const dropdownWrapper = document.createElement('div');
        dropdownWrapper.id = 'nav-user-dropdown';
        dropdownWrapper.className = 'relative hidden';
        dropdownWrapper.innerHTML = `
          <button type="button" id="nav-dropdown-toggle-btn" class="flex items-center gap-1.5 p-1 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 transition">
            <div id="nav-user-avatar" class="w-8 h-8 rounded-xl bg-gradient-to-tr from-blue-600 to-indigo-600 text-white font-bold text-xs flex items-center justify-center uppercase shadow-sm overflow-hidden">
              U
            </div>
            <i class="fa-solid fa-chevron-down text-[10px] text-slate-400"></i>
          </button>
          <div id="user-dropdown-menu" class="hidden absolute right-0 mt-2 w-52 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xl py-2 z-50 text-xs">
            <div class="px-3.5 py-2.5 border-b border-slate-100 dark:border-slate-800">
              <div id="dropdown-user-name" class="font-bold text-slate-900 dark:text-white truncate">User</div>
              <div id="dropdown-user-email" class="text-slate-400 text-[11px] truncate">user@gmail.com</div>
            </div>
            <a href="/profile" class="flex items-center gap-2.5 px-3.5 py-2 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 font-medium">
              <i class="fa-solid fa-user-circle text-blue-500"></i> My Profile
            </a>
            <a href="/feed" class="flex items-center gap-2.5 px-3.5 py-2 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800">
              <i class="fa-solid fa-bolt text-amber-500"></i> Community Feed
            </a>
            <a href="/saved-jobs" class="flex items-center gap-2.5 px-3.5 py-2 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800">
              <i class="fa-solid fa-bookmark text-blue-500"></i> Saved Jobs
            </a>
            <a href="/tracker" class="flex items-center gap-2.5 px-3.5 py-2 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800">
              <i class="fa-solid fa-clipboard-check text-emerald-500"></i> Application Tracker
            </a>
            <a href="/post-job" class="flex items-center gap-2.5 px-3.5 py-2 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800">
              <i class="fa-solid fa-plus-circle text-purple-500"></i> Post a Job
            </a>
            <div class="border-t border-slate-100 dark:border-slate-800 my-1"></div>
            <button type="button" id="nav-dropdown-logout-btn" class="w-full flex items-center gap-2.5 px-3.5 py-2 text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/30 text-left font-semibold">
              <i class="fa-solid fa-arrow-right-from-bracket"></i> Sign Out
            </button>
          </div>
        `;

        // Insert before or after signin button
        if (signinBtn) {
          signinBtn.parentNode.insertBefore(dropdownWrapper, signinBtn.nextSibling);
        } else {
          headerActions.appendChild(dropdownWrapper);
        }

        userDropdown = dropdownWrapper;

        // Bind events
        const toggleBtn = dropdownWrapper.querySelector('#nav-dropdown-toggle-btn');
        if (toggleBtn) toggleBtn.addEventListener('click', toggleUserDropdown);
        const logoutBtn = dropdownWrapper.querySelector('#nav-dropdown-logout-btn');
        if (logoutBtn) logoutBtn.addEventListener('click', logoutGlobal);
      }
    }

    // 2. Update state depending on whether user is logged in
    if (user) {
      const displayName = user.full_name || (user.email ? user.email.split('@')[0] : 'User');
      const initial = (displayName.charAt(0) || 'U').toUpperCase();

      if (signinBtn) signinBtn.classList.add('hidden');
      if (userDropdown) userDropdown.classList.remove('hidden');

      const nameElem = document.getElementById('dropdown-user-name');
      const emailElem = document.getElementById('dropdown-user-email');
      const avatarElem = document.getElementById('nav-user-avatar');

      if (nameElem) nameElem.textContent = displayName;
      if (emailElem) emailElem.textContent = user.email || '';
      if (avatarElem) {
        if (user.avatar_url && user.avatar_url.startsWith('http')) {
          avatarElem.innerHTML = `<img src="${user.avatar_url}" alt="${displayName}" class="w-full h-full object-cover rounded-xl" referrerpolicy="no-referrer">`;
        } else {
          avatarElem.textContent = initial;
        }
      }

      // Page-specific elements
      // Post-Job page: hide guest warning banner
      const guestWarn = document.getElementById('guest-warning-banner');
      if (guestWarn) guestWarn.classList.add('hidden');
      const employerBadge = document.getElementById('employer-verified-badge');
      if (employerBadge) employerBadge.classList.remove('hidden');

      // Feed page: update left sidebar and composer
      const feedGuestBanner = document.getElementById('guest-feed-banner');
      const composerCard = document.getElementById('composer-card');
      const sideName = document.getElementById('side-user-name');
      const sideAvatar = document.getElementById('side-user-avatar');
      const compAvatar = document.getElementById('composer-avatar');
      const sideHeadline = document.getElementById('side-user-headline');

      if (feedGuestBanner) feedGuestBanner.classList.add('hidden');
      if (composerCard) composerCard.classList.remove('hidden');
      if (sideName) sideName.textContent = displayName;
      if (sideHeadline) sideHeadline.textContent = user.headline || 'Verified Member · Tech Professional';
      if (sideAvatar) {
        if (user.avatar_url && user.avatar_url.startsWith('http')) {
          sideAvatar.innerHTML = `<img src="${user.avatar_url}" alt="${displayName}" class="w-full h-full object-cover rounded-2xl" referrerpolicy="no-referrer">`;
        } else {
          sideAvatar.textContent = initial;
        }
      }
      if (compAvatar) {
        if (user.avatar_url && user.avatar_url.startsWith('http')) {
          compAvatar.innerHTML = `<img src="${user.avatar_url}" alt="${displayName}" class="w-full h-full object-cover rounded-2xl" referrerpolicy="no-referrer">`;
        } else {
          compAvatar.textContent = initial;
        }
      }

      // Populate dynamic counters
      try {
        const tracked = JSON.parse(localStorage.getItem('hireco_tracker_apps') || '[]');
        const saved = JSON.parse(localStorage.getItem('hireco_saved_jobs') || '[]');
        const trackedEl = document.getElementById('stat-tracked-count');
        const savedEl = document.getElementById('stat-saved-count');
        if (trackedEl) trackedEl.textContent = Array.isArray(tracked) ? tracked.length : 0;
        if (savedEl) savedEl.textContent = Array.isArray(saved) ? saved.length : 0;
      } catch (_) {}

    } else {
      // Not logged in (guest / visitor)
      if (signinBtn) signinBtn.classList.remove('hidden');
      if (userDropdown) userDropdown.classList.add('hidden');

      // Post-Job page: show guest warning banner
      const guestWarn = document.getElementById('guest-warning-banner');
      if (guestWarn) guestWarn.classList.remove('hidden');

      // Feed page: show guest banner, hide composer
      const feedGuestBanner = document.getElementById('guest-feed-banner');
      const composerCard = document.getElementById('composer-card');
      const sideName = document.getElementById('side-user-name');
      const sideAvatar = document.getElementById('side-user-avatar');
      const sideHeadline = document.getElementById('side-user-headline');

      if (feedGuestBanner) feedGuestBanner.classList.remove('hidden');
      if (composerCard) composerCard.classList.add('hidden');
      if (sideName) sideName.textContent = 'Guest Visitor';
      if (sideHeadline) sideHeadline.textContent = 'Read-only access · Sign in to post';
      if (sideAvatar) sideAvatar.innerHTML = '<i class="fa-solid fa-user-lock text-xl"></i>';
    }
  }

  // Cross-Tab Sync via Storage Event
  window.addEventListener('storage', function (e) {
    if (e.key === 'hireco_user' || e.key === 'hireco_user_profiles') {
      syncNavbarAuth();
    }
  });

  // Run on DOM ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', syncNavbarAuth);
  } else {
    syncNavbarAuth();
  }

  // Export globally
  window.HirecoAuth = {
    getUser: getActiveUser,
    sync: syncNavbarAuth,
    toggleDropdown: toggleUserDropdown,
    logout: logoutGlobal
  };
  window.toggleUserDropdown = toggleUserDropdown;
  window.logoutGlobal = logoutGlobal;

})();
