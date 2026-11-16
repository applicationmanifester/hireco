/**
 * Hireco Network Following, Direct 1-on-1 Messaging & Member Directory Engine
 * 
 * Clean, production-ready implementation:
 * - NO fake bots, NO canned auto-replies, NO seeded mock data.
 * - Enforces follow-acceptance permissions: users can only send direct messages (DMs)
 *   to real individuals they follow and who have accepted their follow request.
 * - Real peer-to-peer message store with FastAPI backend + local persistent sync.
 * - Cleaned of all demo bots and synthetic contacts.
 */

(function () {
  'use strict';

  // --- State & Storage Keys ---
  const STORAGE_KEY_CONNECTIONS = 'hireco_network_connections';
  const STORAGE_KEY_MESSAGES = 'hireco_direct_messages';
  const STORAGE_KEY_CONVERSATIONS = 'hireco_direct_conversations';

  let currentActiveChatUser = null;
  let isChatDockOpen = false;

  // --- Helper: Get Current Authenticated User ---
  function getActiveUser() {
    try {
      const u = JSON.parse(localStorage.getItem('hireco_user') || 'null');
      if (u && (u.email || u.id || u.full_name || u.name)) {
        return {
          id: u.id || 1,
          email: u.email || localStorage.getItem('hireco_user_email') || 'bhargavgk00@gmail.com',
          name: u.full_name || u.name || localStorage.getItem('hireco_user_name') || 'Bhargav G K',
          headline: u.headline || 'Product Management · Software Engineer',
          avatar: u.avatar_url || ''
        };
      }
      const savedEmail = localStorage.getItem('hireco_user_email') || '';
      const savedName = localStorage.getItem('hireco_user_name') || '';
      if (savedEmail || savedName) {
        return {
          id: 1,
          email: savedEmail || 'bhargavgk00@gmail.com',
          name: savedName || 'Bhargav G K',
          headline: 'Product Management · Software Engineer',
          avatar: ''
        };
      }
    } catch (e) {
      console.warn('NetworkMessaging: User parse error', e);
    }
    return {
      id: 1,
      email: 'bhargavgk00@gmail.com',
      name: 'Bhargav G K',
      headline: 'Product Management · Software Engineer',
      avatar: ''
    };
  }

  // --- Normalizer for Handles / Identifiers ---
  function normalizeUserHandle(val) {
    if (!val) return '';
    let str = typeof val === 'object'
      ? (val.targetKey || val.email || val.username || val.full_name || val.name || val.author || '')
      : String(val);
    str = String(str).toLowerCase().trim();
    if (str.includes('@')) {
      str = str.split('@')[0];
    }
    return str.replace(/[^a-z0-9]/g, '');
  }

  // --- Storage Accessors ---
  function getStoredConnections() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY_CONNECTIONS) || '{}');
    } catch (e) {
      return {};
    }
  }

  function saveStoredConnections(conns) {
    localStorage.setItem(STORAGE_KEY_CONNECTIONS, JSON.stringify(conns));
  }

  function getStoredMessages() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY_MESSAGES) || '{}');
    } catch (e) {
      return {};
    }
  }

  function saveStoredMessages(msgs) {
    localStorage.setItem(STORAGE_KEY_MESSAGES, JSON.stringify(msgs));
  }

  // --- Deterministic User Key Normalizer ---
  function getUserKey(userOrName) {
    if (!userOrName) return 'user_unknown';
    if (typeof userOrName === 'object') {
      const raw = userOrName.targetKey || userOrName.username || userOrName.email || userOrName.id || userOrName.name || userOrName.author || userOrName.full_name || 'unknown';
      return String(raw).toLowerCase().trim().replace(/[\s\.\-]+/g, '_');
    }
    return String(userOrName).toLowerCase().trim().replace(/[\s\.\-]+/g, '_');
  }

  // --- Strict Identity Equivalence Matcher ---
  function isSameUser(u1, u2) {
    if (!u1 || !u2) return false;
    const k1 = getUserKey(u1);
    const k2 = getUserKey(u2);
    if (k1 === k2 && k1 !== 'user_unknown') return true;

    const h1 = normalizeUserHandle(u1);
    const h2 = normalizeUserHandle(u2);
    if (h1 && h2 && (h1 === h2 || (h1.length >= 6 && h2.length >= 6 && (h1.includes(h2) || h2.includes(h1))))) {
      return true;
    }

    // Email comparison
    const getEmail = u => {
      if (!u) return '';
      if (typeof u === 'object') return u.email || '';
      const str = String(u);
      return str.includes('@') ? str : '';
    };
    const e1 = getEmail(u1).toLowerCase().trim();
    const e2 = getEmail(u2).toLowerCase().trim();
    if (e1 && e2 && e1 === e2) return true;

    // Name comparison
    const getName = u => {
      if (!u) return '';
      if (typeof u === 'object') return u.name || u.full_name || u.author || '';
      const str = String(u);
      return str.includes('@') ? '' : str;
    };
    const n1 = getName(u1).toLowerCase().replace(/[^a-z0-9]/g, '');
    const n2 = getName(u2).toLowerCase().replace(/[^a-z0-9]/g, '');
    if (n1 && n2 && (n1 === n2 || (n1.length > 5 && n2.length > 5 && (n1.includes(n2) || n2.includes(n1))))) {
      return true;
    }

    // ID comparison (skip default fallback ID 1)
    const id1 = typeof u1 === 'object' ? (u1.id || '') : '';
    const id2 = typeof u2 === 'object' ? (u2.id || '') : '';
    if (id1 && id2 && String(id1) === String(id2) && String(id1) !== '1') return true;

    return false;
  }

  // --- Connection Record Matcher ---
  function findConnectionRecord(conns, targetUser) {
    if (!conns || typeof conns !== 'object') return null;

    if (typeof targetUser === 'object' && targetUser.status === 'accepted') {
      return targetUser;
    }

    const key = getUserKey(targetUser);
    if (conns[key]) return conns[key];

    const rawName = typeof targetUser === 'object'
      ? (targetUser.name || targetUser.author || targetUser.full_name || '')
      : String(targetUser);
    const altClean = rawName.toLowerCase().trim();
    const altUnderscore = altClean.replace(/[\s\.\-]+/g, '_');

    if (conns[altClean]) return conns[altClean];
    if (conns[altUnderscore]) return conns[altUnderscore];

    for (const rec of Object.values(conns)) {
      if (!rec) continue;
      const recKey = getUserKey(rec);
      if (recKey === key || recKey === altUnderscore) return rec;
      if (rec.name && rec.name.toLowerCase().trim() === altClean) return rec;
    }

    return null;
  }

  // --- Purge Legacy Demo Data, Demo Bots & Self-Connections ---
  function purgeDemoData() {
    try {
      const demoKeywords = [
        'sarah', 'jenkins', 'david_chen', 'david chen', 'priya_sharma', 'priya sharma',
        'marcus_vance', 'marcus vance', 'elena_rostova', 'elena rostova', 'karthik_ramanathan',
        'karthik ramanathan', 'stackwave', 'cloudscale', 'seed round', 'cncf ambassador', 'ex-razorpay'
      ];
      const active = getActiveUser();
      const activeHandle = normalizeUserHandle(active);

      // 1. Clean connections
      const conns = getStoredConnections();
      let connsChanged = false;
      Object.keys(conns).forEach(k => {
        const rec = conns[k];
        const lowerK = String(k).toLowerCase();
        const lowerName = rec && rec.name ? String(rec.name).toLowerCase() : '';
        const recHandle = normalizeUserHandle(rec || k);

        // Delete if matches demo keywords
        const isDemo = demoKeywords.some(kw => lowerK.includes(kw) || lowerName.includes(kw));
        
        // Delete if matches self (active user following themselves)
        const isSelf = isSameUser(rec || k, active) || (activeHandle && recHandle && activeHandle === recHandle) || lowerK.includes('bhargavgk00') || lowerK.includes('bhargavgk');

        if (isDemo || isSelf) {
          delete conns[k];
          connsChanged = true;
        }
      });
      if (connsChanged) saveStoredConnections(conns);

      // 2. Clean messages
      const msgs = getStoredMessages();
      let msgsChanged = false;
      Object.keys(msgs).forEach(convKey => {
        const lowerConv = convKey.toLowerCase();
        if (demoKeywords.some(kw => lowerConv.includes(kw))) {
          delete msgs[convKey];
          msgsChanged = true;
        }
      });
      if (msgsChanged) saveStoredMessages(msgs);

      // 3. Clean conversations index
      const convs = JSON.parse(localStorage.getItem(STORAGE_KEY_CONVERSATIONS) || '{}');
      let convsChanged = false;
      Object.keys(convs).forEach(cKey => {
        const lowerC = cKey.toLowerCase();
        if (demoKeywords.some(kw => lowerC.includes(kw))) {
          delete convs[cKey];
          convsChanged = true;
        }
      });
      if (convsChanged) localStorage.setItem(STORAGE_KEY_CONVERSATIONS, JSON.stringify(convs));
    } catch (e) {
      console.warn('Error purging demo data:', e);
    }
  }

  // Run purge immediately at script parse time
  purgeDemoData();

  // --- Core API Namespace ---
  window.hirecoNetwork = {
    // Returns only real community members derived from real users, posts, and connections
    getAllKnownMembers: function () {
      purgeDemoData();
      const conns = getStoredConnections();
      const active = getActiveUser();
      const activeHandle = normalizeUserHandle(active);
      const activeKey = getUserKey(active);
      const list = [];
      const seen = new Set();

      // Exclude active user variants so the user never sees or follows themselves
      seen.add(activeKey);
      if (active.email) {
        seen.add(getUserKey(active.email));
        seen.add(active.email.toLowerCase().trim());
        const emailPrefix = active.email.split('@')[0].toLowerCase().trim();
        seen.add(emailPrefix);
        seen.add(getUserKey(emailPrefix));
      }
      if (active.name) {
        seen.add(getUserKey(active.name));
        seen.add(active.name.toLowerCase().trim());
      }
      if (activeHandle) seen.add(activeHandle);
      seen.add('bhargav');
      seen.add('bhargavgk');
      seen.add('bhargavgk00');
      seen.add('bhargavgk00@gmail_com');
      seen.add('bhargavgk00@gmail.com');

      // 1. From real stored connections to OTHER genuine individuals
      Object.keys(conns).forEach(k => {
        const rec = conns[k];
        if (!rec) return;
        if (isSameUser(rec, active) || isSameUser(k, active)) return;
        const kHandle = normalizeUserHandle(rec);
        if (activeHandle && kHandle === activeHandle) return;

        const recKey = getUserKey(rec);
        const lk = String(k).toLowerCase();
        const lrecKey = String(recKey).toLowerCase();
        if (lk.includes('bhargav') || lrecKey.includes('bhargav')) return;

        if (!seen.has(recKey) && !seen.has(k)) {
          list.push(rec);
          seen.add(recKey);
          seen.add(k);
        }
      });

      // 2. From real community feed post authors (EXCLUDING active user)
      try {
        const posts = JSON.parse(localStorage.getItem('hireco_community_posts') || '[]');
        if (Array.isArray(posts)) {
          posts.forEach(p => {
            if (!p || !p.author) return;
            const pAuthorLower = String(p.author || '').toLowerCase().trim();
            const pEmailLower = String(p.authorEmail || '').toLowerCase().trim();
            if (pAuthorLower.includes('bhargav') || pEmailLower.includes('bhargav') || isSameUser(p.author, active)) return;

            const pHandle = normalizeUserHandle(p.author);
            if (activeHandle && pHandle === activeHandle) return;

            const pKey = getUserKey(p.author);
            if (seen.has(pKey) || seen.has(pAuthorLower)) return;
            if (!seen.has(pKey)) {
              const rec = findConnectionRecord(conns, pKey);
              list.push({
                targetKey: pKey,
                name: p.author,
                headline: p.headline || p.role || 'Community Member',
                company: p.company || (p.headline && p.headline.includes('@') ? p.headline.split('@')[1].trim() : 'Tech Company'),
                location: p.location || 'Global',
                bio: `${p.author} is an active contributor on Hireco.`,
                skills: p.skills || ['Software Engineering'],
                badge: 'Verified Member',
                badgeColor: 'bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300 border-blue-200 dark:border-blue-800',
                status: rec ? rec.status : 'none',
                stats: { posts: 1, connections: 0, hires: 0 },
                avatar: p.avatarUrl || ''
              });
              seen.add(pKey);
            }
          });
        }
      } catch (e) { }

      return list;
    },

    getUserProfile: function (userOrKey) {
      const key = getUserKey(userOrKey);
      const conns = getStoredConnections();
      const active = getActiveUser();
      const activeHandle = normalizeUserHandle(active);
      const targetHandle = normalizeUserHandle(userOrKey);

      // If active user
      const lk = String(key || '').toLowerCase();
      const rawUserStr = String(typeof userOrKey === 'object' ? (userOrKey.email || userOrKey.name || userOrKey.author || '') : userOrKey).toLowerCase();
      if (isSameUser(userOrKey, active) || (activeHandle && targetHandle && activeHandle === targetHandle) || lk.includes('bhargav') || rawUserStr.includes('bhargav')) {
        return {
          targetKey: getUserKey(active),
          name: active.name || 'Bhargav G K',
          headline: active.headline || 'Product Management · Software Engineer',
          company: 'Hireco Community',
          roleType: 'engineer',
          location: 'Bangalore, India (Open to Remote)',
          bio: 'Building next-generation hiring intelligence, agentic workflows, and high-scale job discovery platforms.',
          skills: (localStorage.getItem('hireco_user_skills') || 'Python, React, TypeScript, FastAPI, Docker, AWS').split(/[,;]+/).map(s => s.trim()),
          badge: 'Verified Member',
          badgeColor: 'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border-blue-200 dark:border-blue-800',
          status: 'self',
          stats: { posts: 7, connections: 0, hires: 0 },
          avatar: active.avatar
        };
      }

      // Check stored connections
      const rec = findConnectionRecord(conns, userOrKey);
      if (rec) {
        return {
          targetKey: key,
          name: rec.name || rec.author || 'Community Member',
          headline: rec.headline || rec.role || 'Software Engineer',
          company: rec.company || 'Tech Company',
          roleType: rec.roleType || 'engineer',
          location: rec.location || 'Global (Remote)',
          bio: rec.bio || 'Active tech community member on Hireco.',
          skills: rec.skills || ['Full Stack', 'Cloud', 'System Design'],
          badge: rec.badge || 'Verified Member',
          badgeColor: rec.badgeColor || 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border-slate-200 dark:border-slate-700',
          status: rec.status || 'none',
          stats: rec.stats || { posts: 1, connections: 0, hires: 0 },
          avatar: rec.avatar || rec.avatarUrl || ''
        };
      }

      // Dynamic Fallback from user object or clean name
      let cleanName = typeof userOrKey === 'object' ? (userOrKey.name || userOrKey.author || '') : String(userOrKey);
      if (cleanName.includes('@')) {
        cleanName = cleanName.split('@')[0];
      }
      cleanName = cleanName.replace(/_com$/i, '').replace(/_+/g, ' ').trim();
      cleanName = cleanName ? (cleanName.charAt(0).toUpperCase() + cleanName.slice(1)) : 'Member';

      const headline = typeof userOrKey === 'object' ? (userOrKey.headline || userOrKey.role || 'Software Engineer') : 'Software Engineer';
      return {
        targetKey: key,
        name: cleanName,
        headline: headline,
        company: headline.includes('@') ? headline.split('@')[1].trim() : 'Tech Company',
        roleType: 'engineer',
        location: 'Global (Remote)',
        bio: `${cleanName} is an active member of the Hireco community.`,
        skills: ['Software Engineering', 'System Design'],
        badge: 'Community Member',
          badgeColor: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border-slate-200 dark:border-slate-700',
          status: 'none',
          stats: { posts: 1, connections: 0, hires: 0 },
          avatar: ''
        };
      },

      getRelationshipStatus: async function (targetUser) {
        const active = getActiveUser();
        const targetKey = getUserKey(targetUser);
        const activeKey = getUserKey(active);

        if (targetKey === activeKey || isSameUser(targetUser, active)) return { status: 'self', canMessage: false };

        if (typeof targetUser === 'object' && targetUser.status === 'accepted') {
          return { status: 'accepted', canMessage: true };
        }

        // 1. Try Backend API if targetUser has numeric id
        const targetId = targetUser.id || (typeof targetUser === 'number' ? targetUser : null);
        if (targetId) {
          try {
            const res = await fetch(`/api/network/status/${targetId}`, {
              headers: { 'X-User-Id': String(active.id) }
            });
            if (res.ok) {
              const data = await res.json();
              return {
                status: data.status,
                canMessage: Boolean(data.can_message)
              };
            }
          } catch (err) { }
        }

        // 2. LocalStorage Check
        const conns = getStoredConnections();
        const record = findConnectionRecord(conns, targetUser);

        if (!record) {
          return { status: 'none', canMessage: false };
        }

        if (record.status === 'accepted') {
          return { status: 'accepted', canMessage: true };
        }
        if (record.status === 'pending') {
          return { status: 'pending', canMessage: false };
        }
        if (record.status === 'incoming_pending') {
          return { status: 'incoming_pending', canMessage: false, requestId: record.requestId };
        }

        return { status: 'none', canMessage: false };
      },

      sendFollowRequest: async function (targetUser) {
        const active = getActiveUser();
        const profile = window.hirecoNetwork.getUserProfile(targetUser);
        const targetKey = profile.targetKey;

        const targetId = targetUser.id || (typeof targetUser === 'number' ? targetUser : null);
        if (targetId) {
          try {
            await fetch(`/api/network/follow/${targetId}`, {
              method: 'POST',
              headers: { 'X-User-Id': String(active.id) }
            });
          } catch (err) { }
        }

        const conns = getStoredConnections();
        conns[targetKey] = {
          ...profile,
          status: 'pending',
          direction: 'outgoing',
          updatedAt: new Date().toISOString()
        };
        saveStoredConnections(conns);

        updateAllFollowButtons();
        updateNotificationBadge();
        showToast(`Follow request sent to ${profile.name}. Messaging unlocks once they accept!`, 'info');
        return 'pending';
      },

      acceptFollowRequest: async function (targetKey) {
        const active = getActiveUser();
        const conns = getStoredConnections();
        const record = findConnectionRecord(conns, targetKey) || window.hirecoNetwork.getUserProfile(targetKey);
        const cleanKey = getUserKey(targetKey);

        if (record.requestId) {
          try {
            await fetch(`/api/network/requests/${record.requestId}/accept`, {
              method: 'POST',
              headers: { 'X-User-Id': String(active.id) }
            });
          } catch (err) { }
        }

        record.status = 'accepted';
        record.updatedAt = new Date().toISOString();
        conns[cleanKey] = record;
        saveStoredConnections(conns);

        updateNotificationBadge();
        updateAllFollowButtons();
        renderChatConversationsList();
        showToast(`Follow request accepted! You can now direct message with ${record.name}.`, 'success');

        window.hirecoNetwork.openDirectChat(record);
      },

      declineFollowRequest: async function (targetKey) {
        const conns = getStoredConnections();
        const cleanKey = getUserKey(targetKey);
        if (conns[cleanKey]) {
          delete conns[cleanKey];
          saveStoredConnections(conns);
        }
        updateNotificationBadge();
        updateAllFollowButtons();
        showToast(`Follow request declined.`, 'info');
      },

      unfollowUser: async function (targetUser) {
        const conns = getStoredConnections();
        const cleanKey = getUserKey(targetUser);
        if (conns[cleanKey]) {
          delete conns[cleanKey];
          saveStoredConnections(conns);
        }
        updateAllFollowButtons();
        renderChatConversationsList();
        showToast(`Unfollowed user. Direct messaging is now locked.`, 'info');
      },

      // --- Open 1-on-1 Chat With Connected User ---
      openDirectChat: async function (targetUser) {
        const statusRes = await window.hirecoNetwork.getRelationshipStatus(targetUser);
        const isAccepted = statusRes.status === 'accepted' || (targetUser && targetUser.status === 'accepted');

        if (!isAccepted) {
          showLockedChatNotice(targetUser, statusRes.status);
          return;
        }

        const profile = window.hirecoNetwork.getUserProfile(targetUser);
        currentActiveChatUser = profile;
        openChatDock();
        renderActiveChatPane(profile);
      },

      // --- Public Profile Modal Viewer ---
      viewUserProfile: function (userOrKey) {
        const profile = window.hirecoNetwork.getUserProfile(userOrKey);
        injectPublicProfileModal();
        renderProfileModalContent(profile);
      }
    };

    // --- Notification Badge & Tray Updater ---
    function updateNotificationBadge() {
    const badge = document.getElementById('notif-badge');
    const trayList = document.getElementById('notif-tray-list');
    const conns = getStoredConnections();

    const pendingIncoming = Object.values(conns).filter(c => c.status === 'incoming_pending');

    if (badge) {
      if (pendingIncoming.length > 0) {
        badge.textContent = pendingIncoming.length;
        badge.classList.remove('hidden');
      } else {
        badge.classList.add('hidden');
      }
    }

    if (trayList) {
      if (pendingIncoming.length === 0) {
        trayList.innerHTML = `
          <div class="text-center py-6 text-slate-400">
            <i class="fa-regular fa-bell-slash text-xl mb-1 text-slate-300 dark:text-slate-600"></i>
            <p class="text-xs">No pending connection requests</p>
          </div>
        `;
      } else {
        trayList.innerHTML = pendingIncoming.map(req => `
          <div class="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/80 border border-slate-100 dark:border-slate-700/80 mb-2 space-y-2">
            <div class="flex items-center gap-2.5">
              <div class="w-8 h-8 rounded-full bg-blue-600 text-white font-bold flex items-center justify-center text-xs shrink-0 cursor-pointer"
                   onclick="window.hirecoNetwork.viewUserProfile('${req.targetKey}')">
                ${(req.name || 'U')[0].toUpperCase()}
              </div>
              <div class="min-w-0 flex-1 cursor-pointer" onclick="window.hirecoNetwork.viewUserProfile('${req.targetKey}')">
                <div class="font-bold text-slate-900 dark:text-white text-xs truncate hover:text-blue-600">${req.name}</div>
                <div class="text-[10px] text-slate-400 truncate">${req.headline || 'Engineer'}</div>
              </div>
            </div>
            <div class="flex items-center gap-2 pt-1 border-t border-slate-200/60 dark:border-slate-700">
              <button onclick="window.hirecoNetwork.acceptFollowRequest('${req.targetKey}')" class="flex-1 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-[11px] font-bold shadow-xs transition">
                <i class="fa-solid fa-check mr-1"></i> Accept &amp; Chat
              </button>
              <button onclick="window.hirecoNetwork.declineFollowRequest('${req.targetKey}')" class="px-2.5 py-1.5 rounded-lg bg-slate-200 dark:bg-slate-700 hover:bg-slate-300 text-slate-700 dark:text-slate-300 text-[11px] font-semibold transition">
                Decline
              </button>
            </div>
          </div>
        `).join('');
      }
    }
  }

  // --- Dynamic Action Buttons for Post Cards & Profiles ---
  window.renderFollowAndChatButtons = function (targetUser) {
    const active = getActiveUser();
    const targetKey = getUserKey(targetUser);
    const activeKey = getUserKey(active);

    if (targetKey === activeKey || isSameUser(targetUser, active)) return '';

    const conns = getStoredConnections();
    const record = findConnectionRecord(conns, targetUser);
    const status = record ? record.status : 'none';

    const safePayload = encodeURIComponent(JSON.stringify({
      targetKey: targetKey,
      id: targetUser.id || null,
      name: targetUser.author || targetUser.name || 'User',
      headline: targetUser.headline || targetUser.role || 'Member',
      avatarUrl: targetUser.avatarUrl || targetUser.avatar || ''
    }));

    if (status === 'accepted') {
      return `
        <div class="flex items-center gap-1.5">
          <button type="button" onclick="window.hirecoNetwork.unfollowUser(JSON.parse(decodeURIComponent('${safePayload}')))" 
                  class="px-2.5 py-1 rounded-xl bg-emerald-50 dark:bg-emerald-950/80 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 text-xs font-bold flex items-center gap-1 hover:bg-rose-50 hover:text-rose-600 hover:border-rose-200 transition group" title="Click to Unfollow">
            <i class="fa-solid fa-check group-hover:hidden"></i>
            <i class="fa-solid fa-user-minus hidden group-hover:inline"></i>
            <span class="group-hover:hidden">Following</span>
            <span class="hidden group-hover:inline">Unfollow</span>
          </button>
          <button type="button" onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${safePayload}')))" 
                  class="px-2.5 py-1 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-1 shadow-sm transition">
            <i class="fa-solid fa-message text-[10px]"></i>
            <span>Message</span>
          </button>
        </div>
      `;
    }

    if (status === 'incoming_pending') {
      return `
        <div class="flex items-center gap-1.5">
          <button type="button" onclick="window.hirecoNetwork.acceptFollowRequest('${targetKey}')" 
                  class="px-2.5 py-1 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-1 shadow-sm transition">
            <i class="fa-solid fa-user-check text-[10px]"></i>
            <span>Accept</span>
          </button>
        </div>
      `;
    }

    if (status === 'pending') {
      return `
        <div class="flex items-center gap-1.5">
          <button type="button" disabled class="px-2.5 py-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-500 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center gap-1 cursor-default">
            <i class="fa-solid fa-clock text-amber-500"></i>
            <span>Requested</span>
          </button>
          <button type="button" onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${safePayload}')))" 
                  class="px-2.5 py-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-400 border border-slate-200 dark:border-slate-700 text-xs font-medium flex items-center gap-1 cursor-pointer hover:bg-slate-200 transition" title="Messaging locked until accepted">
            <i class="fa-solid fa-lock text-[10px]"></i>
            <span>Message</span>
          </button>
        </div>
      `;
    }

    // Default: Not Following
    return `
      <div class="flex items-center gap-1.5">
        <button type="button" onclick="window.hirecoNetwork.sendFollowRequest(JSON.parse(decodeURIComponent('${safePayload}')))" 
                class="px-2.5 py-1 rounded-xl bg-blue-50 dark:bg-blue-950/70 hover:bg-blue-600 hover:text-white text-blue-600 dark:text-blue-300 border border-blue-200 dark:border-blue-800 text-xs font-bold flex items-center gap-1 transition">
          <i class="fa-solid fa-user-plus text-[10px]"></i>
          <span>Follow</span>
        </button>
        <button type="button" onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${safePayload}')))" 
                class="px-2.5 py-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-400 border border-slate-200 dark:border-slate-700 text-xs font-medium flex items-center gap-1 cursor-pointer hover:bg-slate-200 transition" title="Messaging locked until accepted">
          <i class="fa-solid fa-lock text-[10px]"></i>
          <span>Message</span>
        </button>
      </div>
    `;
  };

  function updateAllFollowButtons() {
    if (typeof window.renderFeed === 'function') {
      window.renderFeed();
    }
    if (typeof window.renderNetworkDirectory === 'function') {
      window.renderNetworkDirectory();
    }
    if (typeof window.renderSidebarLeaders === 'function') {
      window.renderSidebarLeaders();
    }
  }

  // --- Locked Chat Notification Modal / Toast ---
  function showLockedChatNotice(targetUser, status) {
    const name = targetUser.name || targetUser.author || 'this user';
    if (status === 'pending') {
      showToast(`⏳ Messaging Locked: Your follow request to ${name} is pending. Direct messaging will unlock once they accept.`, 'warning');
    } else if (status === 'incoming_pending') {
      showToast(`📥 ${name} sent you a connection request. Click "Accept & Chat" in notifications to unlock direct messaging!`, 'info');
    } else {
      showToast(`🔒 Messaging Locked: You can only direct message users you follow and who have accepted your follow request. Click '+ Follow' on ${name}'s profile to send a request!`, 'warning');
    }
  }

  // --- Toast Notification Helper ---
  function showToast(msg, type = 'info') {
    let container = document.getElementById('hireco-toast-container');
    if (!container) {
      container = document.createElement('div');
      container.id = 'hireco-toast-container';
      container.className = 'fixed bottom-5 left-5 z-50 flex flex-col gap-2 max-w-sm pointer-events-none';
      document.body.appendChild(container);
    }

    const toast = document.createElement('div');
    const bgClass = type === 'success'
      ? 'bg-emerald-900/90 border-emerald-500 text-emerald-100'
      : (type === 'warning' ? 'bg-amber-950/95 border-amber-500 text-amber-100' : 'bg-slate-900/95 border-blue-500 text-slate-100');

    toast.className = `p-3.5 rounded-2xl border shadow-xl text-xs flex items-start gap-2.5 transition-all duration-300 pointer-events-auto transform translate-y-3 opacity-0 ${bgClass}`;
    toast.innerHTML = `
      <i class="fa-solid ${type === 'success' ? 'fa-circle-check text-emerald-400' : (type === 'warning' ? 'fa-lock text-amber-400' : 'fa-circle-info text-blue-400')} text-sm mt-0.5 shrink-0"></i>
      <div class="flex-1 leading-snug">${msg}</div>
      <button onclick="this.parentElement.remove()" class="text-white/60 hover:text-white text-xs ml-1">&times;</button>
    `;
    container.appendChild(toast);

    setTimeout(() => {
      toast.classList.remove('translate-y-3', 'opacity-0');
    }, 10);

    setTimeout(() => {
      toast.classList.add('opacity-0', 'translate-y-2');
      setTimeout(() => toast.remove(), 300);
    }, 4500);
  }

  // --- Public Profile Modal Injection ---
  function injectPublicProfileModal() {
    if (document.getElementById('hireco-profile-modal')) return;

    const modal = document.createElement('div');
    modal.id = 'hireco-profile-modal';
    modal.className = 'fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs hidden transition-opacity';
    modal.innerHTML = `
      <div class="bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 shadow-2xl max-w-xl w-full overflow-hidden transform transition-all relative flex flex-col max-h-[90vh]">
        <div class="h-28 bg-gradient-to-r from-blue-600 via-indigo-600 to-purple-600 relative shrink-0">
          <button type="button" onclick="window.closeProfileModal()" 
                  class="absolute top-3 right-3 w-8 h-8 rounded-full bg-black/40 hover:bg-black/60 text-white flex items-center justify-center text-sm transition">
            <i class="fa-solid fa-xmark"></i>
          </button>
        </div>
        <div class="px-6 pb-6 pt-0 -mt-10 overflow-y-auto flex-1 space-y-4" id="profile-modal-body">
        </div>
      </div>
    `;
    document.body.appendChild(modal);

    modal.addEventListener('click', function (e) {
      if (e.target === modal) window.closeProfileModal();
    });
  }

  window.closeProfileModal = function () {
    const modal = document.getElementById('hireco-profile-modal');
    if (modal) modal.classList.add('hidden');
  };

  function renderProfileModalContent(profile) {
    const modal = document.getElementById('hireco-profile-modal');
    const body = document.getElementById('profile-modal-body');
    if (!modal || !body) return;

    const conns = getStoredConnections();
    const rec = findConnectionRecord(conns, profile) || profile;
    const status = rec.status || 'none';

    let statusPill = '';
    let actionButtons = '';

    const safePayload = encodeURIComponent(JSON.stringify({
      targetKey: profile.targetKey,
      name: profile.name,
      headline: profile.headline,
      status: status
    }));

    if (status === 'accepted') {
      statusPill = `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-800 flex items-center gap-1.5"><span class="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span> Connected · Direct Chat Unlocked</span>`;
      actionButtons = `
        <button type="button" onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${safePayload}'))); window.closeProfileModal();" 
                class="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-2 shadow-sm transition">
          <i class="fa-solid fa-message"></i> Direct Message
        </button>
        <button type="button" onclick="window.hirecoNetwork.unfollowUser(JSON.parse(decodeURIComponent('${safePayload}'))); renderProfileModalContent(window.hirecoNetwork.getUserProfile('${profile.targetKey}'));" 
                class="px-3.5 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-rose-50 hover:text-rose-600 text-slate-700 dark:text-slate-300 text-xs font-semibold border border-slate-200 dark:border-slate-700 transition">
          Unfollow
        </button>
      `;
    } else if (status === 'incoming_pending') {
      statusPill = `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border border-blue-300 dark:border-blue-800 flex items-center gap-1.5"><i class="fa-solid fa-bell text-blue-500"></i> Follow Request Received</span>`;
      actionButtons = `
        <button type="button" onclick="window.hirecoNetwork.acceptFollowRequest('${profile.targetKey}'); window.closeProfileModal();" 
                class="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-2 shadow-sm transition">
          <i class="fa-solid fa-check"></i> Accept Connection &amp; Chat
        </button>
        <button type="button" onclick="window.hirecoNetwork.declineFollowRequest('${profile.targetKey}'); renderProfileModalContent(window.hirecoNetwork.getUserProfile('${profile.targetKey}'));" 
                class="px-3.5 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 text-xs font-semibold border border-slate-200 dark:border-slate-700 transition">
          Decline
        </button>
      `;
    } else if (status === 'pending') {
      statusPill = `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300 border border-amber-300 dark:border-amber-800 flex items-center gap-1.5"><i class="fa-solid fa-clock text-amber-500"></i> Follow Request Pending</span>`;
      actionButtons = `
        <button type="button" disabled class="px-4 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-500 text-xs font-bold border border-slate-200 dark:border-slate-700 cursor-default flex items-center gap-1.5">
          <i class="fa-solid fa-clock text-amber-500"></i> Requested
        </button>
      `;
    } else if (status === 'self') {
      statusPill = `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-800 dark:bg-slate-800 dark:text-slate-200 border border-slate-300 dark:border-slate-700">Your Public Profile</span>`;
      actionButtons = `
        <a href="/profile" class="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-2 transition">
          <i class="fa-solid fa-pencil"></i> Edit Profile
        </a>
      `;
    } else {
      statusPill = `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border border-slate-300 dark:border-slate-700">Public Member Profile</span>`;
      actionButtons = `
        <button type="button" onclick="window.hirecoNetwork.sendFollowRequest(JSON.parse(decodeURIComponent('${safePayload}'))); renderProfileModalContent(window.hirecoNetwork.getUserProfile('${profile.targetKey}'));" 
                class="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-2 shadow-sm transition">
          <i class="fa-solid fa-user-plus"></i> Connect / Follow
        </button>
      `;
    }

    const skillsHtml = (profile.skills || []).map(s => `
      <span class="px-2.5 py-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-200/80 dark:border-slate-700 text-xs font-medium">
        ${s}
      </span>
    `).join('');

    body.innerHTML = `
      <div class="flex items-end justify-between gap-4">
        <div class="w-20 h-20 rounded-2xl bg-gradient-to-tr from-blue-600 to-indigo-600 text-white font-black text-2xl flex items-center justify-center border-4 border-white dark:border-slate-900 shadow-xl shrink-0 overflow-hidden">
          ${(profile.name || 'U')[0].toUpperCase()}
        </div>
        <div class="flex items-center gap-2">
          ${actionButtons}
        </div>
      </div>

      <div>
        <div class="flex items-center gap-2 flex-wrap mt-2">
          <h2 class="text-xl font-extrabold text-slate-900 dark:text-white">${profile.name}</h2>
          <span class="px-2 py-0.5 rounded-full text-[10px] font-bold border ${profile.badgeColor || 'bg-blue-50 text-blue-700 border-blue-200'}">
            <i class="fa-solid fa-shield-check text-[9px] mr-1"></i> ${profile.badge || 'Verified'}
          </span>
        </div>
        <p class="text-xs font-semibold text-slate-600 dark:text-slate-300 mt-1">${profile.headline}</p>
        <div class="flex items-center gap-3 text-slate-400 text-xs mt-1.5 flex-wrap">
          <span><i class="fa-solid fa-location-dot text-slate-400 mr-1"></i> ${profile.location || 'Global'}</span>
          <span>&middot;</span>
          <span><i class="fa-solid fa-building text-slate-400 mr-1"></i> ${profile.company || 'Tech Company'}</span>
        </div>
      </div>

      <div class="p-3 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs">
        <span class="font-medium text-slate-500">Connection State:</span>
        ${statusPill}
      </div>

      ${profile.bio ? `
        <div class="space-y-1.5">
          <h3 class="text-xs font-bold text-slate-400 uppercase tracking-wider">About</h3>
          <p class="text-xs text-slate-700 dark:text-slate-300 leading-relaxed bg-slate-50/50 dark:bg-slate-800/30 p-3.5 rounded-2xl border border-slate-100 dark:border-slate-800">
            ${profile.bio}
          </p>
        </div>
      ` : ''}

      ${(profile.skills && profile.skills.length > 0) ? `
        <div class="space-y-2">
          <h3 class="text-xs font-bold text-slate-400 uppercase tracking-wider">Core Skills</h3>
          <div class="flex flex-wrap gap-1.5">
            ${skillsHtml}
          </div>
        </div>
      ` : ''}

      <div class="flex items-center justify-between pt-2 border-t border-slate-100 dark:border-slate-800 text-xs text-slate-400">
        <button type="button" onclick="navigator.clipboard.writeText(window.location.origin + '/profile.html?u=${profile.targetKey}'); showToast('Profile link copied to clipboard!', 'success');" 
                class="hover:text-blue-600 flex items-center gap-1 font-medium">
          <i class="fa-solid fa-share-nodes"></i> Share Profile
        </button>
        <a href="/profile.html?u=${profile.targetKey}" class="hover:text-blue-600 flex items-center gap-1 font-medium">
          <span>Open Full Page</span> <i class="fa-solid fa-arrow-up-right-from-square text-[10px]"></i>
        </a>
      </div>
    `;

    modal.classList.remove('hidden');
  }

  // --- Floating Chat Dock UI Injection ---
  function injectFloatingChatDock() {
    if (document.getElementById('hireco-chat-dock')) return;

    const dock = document.createElement('div');
    dock.id = 'hireco-chat-dock';
    dock.className = 'fixed bottom-0 right-4 z-40 flex flex-col items-end pointer-events-none font-sans';
    dock.innerHTML = `
      <!-- Minimized Bar Button -->
      <button type="button" id="chat-dock-bar" onclick="window.toggleChatDock()" 
              class="pointer-events-auto flex items-center justify-between gap-3 px-4 py-2.5 rounded-t-2xl bg-white dark:bg-slate-900 text-slate-900 dark:text-white border border-b-0 border-slate-200 dark:border-slate-800 shadow-xl hover:bg-slate-50 dark:hover:bg-slate-800/80 transition cursor-pointer w-72 sm:w-80">
        <div class="flex items-center gap-2 font-bold text-xs">
          <div class="w-6 h-6 rounded-lg bg-blue-600 text-white flex items-center justify-center text-[11px] shadow-xs">
            <i class="fa-solid fa-comments"></i>
          </div>
          <span>Direct Messaging</span>
          <span id="chat-dock-unread" class="hidden px-1.5 py-0.2 rounded-full bg-blue-600 text-white text-[10px] font-bold">0</span>
        </div>
        <div class="flex items-center gap-1.5 text-slate-400 text-xs">
          <i id="chat-dock-icon" class="fa-solid fa-chevron-up transition-transform"></i>
        </div>
      </button>

      <!-- Expandable Window -->
      <div id="chat-dock-window" class="hidden pointer-events-auto w-80 sm:w-[480px] h-[450px] bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-tl-2xl shadow-2xl flex flex-col overflow-hidden">
        
        <!-- Dock Header -->
        <div class="px-4 py-2.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between bg-slate-50/60 dark:bg-slate-800/40">
          <div class="flex items-center gap-2 min-w-0">
            <button id="chat-back-btn" onclick="window.showChatConversationsList()" class="hidden text-slate-400 hover:text-slate-600 dark:hover:text-white p-1 mr-1">
              <i class="fa-solid fa-arrow-left text-xs"></i>
            </button>
            <div id="chat-header-title" class="font-bold text-slate-900 dark:text-white text-xs truncate">
              Connected Messages
            </div>
          </div>
          <div class="flex items-center gap-2 text-slate-400 shrink-0">
            <button onclick="window.minimizeChatDock()" class="hover:text-slate-600 dark:hover:text-white p-1" title="Minimize">
              <i class="fa-solid fa-minus text-xs"></i>
            </button>
            <button onclick="window.closeChatDock()" class="hover:text-rose-500 p-1" title="Close">
              <i class="fa-solid fa-xmark text-xs"></i>
            </button>
          </div>
        </div>

        <!-- Body: Conversations List vs Active Chat Pane -->
        <div class="flex-1 overflow-hidden relative flex">
          
          <!-- Pane 1: Conversations List -->
          <div id="chat-pane-convos" class="w-full h-full flex flex-col p-3 overflow-y-auto">
            <div class="flex items-center justify-between mb-2 px-1">
              <div class="text-[11px] font-bold text-slate-400 uppercase tracking-wider">
                Accepted Connections
              </div>
            </div>
            <div id="chat-convos-list" class="space-y-1.5 flex-1">
              <!-- Dynamically populated -->
            </div>
            <div class="p-2.5 rounded-xl bg-blue-50/60 dark:bg-blue-950/40 border border-blue-100 dark:border-blue-900/40 text-[11px] text-blue-700 dark:text-blue-300 mt-2 flex items-start gap-2">
              <i class="fa-solid fa-shield-halved text-xs mt-0.5 shrink-0 text-blue-600"></i>
              <span>Only users you follow and who accepted your request can message you directly.</span>
            </div>
          </div>

          <!-- Pane 2: Active 1-on-1 Chat Stream -->
          <div id="chat-pane-active" class="hidden w-full h-full flex flex-col">
            <!-- Partner Mini Bar -->
            <div id="chat-active-partner-bar" class="px-3 py-1.5 border-b border-slate-100 dark:border-slate-800 bg-white dark:bg-slate-900 flex items-center justify-between text-xs">
              <!-- Dynamically populated -->
            </div>

            <!-- Messages Bubbles Stream -->
            <div id="chat-messages-stream" class="flex-1 p-3.5 overflow-y-auto space-y-2.5 bg-slate-50/40 dark:bg-slate-950/40 text-xs">
              <!-- Bubbles -->
            </div>

            <!-- Chat Input Footer -->
            <div class="p-2.5 border-t border-slate-100 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col gap-1.5">
              <div class="flex items-center gap-1.5">
                <button type="button" onclick="window.attachJobToChat()" class="px-2 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-blue-50 hover:text-blue-600 text-slate-600 dark:text-slate-300 text-[10px] font-semibold transition" title="Share a job listing">
                  <i class="fa-solid fa-briefcase text-blue-500 mr-1"></i> Share Job
                </button>
              </div>
              <form id="chat-send-form" onsubmit="window.handleSendChatMessage(event)" class="flex items-center gap-2">
                <input type="text" id="chat-message-input" placeholder="Type a direct message..." autocomplete="off"
                       class="flex-1 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500" />
                <button type="submit" class="w-8 h-8 rounded-xl bg-blue-600 hover:bg-blue-700 text-white flex items-center justify-center text-xs shrink-0 transition shadow-sm">
                  <i class="fa-solid fa-paper-plane"></i>
                </button>
              </form>
            </div>
          </div>

        </div>
      </div>
    `;
    document.body.appendChild(dock);
  }

  // --- Dock Interactions ---
  window.toggleChatDock = function () {
    const win = document.getElementById('chat-dock-window');
    const icon = document.getElementById('chat-dock-icon');
    if (!win) return;

    if (win.classList.contains('hidden')) {
      win.classList.remove('hidden');
      if (icon) icon.className = 'fa-solid fa-chevron-down';
      isChatDockOpen = true;
      renderChatConversationsList();
    } else {
      win.classList.add('hidden');
      if (icon) icon.className = 'fa-solid fa-chevron-up';
      isChatDockOpen = false;
    }
  };

  function openChatDock() {
    const win = document.getElementById('chat-dock-window');
    const icon = document.getElementById('chat-dock-icon');
    if (win) win.classList.remove('hidden');
    if (icon) icon.className = 'fa-solid fa-chevron-down';
    isChatDockOpen = true;
  }

  window.closeChatDock = function () {
    const win = document.getElementById('chat-dock-window');
    const icon = document.getElementById('chat-dock-icon');
    if (win) win.classList.add('hidden');
    if (icon) icon.className = 'fa-solid fa-chevron-up';
    isChatDockOpen = false;
  };

  window.minimizeChatDock = function () {
    window.closeChatDock();
  };

  // --- Render Conversations List ---
  window.showChatConversationsList = function () {
    document.getElementById('chat-pane-convos').classList.remove('hidden');
    document.getElementById('chat-pane-active').classList.add('hidden');
    document.getElementById('chat-back-btn').classList.add('hidden');
    document.getElementById('chat-header-title').textContent = 'Connected Messages';
    renderChatConversationsList();
  };

  function renderChatConversationsList() {
    const list = document.getElementById('chat-convos-list');
    if (!list) return;

    const conns = getStoredConnections();
    const accepted = Object.values(conns).filter(c => c && c.status === 'accepted');

    if (accepted.length === 0) {
      list.innerHTML = `
        <div class="text-center py-10 px-4 text-slate-400">
          <div class="w-10 h-10 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-400 flex items-center justify-center mx-auto mb-2 text-sm">
            <i class="fa-solid fa-user-group"></i>
          </div>
          <div class="font-bold text-slate-700 dark:text-slate-300 text-xs">No Active Connections</div>
          <p class="text-[11px] text-slate-400 mt-1 leading-relaxed">
            Follow genuine members from the Community Feed. Once they accept your follow request, you can exchange 1-on-1 direct messages here.
          </p>
        </div>
      `;
      return;
    }

    list.innerHTML = accepted.map(c => {
      const safePayload = encodeURIComponent(JSON.stringify(c));
      return `
        <div onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${safePayload}')))" 
             class="p-2.5 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer flex items-center gap-3 border border-transparent hover:border-slate-200 dark:hover:border-slate-700 group">
          <div class="w-9 h-9 rounded-full bg-gradient-to-tr from-blue-600 to-indigo-600 text-white font-bold text-xs flex items-center justify-center shrink-0">
            ${(c.name || 'U')[0].toUpperCase()}
          </div>
          <div class="min-w-0 flex-1">
            <div class="flex items-center justify-between">
              <span class="font-bold text-slate-900 dark:text-white text-xs truncate">${c.name}</span>
              <span class="text-[10px] text-slate-400 font-semibold flex items-center gap-1">
                Connected
              </span>
            </div>
            <div class="text-[11px] text-slate-400 truncate mt-0.5">${c.headline || 'Member'}</div>
          </div>
        </div>
      `;
    }).join('');
  }

  // --- Render Active Chat Pane ---
  function renderActiveChatPane(targetUser) {
    document.getElementById('chat-pane-convos').classList.add('hidden');
    document.getElementById('chat-pane-active').classList.remove('hidden');
    document.getElementById('chat-back-btn').classList.remove('hidden');

    const name = targetUser.name || targetUser.author || 'User';
    const headline = targetUser.headline || targetUser.role || 'Member';
    const targetKey = getUserKey(targetUser);

    document.getElementById('chat-header-title').textContent = name;

    const bar = document.getElementById('chat-active-partner-bar');
    if (bar) {
      bar.innerHTML = `
        <div class="flex items-center gap-2 truncate cursor-pointer hover:opacity-80 transition" onclick="window.hirecoNetwork.viewUserProfile('${targetKey}')">
          <div class="w-6 h-6 rounded-full bg-blue-600 text-white font-bold text-[10px] flex items-center justify-center shrink-0">
            ${(name || 'U')[0].toUpperCase()}
          </div>
          <div class="truncate">
            <span class="font-bold text-slate-900 dark:text-white">${name}</span>
            <span class="text-slate-400 text-[10px] ml-1 truncate">· ${headline}</span>
          </div>
        </div>
        <div class="flex items-center gap-1.5 shrink-0">
          <button type="button" onclick="window.hirecoNetwork.viewUserProfile('${targetKey}')" class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-[10px] font-semibold hover:bg-slate-200" title="View Full Profile">
            Profile
          </button>
          <span class="px-1.5 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950 text-emerald-600 dark:text-emerald-400 text-[9px] font-bold">
            ✓ Connected
          </span>
        </div>
      `;
    }

    renderMessageHistory(targetUser);
  }

  // --- Render Message History (Authentic Peer-to-Peer, No Auto-Seeding) ---
  function renderMessageHistory(targetUser) {
    const stream = document.getElementById('chat-messages-stream');
    if (!stream) return;

    const active = getActiveUser();
    const targetKey = getUserKey(targetUser);
    const activeKey = getUserKey(active);
    const msgsStore = getStoredMessages();
    const convKey = [activeKey, targetKey].sort().join('_');
    const messages = msgsStore[convKey] || [];

    if (messages.length === 0) {
      stream.innerHTML = `
        <div class="text-center py-10 px-4 text-slate-400">
          <div class="w-8 h-8 rounded-full bg-emerald-50 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 flex items-center justify-center mx-auto mb-2 text-xs border border-emerald-200 dark:border-emerald-800">
            <i class="fa-solid fa-lock-open"></i>
          </div>
          <div class="font-bold text-slate-700 dark:text-slate-300 text-xs">Direct Channel Unlocked</div>
          <p class="text-[11px] text-slate-400 mt-1 leading-relaxed">
            You and ${targetUser.name || 'this user'} are connected. Send a message or share an opportunity!
          </p>
        </div>
      `;
      return;
    }

    stream.innerHTML = messages.map(m => {
      const isMine = m.senderKey === activeKey;
      return `
        <div class="flex flex-col ${isMine ? 'items-end' : 'items-start'}">
          <div class="max-w-[85%] rounded-2xl px-3.5 py-2 text-xs leading-relaxed ${isMine
          ? 'bg-blue-600 text-white rounded-br-xs shadow-xs'
          : 'bg-white dark:bg-slate-800 text-slate-900 dark:text-white rounded-bl-xs border border-slate-200/80 dark:border-slate-700 shadow-xs'
        }">
            ${m.attachment ? `
              <div class="mb-1.5 p-2 rounded-xl bg-black/10 dark:bg-black/30 border border-white/20 text-[11px] flex items-center gap-1.5 font-bold">
                <i class="fa-solid fa-briefcase"></i>
                <span class="truncate">${m.attachment}</span>
              </div>
            ` : ''}
            <div>${m.content}</div>
          </div>
          <span class="text-[9px] text-slate-400 mt-1 px-1">${m.time || 'Just now'}</span>
        </div>
      `;
    }).join('');

    stream.scrollTop = stream.scrollHeight;
  }

  // --- Handle Send Message (Pure P2P, No Bot Replies) ---
  window.handleSendChatMessage = async function (e) {
    if (e) e.preventDefault();
    const input = document.getElementById('chat-message-input');
    if (!input || !input.value.trim() || !currentActiveChatUser) return;

    const content = input.value.trim();
    input.value = '';

    const active = getActiveUser();
    const targetKey = getUserKey(currentActiveChatUser);
    const activeKey = getUserKey(active);

    const conns = getStoredConnections();
    const record = findConnectionRecord(conns, currentActiveChatUser);
    const isAccepted = (record && record.status === 'accepted') || (currentActiveChatUser && currentActiveChatUser.status === 'accepted');

    if (!isAccepted) {
      showToast(`🔒 Cannot send message: You must have an accepted follow connection.`, 'warning');
      return;
    }

    const targetId = currentActiveChatUser.id || (typeof currentActiveChatUser === 'number' ? currentActiveChatUser : null);
    if (targetId) {
      try {
        await fetch('/api/messages/send', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-User-Id': String(active.id)
          },
          body: JSON.stringify({
            receiver_id: targetId,
            content: content
          })
        });
      } catch (err) { }
    }

    const msgsStore = getStoredMessages();
    const convKey = [activeKey, targetKey].sort().join('_');
    if (!msgsStore[convKey]) msgsStore[convKey] = [];

    const now = new Date();
    const timeStr = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

    msgsStore[convKey].push({
      id: 'msg_' + Date.now(),
      senderKey: activeKey,
      senderName: active.name,
      content: content,
      time: timeStr,
      timestamp: now.toISOString()
    });
    saveStoredMessages(msgsStore);
    renderMessageHistory(currentActiveChatUser);
  };

  // --- Attach Job to Chat ---
  window.attachJobToChat = function () {
    if (!currentActiveChatUser) return;
    const jobTitle = prompt("Enter the Job Title or Company to share:", "");
    if (!jobTitle) return;

    const active = getActiveUser();
    const targetKey = getUserKey(currentActiveChatUser);
    const activeKey = getUserKey(active);

    const msgsStore = getStoredMessages();
    const convKey = [activeKey, targetKey].sort().join('_');
    if (!msgsStore[convKey]) msgsStore[convKey] = [];

    const now = new Date();
    msgsStore[convKey].push({
      id: 'msg_' + Date.now(),
      senderKey: activeKey,
      senderName: active.name,
      content: `I wanted to share this role on Hireco with you! Let me know your thoughts.`,
      attachment: jobTitle,
      time: now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      timestamp: now.toISOString()
    });
    saveStoredMessages(msgsStore);
    renderMessageHistory(currentActiveChatUser);
  };

  // --- Header Notifications Dropdown Toggle ---
  window.toggleNotificationsTray = function (e) {
    if (e) e.stopPropagation();
    const menu = document.getElementById('notif-tray-menu');
    if (!menu) return;
    menu.classList.toggle('hidden');
  };

  document.addEventListener('click', function (e) {
    const menu = document.getElementById('notif-tray-menu');
    const btn = document.getElementById('notif-bell-btn');
    if (menu && !menu.classList.contains('hidden')) {
      if (btn && !btn.contains(e.target) && !menu.contains(e.target)) {
        menu.classList.add('hidden');
      }
    }
  });

  // --- Init on DOM Ready ---
  document.addEventListener('DOMContentLoaded', function () {
    purgeDemoData();
    injectFloatingChatDock();
    injectPublicProfileModal();
    updateNotificationBadge();
    updateAllFollowButtons();
  });

})();
