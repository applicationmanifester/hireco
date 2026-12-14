/**
 * Hireco Universal Auth & Theme Sync Engine v3.0
 * Keeps user session, navbar state, profile identity, permissions,
 * and light/dark theme perfectly synchronized across all 10 platform pages.
 */

(function () {
  'use strict';

  /* ============================================================
     1. ZERO DEMO DATA AUTOMATIC PURGE ENGINE
     Guarantees clean workspace with no fake/demo posts or cards
     ============================================================ */
  function purgeAllDemoData() {
    try {
      // Purge Tracker Demo Applications
      const rawApps = localStorage.getItem('hireco_tracker_apps');
      if (rawApps) {
        const apps = JSON.parse(rawApps);
        if (Array.isArray(apps)) {
          const cleanApps = apps.filter(function (a) {
            const id = String(a.id || '').toLowerCase();
            const title = String(a.title || '').toLowerCase();
            const company = String(a.company || '').toLowerCase();
            if (id === '1' || id === '2' || id.startsWith('sample-') || id.startsWith('demo-')) return false;
            if (company.includes('google cloud partner') || company.includes('technova') || company.includes('acme') || company.includes('sample')) return false;
            if (title.includes('full stack developer') && company.includes('partner')) return false;
            if (title.includes('senior backend engineer') && company.includes('technova')) return false;
            return true;
          });
          if (cleanApps.length !== apps.length) {
            localStorage.setItem('hireco_tracker_apps', JSON.stringify(cleanApps));
          }
        }
      }

      // Purge Community Feed Demo Posts
      const rawPosts = localStorage.getItem('hireco_community_posts');
      if (rawPosts) {
        const posts = JSON.parse(rawPosts);
        if (Array.isArray(posts)) {
          const demoKeywords = ['arjun mehta', 'priya sharma', 'rohan gupta', 'neha deshmukh', 'guest seeker', 'guest user', 'stackwave', 'cloudscale', 'seed round', 'ex-razorpay'];
          const cleanPosts = posts.filter(function (p) {
            const author = String(p.author || '').toLowerCase();
            const content = String(p.content || '').toLowerCase();
            const role = String(p.role || '').toLowerCase();
            const isDemo = demoKeywords.some(function (k) {
              return author.includes(k) || content.includes(k) || role.includes(k);
            });
            return !isDemo;
          });
          if (cleanPosts.length !== posts.length) {
            localStorage.setItem('hireco_community_posts', JSON.stringify(cleanPosts));
          }
        }
      }
      // Purge Demo Bots, Synthetic Connections & Self-Connections
      const rawConns = localStorage.getItem('hireco_network_connections');
      const comprehensiveDemoKeys = [
        'sarah', 'jenkins', 'david_chen', 'david chen', 'priya_sharma', 'priya sharma',
        'marcus_vance', 'marcus vance', 'elena_rostova', 'elena rostova', 'karthik_ramanathan', 'karthik ramanathan',
        'aarav', 'sen', 'arjun', 'mehta', 'rohan verma', 'sneha patel', 'vikram joshi',
        'usr_101', 'usr_102', 'usr_103', 'usr_104', 'usr_105', 'demo_user'
      ];
      if (rawConns) {
        const conns = JSON.parse(rawConns);
        let connsChanged = false;
        Object.keys(conns).forEach(function (k) {
          const lk = String(k).toLowerCase();
          const rec = conns[k];
          const lrName = (rec && rec.name) ? String(rec.name).toLowerCase() : '';
          const isDemo = comprehensiveDemoKeys.some(function (kw) { return lk.includes(kw) || lrName.includes(kw); });
          const isSelf = lk.includes('bhargav') || lrName.includes('bhargav') || lk.includes('bhargavgk00') || lk.includes('bhargav@') || lrName.includes('bhargavgk00');
          if (isDemo || isSelf) {
            delete conns[k];
            connsChanged = true;
          }
        });
        if (connsChanged) {
          localStorage.setItem('hireco_network_connections', JSON.stringify(conns));
        }
      }

      // Purge Employer Demo Job Postings (Senior Full Stack, AI/ML, Hireco Core Team)
      const rawDirect = localStorage.getItem('hireco_direct_posts');
      if (rawDirect) {
        try {
          const direct = JSON.parse(rawDirect);
          if (Array.isArray(direct)) {
            const cleanDirect = direct.filter(function (j) {
              if (!j) return false;
              const id = String(j.id || j.uid || '');
              const comp = String(j.company || '').toLowerCase();
              const title = String(j.title || '').toLowerCase();
              if (id.startsWith('emp-post-') || id === '1' || id === '2') return false;
              if (comp.includes('hireco core team') || comp.includes('hireco team')) return false;
              if (title.includes('senior full stack engineer') && comp.includes('hireco')) return false;
              if (title.includes('ai / machine learning engineer') && comp.includes('hireco')) return false;
              return true;
            });
            if (cleanDirect.length !== direct.length) {
              localStorage.setItem('hireco_direct_posts', JSON.stringify(cleanDirect));
            }
          }
        } catch (_) {}
      }

      // Purge Demo Direct Messages
      const rawMsgs = localStorage.getItem('hireco_direct_messages');
      if (rawMsgs) {
        try {
          const msgs = JSON.parse(rawMsgs);
          let msgsChanged = false;
          Object.keys(msgs).forEach(function (convKey) {
            const lck = convKey.toLowerCase();
            if (comprehensiveDemoKeys.some(function (k) { return lck.includes(k); })) {
              delete msgs[convKey];
              msgsChanged = true;
            }
          });
          if (msgsChanged) {
            localStorage.setItem('hireco_direct_messages', JSON.stringify(msgs));
          }
        } catch (_) {}
      }

      // Purge Demo Direct Conversations (Aarav, Arjun, Priya, usr_101, etc.)
      const rawConvs = localStorage.getItem('hireco_direct_conversations');
      if (rawConvs) {
        try {
          const convs = JSON.parse(rawConvs);
          if (Array.isArray(convs)) {
            const cleanConvs = convs.filter(function (c) {
              if (!c) return false;
              const pid = String(c.partner_id || '').toLowerCase();
              const pname = String(c.partner_name || '').toLowerCase();
              return !comprehensiveDemoKeys.some(function (k) { return pid.includes(k) || pname.includes(k); });
            });
            if (cleanConvs.length !== convs.length) {
              localStorage.setItem('hireco_direct_conversations', JSON.stringify(cleanConvs));
            }
          }
        } catch (_) {}
      }

      // Purge Demo Network Members
      const rawMembers = localStorage.getItem('hireco_network_members');
      if (rawMembers) {
        try {
          const members = JSON.parse(rawMembers);
          if (Array.isArray(members)) {
            const cleanMembers = members.filter(function (m) {
              if (!m) return false;
              const id = String(m.id || '').toLowerCase();
              const name = String(m.name || '').toLowerCase();
              return !comprehensiveDemoKeys.some(function (k) { return id.includes(k) || name.includes(k); });
            });
            if (cleanMembers.length !== members.length) {
              localStorage.setItem('hireco_network_members', JSON.stringify(cleanMembers));
            }
          }
        } catch (_) {}
      }
    } catch (e) {
      console.warn('[Hireco Purge Notice]:', e);
    }
  }

  // Run purge immediately
  purgeAllDemoData();

  /* ============================================================
     2. UNIFIED LIGHT / DARK THEME ENGINE
     Synchronizes theme state, HTML attributes, and toggle icons
     ============================================================ */
  window.hirecoTheme = {
    get: function () {
      try {
        const saved = localStorage.getItem('theme');
        if (saved === 'dark' || saved === 'light') return saved;
        return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
      } catch (_) {
        return 'light';
      }
    },
    set: function (theme, persist) {
      if (theme !== 'dark' && theme !== 'light') theme = 'light';
      const isDark = (theme === 'dark');
      
      const root = document.documentElement;
      root.classList.toggle('dark', isDark);
      root.classList.toggle('light', !isDark);
      root.setAttribute('data-theme', theme);

      if (document.body) {
        document.body.classList.toggle('dark', isDark);
        document.body.classList.toggle('light', !isDark);
        document.body.setAttribute('data-theme', theme);
      }

      // Only persist when the user explicitly chooses (toggle), never on init.
      if (persist) {
        try {
          localStorage.setItem('theme', theme);
        } catch (_) {}
      }

      this.updateTooltips();
    },
    toggle: function () {
      const current = document.documentElement.classList.contains('dark') ? 'dark' : 'light';
      const next = current === 'dark' ? 'light' : 'dark';
      this.set(next, true);
      return next;
    },
    updateTooltips: function () {
      const isDark = document.documentElement.classList.contains('dark');
      document.querySelectorAll('.theme-toggle, #theme-toggle, button[onclick*="toggleTheme"], button[onclick*="hirecoTheme"]').forEach(function (btn) {
        btn.setAttribute('title', isDark ? 'Switch to Light Mode' : 'Switch to Dark Mode');
        btn.setAttribute('aria-label', isDark ? 'Switch to Light Mode' : 'Switch to Dark Mode');
      });
    },
    updateIcons: function () {
      this.updateTooltips();
    },
    init: function () {
      this.set(this.get());
    }
  };

  // Provide global fallback so existing onclick="toggleTheme()" calls seamlessly route to hirecoTheme
  window.toggleTheme = function () {
    return window.hirecoTheme.toggle();
  };

  // Dynamic system theme preference listener (when no explicit theme preference is locked)
  try {
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function (e) {
      if (!localStorage.getItem('theme')) {
        window.hirecoTheme.set(e.matches ? 'dark' : 'light');
      }
    });
  } catch (_) {}

  /* ============================================================
     2.5 UNIFIED PLATFORM ENGINE (Tech & Business Combined)
     Unifies catalog into single holistic platform across all pages.
     ============================================================ */
  window.hirecoDomain = {
    STORAGE_KEY: 'hireco_job_domain',
    get: function () {
      return 'all';
    },
    set: function (domain, notify) {
      try {
        localStorage.setItem(this.STORAGE_KEY, 'all');
      } catch (_) {}

      const root = document.documentElement;
      root.setAttribute('data-domain', 'all');
      if (document.body) document.body.setAttribute('data-domain', 'all');

      if (notify !== false) {
        window.dispatchEvent(new CustomEvent('hireco:domain-changed', {
          detail: { domain: 'all' }
        }));
      }
      return 'all';
    },
    toggle: function () {
      return 'all';
    },
    onChange: function (callback) {
      if (typeof callback === 'function') {
        window.addEventListener('hireco:domain-changed', function (e) {
          callback('all');
        });
      }
    },
    updateToggles: function () {},
    init: function () {
      document.documentElement.setAttribute('data-domain', 'all');
      if (document.body) document.body.setAttribute('data-domain', 'all');
    }
  };

  // Cross-tab domain synchronization
  window.addEventListener('storage', function (e) {
    if (e.key === 'hireco_job_domain') {
      window.hirecoDomain.set('all', true);
    }
  });

  // Global helper for inline HTML buttons
  window.setHirecoDomain = function (domain) {
    return window.hirecoDomain.set('all', true);
  };
  window.hirecoTheme = window.hirecoTheme || {};

  /* ============================================================
     3. UNIVERSAL AUTH & NAVBAR STATE ENGINE
     ============================================================ */
  function getActiveUser() {
    try {
      if (!localStorage.getItem('hireco_access_token')) return null;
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
      localStorage.removeItem('hireco_access_token');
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
    purgeAllDemoData();
    window.hirecoTheme.updateIcons();

    const user = getActiveUser();

    let signinBtn = document.getElementById('nav-signin-btn');
    let userDropdown = document.getElementById('nav-user-dropdown');

    // If dropdown container doesn't exist yet, dynamically inject it into header actions
    if (!userDropdown) {
      const headerActions = document.querySelector('.header-actions') ||
                            document.querySelector('header .flex.items-center.gap-2\\.5') ||
                            document.querySelector('header .flex.items-center.gap-3') ||
                            document.querySelector('header .flex.items-center.gap-4');

      if (headerActions) {
        const existingSigninLink = headerActions.querySelector('a[href*="/login"]');
        if (existingSigninLink && !existingSigninLink.id) {
          existingSigninLink.id = 'nav-signin-btn';
          signinBtn = existingSigninLink;
        }

        const dropdownWrapper = document.createElement('div');
        dropdownWrapper.id = 'nav-user-dropdown';
        dropdownWrapper.className = 'relative hidden';
        dropdownWrapper.innerHTML = `
          <button type="button" id="nav-dropdown-toggle-btn" class="flex items-center gap-1.5 p-1 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 transition focus:outline-none">
            <div id="nav-user-avatar" class="w-8 h-8 rounded-xl bg-gradient-to-tr from-blue-600 to-indigo-600 text-white font-bold text-xs flex items-center justify-center uppercase shadow-sm overflow-hidden border border-white/20">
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

        if (signinBtn) {
          signinBtn.parentNode.insertBefore(dropdownWrapper, signinBtn.nextSibling);
        } else {
          headerActions.appendChild(dropdownWrapper);
        }

        userDropdown = dropdownWrapper;

        const toggleBtn = dropdownWrapper.querySelector('#nav-dropdown-toggle-btn');
        if (toggleBtn) toggleBtn.addEventListener('click', toggleUserDropdown);
        const logoutBtn = dropdownWrapper.querySelector('#nav-dropdown-logout-btn');
        if (logoutBtn) logoutBtn.addEventListener('click', logoutGlobal);
      }
    }

    if (user) {
      // Authenticated User Active State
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

      // Admin Console link visibility (Strict Role-Based Access Control)
      const adminLinks = document.querySelectorAll('#nav-admin-console-link');
      const adminEmails = ['bhargavgk00@gmail.com', 'admin@hireco.dev', 'bhargav@hireco.dev'];
      const isAdmin = user && (user.role === 'admin' || (user.email && adminEmails.includes(user.email.toLowerCase().trim())));
      adminLinks.forEach(link => {
        if (isAdmin) {
          link.classList.remove('hidden');
        } else {
          link.classList.add('hidden');
        }
      });

    } else {
      // Guest or Unauthenticated Visitor State
      const adminLinks = document.querySelectorAll('#nav-admin-console-link');
      adminLinks.forEach(link => link.classList.add('hidden'));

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
    if (e.key === 'theme' && e.newValue) {
      const cur = document.documentElement.classList.contains('dark') ? 'dark' : 'light';
      if (e.newValue !== cur) {
        window.hirecoTheme.set(e.newValue);
      }
    }
  });

  // Run on DOM ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      window.hirecoTheme.init();
      window.hirecoDomain.init();
      syncNavbarAuth();
    });
  } else {
    window.hirecoTheme.init();
    window.hirecoDomain.init();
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
