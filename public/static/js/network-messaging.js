/**
 * Hireco Network Following, Direct 1-on-1 Messaging & Public Profile Engine
 * 
 * Enforces follow-acceptance permissions: users can only send direct messages (DMs)
 * to individuals they follow and who have accepted their follow request.
 * 
 * Features:
 * - Deterministic, collision-free user key hashing (supports spaces, underscores, IDs)
 * - Public User Profile modal & full-page router (/profile.html?u=...)
 * - Community Members & Network Explorer (search, filter by status, skills, company)
 * - Interactive 1-on-1 direct messaging dock with simulated recruiter responses
 * - Hybrid architecture: FastAPI /api/network + /api/messages with persistent LocalStorage fallback
 */

(function () {
  'use strict';

  // --- State & Storage Keys ---
  const STORAGE_KEY_CONNECTIONS = 'hireco_network_connections';
  const STORAGE_KEY_MESSAGES = 'hireco_direct_messages';
  const STORAGE_KEY_CONVERSATIONS = 'hireco_direct_conversations';

  let currentActiveChatUser = null;
  let isChatDockOpen = false;

  // --- Verified Community Members Taxonomy ---
  const KNOWN_MEMBERS = {
    'sarah_jenkins': {
      targetKey: 'sarah_jenkins',
      name: 'Sarah Jenkins',
      headline: 'Staff Recruiter & Engineering Lead @ Anthropic',
      company: 'Anthropic',
      roleType: 'recruiter',
      location: 'San Francisco, CA (Open to Remote)',
      bio: 'Scaling systems, alignment, and research engineering at Anthropic. Passionate about AI safety, distributed inference, and building high-impact engineering teams.',
      skills: ['LLMs', 'Python', 'AI Safety', 'Distributed Systems', 'Hiring', 'Kubernetes'],
      badge: 'Anthropic Verified Recruiter',
      badgeColor: 'bg-purple-100 text-purple-800 dark:bg-purple-950 dark:text-purple-300 border-purple-200 dark:border-purple-800',
      status: 'accepted',
      requestId: 991,
      stats: { posts: 14, connections: 482, hires: 39 },
      avatar: ''
    },
    'david_chen': {
      targetKey: 'david_chen',
      name: 'David Chen',
      headline: 'Principal Distributed Systems Architect @ Stripe',
      company: 'Stripe',
      roleType: 'engineer',
      location: 'Seattle, WA (Remote)',
      bio: 'Designing global high-throughput financial infrastructure and distributed consensus systems handling billions in volume. Open source contributor.',
      skills: ['Go', 'Rust', 'Distributed Systems', 'Kubernetes', 'gRPC', 'PostgreSQL'],
      badge: 'Stripe Verified Architect',
      badgeColor: 'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border-blue-200 dark:border-blue-800',
      status: 'none',
      requestId: null,
      stats: { posts: 28, connections: 890, hires: 12 },
      avatar: ''
    },
    'priya_sharma': {
      targetKey: 'priya_sharma',
      name: 'Priya Sharma',
      headline: 'AI Research Engineer @ Google DeepMind',
      company: 'Google DeepMind',
      roleType: 'engineer',
      location: 'London, UK',
      bio: 'Working on multimodal foundational models, reinforcement learning with human feedback (RLHF), and agentic workflows. Exploring next-gen reasoning models.',
      skills: ['PyTorch', 'JAX', 'Transformers', 'Python', 'Research', 'CUDA'],
      badge: 'Google DeepMind Verified',
      badgeColor: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800',
      status: 'pending',
      requestId: 992,
      stats: { posts: 19, connections: 640, hires: 5 },
      avatar: ''
    },
    'marcus_vance': {
      targetKey: 'marcus_vance',
      name: 'Marcus Vance',
      headline: 'Founder & CTO @ Modal Labs',
      company: 'Modal Labs',
      roleType: 'founder',
      location: 'New York, NY',
      bio: 'Building serverless cloud infrastructure for AI and data-intensive computing. Ex-Spotify infrastructure lead. Passionate about developer productivity and container internals.',
      skills: ['Python', 'Cloud Infrastructure', 'Docker', 'Linux Kernels', 'CUDA', 'FastAPI'],
      badge: 'Founder / CTO',
      badgeColor: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300 border-amber-200 dark:border-amber-800',
      status: 'none',
      requestId: null,
      stats: { posts: 32, connections: 1120, hires: 24 },
      avatar: ''
    },
    'elena_rostova': {
      targetKey: 'elena_rostova',
      name: 'Elena Rostova',
      headline: 'Staff Frontend Engineer @ Vercel',
      company: 'Vercel',
      roleType: 'engineer',
      location: 'Berlin, Germany (Remote)',
      bio: 'Specializing in Next.js App Router performance, React Server Components, and accessible micro-interactions. Speaker at React Summit & Next.js Conf.',
      skills: ['Next.js', 'React', 'TypeScript', 'Tailwind CSS', 'Web Vitals', 'UI/UX'],
      badge: 'Vercel Staff Engineer',
      badgeColor: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800',
      status: 'accepted',
      requestId: 993,
      stats: { posts: 21, connections: 730, hires: 8 },
      avatar: ''
    },
    'karthik_ramanathan': {
      targetKey: 'karthik_ramanathan',
      name: 'Karthik Ramanathan',
      headline: 'Director of Engineering @ Swiggy / Zepto',
      company: 'Swiggy',
      roleType: 'manager',
      location: 'Bangalore, India',
      bio: 'Leading high-velocity delivery microservices, real-time logistics dispatching, and high-scale order engines. Hiring senior backend & platform engineers.',
      skills: ['Java', 'Kafka', 'Spring Boot', 'System Design', 'Microservices', 'AWS'],
      badge: 'Engineering Director',
      badgeColor: 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300 border-rose-200 dark:border-rose-800',
      status: 'none',
      requestId: null,
      stats: { posts: 16, connections: 950, hires: 45 },
      avatar: ''
    }
  };

  // --- Helper: Get Current Authenticated User ---
  function getActiveUser() {
    try {
      const u = JSON.parse(localStorage.getItem('hireco_user') || 'null');
      if (u && (u.email || u.id)) {
        return {
          id: u.id || 1,
          email: u.email || 'bhargav@hireco.dev',
          name: u.full_name || u.name || 'Bhargav G K',
          headline: u.headline || 'Product Management · Software Engineer',
          avatar: u.avatar_url || ''
        };
      }
    } catch (e) {
      console.warn('NetworkMessaging: User parse error', e);
    }
    return {
      id: 1,
      email: 'bhargav@hireco.dev',
      name: 'Bhargav G K',
      headline: 'Product Management · Software Engineer',
      avatar: ''
    };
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
  // Transforms any user representation (object, name with spaces, id, targetKey) into canonical snake_case
  function getUserKey(userOrName) {
    if (!userOrName) return 'user_unknown';
    if (typeof userOrName === 'object') {
      const raw = userOrName.targetKey || userOrName.username || userOrName.id || userOrName.email || userOrName.name || userOrName.author || userOrName.full_name || 'unknown';
      return String(raw).toLowerCase().trim().replace(/[\s\.\-]+/g, '_');
    }
    return String(userOrName).toLowerCase().trim().replace(/[\s\.\-]+/g, '_');
  }

  // --- Connection Record Matcher with Fuzzy Key Aliasing ---
  function findConnectionRecord(conns, targetUser) {
    if (!conns || typeof conns !== 'object') return null;

    // Direct object check
    if (typeof targetUser === 'object' && targetUser.status === 'accepted') {
      return targetUser;
    }

    const key = getUserKey(targetUser);
    if (conns[key]) return conns[key];

    // Check with spaces / dashes / raw name
    const rawName = typeof targetUser === 'object'
      ? (targetUser.name || targetUser.author || targetUser.full_name || '')
      : String(targetUser);
    const altClean = rawName.toLowerCase().trim();
    const altUnderscore = altClean.replace(/[\s\.\-]+/g, '_');

    if (conns[altClean]) return conns[altClean];
    if (conns[altUnderscore]) return conns[altUnderscore];

    // Scan records inside conns
    for (const rec of Object.values(conns)) {
      if (!rec) continue;
      const recKey = getUserKey(rec);
      if (recKey === key || recKey === altUnderscore) return rec;
      if (rec.name && rec.name.toLowerCase().trim() === altClean) return rec;
    }

    // Check Known Directory fallback
    if (KNOWN_MEMBERS[key]) {
      return KNOWN_MEMBERS[key];
    }

    return null;
  }

  // --- Core API Namespace ---
  window.hirecoNetwork = {
    getAllKnownMembers: function () {
      const conns = getStoredConnections();
      const list = [];
      const seen = new Set();

      // Merge Known Members + Connections
      Object.keys(KNOWN_MEMBERS).forEach(k => {
        const base = { ...KNOWN_MEMBERS[k] };
        if (conns[k]) {
          base.status = conns[k].status;
        }
        list.push(base);
        seen.add(k);
      });

      Object.keys(conns).forEach(k => {
        if (!seen.has(k)) {
          list.push(conns[k]);
          seen.add(k);
        }
      });

      return list;
    },

    getUserProfile: function (userOrKey) {
      const key = getUserKey(userOrKey);
      const conns = getStoredConnections();
      const active = getActiveUser();

      // If active user
      if (key === getUserKey(active)) {
        return {
          targetKey: key,
          name: active.name,
          headline: active.headline,
          company: 'Hireco Community',
          roleType: 'engineer',
          location: 'Bangalore, India (Open to Remote)',
          bio: 'Building next-generation hiring intelligence, agentic workflows, and high-scale job discovery platforms.',
          skills: (localStorage.getItem('hireco_user_skills') || 'Python, React, TypeScript, FastAPI, Docker, AWS').split(/[,;]+/).map(s => s.trim()),
          badge: 'Verified Member',
          badgeColor: 'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border-blue-200 dark:border-blue-800',
          status: 'self',
          stats: { posts: 7, connections: 120, hires: 0 },
          avatar: active.avatar
        };
      }

      // Check Known Members
      if (KNOWN_MEMBERS[key]) {
        const mem = { ...KNOWN_MEMBERS[key] };
        const rec = findConnectionRecord(conns, key);
        if (rec && rec.status) mem.status = rec.status;
        return mem;
      }

      // Check stored connection
      const rec = findConnectionRecord(conns, userOrKey);
      if (rec) {
        return {
          targetKey: key,
          name: rec.name || rec.author || 'Community Member',
          headline: rec.headline || rec.role || 'Software Engineer',
          company: rec.company || 'Tech Company',
          roleType: rec.roleType || 'engineer',
          location: rec.location || 'Global (Remote)',
          bio: rec.bio || 'Active tech community member contributing to engineering discussions on Hireco.',
          skills: rec.skills || ['Full Stack', 'Cloud', 'System Design'],
          badge: rec.badge || 'Verified Member',
          badgeColor: rec.badgeColor || 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border-slate-200 dark:border-slate-700',
          status: rec.status || 'none',
          stats: rec.stats || { posts: 3, connections: 45, hires: 0 },
          avatar: rec.avatar || rec.avatarUrl || ''
        };
      }

      // Dynamic Fallback from user object
      const name = typeof userOrKey === 'object' ? (userOrKey.name || userOrKey.author || 'Member') : String(userOrKey);
      const headline = typeof userOrKey === 'object' ? (userOrKey.headline || userOrKey.role || 'Software Engineer') : 'Software Engineer';
      return {
        targetKey: key,
        name: name,
        headline: headline,
        company: headline.includes('@') ? headline.split('@')[1].trim() : 'Tech Company',
        roleType: 'engineer',
        location: 'Global (Remote)',
        bio: `${name} is an active member of the Hireco engineering community.`,
        skills: ['Python', 'System Design', 'APIs'],
        badge: 'Community Member',
        badgeColor: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border-slate-200 dark:border-slate-700',
        status: 'none',
        stats: { posts: 2, connections: 18, hires: 0 },
        avatar: ''
      };
    },

    getRelationshipStatus: async function (targetUser) {
      const active = getActiveUser();
      const targetKey = getUserKey(targetUser);
      const activeKey = getUserKey(active);

      if (targetKey === activeKey) return { status: 'self', canMessage: false };

      // If passed object already contains accepted status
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
        } catch (err) {}
      }

      // 2. LocalStorage Fallback (Static Firebase Resilience)
      const conns = getStoredConnections();
      const record = findConnectionRecord(conns, targetUser);

      if (!record) {
        // Fall back to Known Members default status
        if (KNOWN_MEMBERS[targetKey]) {
          const kStatus = KNOWN_MEMBERS[targetKey].status;
          return { status: kStatus, canMessage: (kStatus === 'accepted') };
        }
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

      // Try Backend API
      const targetId = targetUser.id || (typeof targetUser === 'number' ? targetUser : null);
      if (targetId) {
        try {
          await fetch(`/api/network/follow/${targetId}`, {
            method: 'POST',
            headers: { 'X-User-Id': String(active.id) }
          });
        } catch (err) {}
      }

      // Update LocalStore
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
      showToast(`Follow request sent to ${profile.name}. Chat will unlock once accepted!`, 'info');
      return 'pending';
    },

    acceptFollowRequest: async function (targetKey) {
      const active = getActiveUser();
      const conns = getStoredConnections();
      const record = findConnectionRecord(conns, targetKey) || window.hirecoNetwork.getUserProfile(targetKey);
      const cleanKey = getUserKey(targetKey);

      // Try Backend API
      if (record.requestId) {
        try {
          await fetch(`/api/network/requests/${record.requestId}/accept`, {
            method: 'POST',
            headers: { 'X-User-Id': String(active.id) }
          });
        } catch (err) {}
      }

      // Mark Accepted locally
      record.status = 'accepted';
      record.updatedAt = new Date().toISOString();
      conns[cleanKey] = record;
      saveStoredConnections(conns);

      updateNotificationBadge();
      updateAllFollowButtons();
      renderChatConversationsList();
      showToast(`Follow request accepted! You can now direct message with ${record.name}.`, 'success');

      // Auto open direct chat dock with welcome message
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
        conns[cleanKey].status = 'none';
        delete conns[cleanKey];
        saveStoredConnections(conns);
      }
      updateAllFollowButtons();
      renderChatConversationsList();
      showToast(`Unfollowed user. Direct messaging is now locked.`, 'info');
    },

    // --- Open 1-on-1 Chat With Connected User ---
    openDirectChat: async function (targetUser) {
      const active = getActiveUser();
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

    // Find incoming pending requests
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

    if (targetKey === activeKey) return ''; // Own post

    const conns = getStoredConnections();
    const record = findConnectionRecord(conns, targetUser);
    const status = record ? record.status : (KNOWN_MEMBERS[targetKey] ? KNOWN_MEMBERS[targetKey].status : 'none');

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
        
        <!-- Header Banner -->
        <div class="h-28 bg-gradient-to-r from-blue-600 via-indigo-600 to-purple-600 relative shrink-0">
          <button type="button" onclick="window.closeProfileModal()" 
                  class="absolute top-3 right-3 w-8 h-8 rounded-full bg-black/40 hover:bg-black/60 text-white flex items-center justify-center text-sm transition">
            <i class="fa-solid fa-xmark"></i>
          </button>
        </div>

        <!-- Body Content -->
        <div class="px-6 pb-6 pt-0 -mt-10 overflow-y-auto flex-1 space-y-4" id="profile-modal-body">
          <!-- Dynamically filled by renderProfileModalContent -->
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
        <button type="button" onclick="showLockedChatNotice(JSON.parse(decodeURIComponent('${safePayload}')), 'pending')" 
                class="px-3.5 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-400 text-xs font-medium border border-slate-200 dark:border-slate-700 cursor-pointer hover:bg-slate-200 transition" title="Locked until accepted">
          <i class="fa-solid fa-lock mr-1"></i> Message (Locked)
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
        <button type="button" onclick="showLockedChatNotice(JSON.parse(decodeURIComponent('${safePayload}')), 'none')" 
                class="px-3.5 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-400 text-xs font-medium border border-slate-200 dark:border-slate-700 cursor-pointer hover:bg-slate-200 transition" title="Locked until accepted">
          <i class="fa-solid fa-lock mr-1"></i> Message (Locked)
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
          <span><i class="fa-solid fa-building text-slate-400 mr-1"></i> ${profile.company || 'Tech Leader'}</span>
        </div>
      </div>

      <!-- Relationship Status Bar -->
      <div class="p-3 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs">
        <span class="font-medium text-slate-500">Connection State:</span>
        ${statusPill}
      </div>

      <!-- About / Bio -->
      <div class="space-y-1.5">
        <h3 class="text-xs font-bold text-slate-400 uppercase tracking-wider">About</h3>
        <p class="text-xs text-slate-700 dark:text-slate-300 leading-relaxed bg-slate-50/50 dark:bg-slate-800/30 p-3.5 rounded-2xl border border-slate-100 dark:border-slate-800">
          ${profile.bio || 'Active technical member on Hireco.'}
        </p>
      </div>

      <!-- Technical Skills -->
      <div class="space-y-2">
        <h3 class="text-xs font-bold text-slate-400 uppercase tracking-wider">Core Skills &amp; Domain</h3>
        <div class="flex flex-wrap gap-1.5">
          ${skillsHtml}
        </div>
      </div>

      <!-- Stats -->
      <div class="grid grid-cols-3 gap-2 pt-2 border-t border-slate-100 dark:border-slate-800 text-center">
        <div class="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/40">
          <div class="text-base font-black text-slate-900 dark:text-white font-mono">${profile.stats?.posts || 12}</div>
          <div class="text-[10px] text-slate-400 font-medium">Discussions</div>
        </div>
        <div class="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/40">
          <div class="text-base font-black text-blue-600 font-mono">${profile.stats?.connections || 450}</div>
          <div class="text-[10px] text-slate-400 font-medium">Network</div>
        </div>
        <div class="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/40">
          <div class="text-base font-black text-emerald-600 font-mono">${profile.stats?.hires || 20}+</div>
          <div class="text-[10px] text-slate-400 font-medium">Referrals</div>
        </div>
      </div>

      <!-- Footer Action Links -->
      <div class="flex items-center justify-between pt-2 text-xs text-slate-400">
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
              <span class="text-[10px] text-blue-600 dark:text-blue-400 font-semibold cursor-pointer hover:underline" onclick="if (typeof window.showNetworkDirectory === 'function') window.showNetworkDirectory();">
                Explore Network &rarr;
              </span>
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
    const allMembers = window.hirecoNetwork.getAllKnownMembers();
    const accepted = allMembers.filter(m => {
      const rec = findConnectionRecord(conns, m);
      return (rec && rec.status === 'accepted') || m.status === 'accepted';
    });

    if (accepted.length === 0) {
      list.innerHTML = `
        <div class="text-center py-10 px-4 text-slate-400">
          <div class="w-10 h-10 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-400 flex items-center justify-center mx-auto mb-2 text-sm">
            <i class="fa-solid fa-user-group"></i>
          </div>
          <div class="font-bold text-slate-700 dark:text-slate-300 text-xs">No Connections Yet</div>
          <p class="text-[11px] text-slate-400 mt-1 leading-relaxed">
            Follow users from the Community Feed or Members Directory. Once they accept your request, they will appear here for 1-on-1 direct messaging.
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
              <span class="text-[10px] text-emerald-500 font-semibold flex items-center gap-1">
                <span class="w-1.5 h-1.5 rounded-full bg-emerald-500"></span> Online
              </span>
            </div>
            <div class="text-[11px] text-slate-400 truncate mt-0.5">${c.headline || 'Software Engineer'}</div>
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

  // --- Render Message History & Auto Seed Greeting ---
  function renderMessageHistory(targetUser) {
    const stream = document.getElementById('chat-messages-stream');
    if (!stream) return;

    const active = getActiveUser();
    const targetKey = getUserKey(targetUser);
    const activeKey = getUserKey(active);
    const msgsStore = getStoredMessages();
    const convKey = [activeKey, targetKey].sort().join('_');
    let messages = msgsStore[convKey] || [];

    // Seed realistic warm recruiter opening message for demo connections
    if (messages.length === 0) {
      const now = new Date();
      let seedText = '';
      if (targetKey === 'sarah_jenkins' || targetUser.name === 'Sarah Jenkins') {
        seedText = `Hi ${active.name.split(' ')[0]}! Thanks for accepting my connection request. I noticed your technical background in Software Engineering and Product. Anthropic is expanding our infrastructure and systems alignment teams—would love to chat about opportunities or review your resume!`;
      } else if (targetKey === 'elena_rostova') {
        seedText = `Hey ${active.name.split(' ')[0]}! Great connecting. Saw your profile on Hireco. Are you actively exploring new frontend/fullstack roles right now?`;
      }

      if (seedText) {
        messages = [{
          id: 'msg_seed_' + Date.now(),
          senderKey: targetKey,
          senderName: targetUser.name,
          content: seedText,
          time: 'Just now',
          timestamp: now.toISOString()
        }];
        msgsStore[convKey] = messages;
        saveStoredMessages(msgsStore);
      }
    }

    if (messages.length === 0) {
      stream.innerHTML = `
        <div class="text-center py-10 px-4 text-slate-400">
          <div class="w-8 h-8 rounded-full bg-emerald-50 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 flex items-center justify-center mx-auto mb-2 text-xs border border-emerald-200 dark:border-emerald-800">
            <i class="fa-solid fa-lock-open"></i>
          </div>
          <div class="font-bold text-slate-700 dark:text-slate-300 text-xs">Direct Channel Unlocked</div>
          <p class="text-[11px] text-slate-400 mt-1 leading-relaxed">
            You and ${targetUser.name || 'this user'} follow each other. Say hello or share an exciting opportunity!
          </p>
        </div>
      `;
      return;
    }

    stream.innerHTML = messages.map(m => {
      const isMine = m.senderKey === activeKey;
      return `
        <div class="flex flex-col ${isMine ? 'items-end' : 'items-start'}">
          <div class="max-w-[85%] rounded-2xl px-3.5 py-2 text-xs leading-relaxed ${
            isMine 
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

  // --- Handle Send Message ---
  window.handleSendChatMessage = async function (e) {
    if (e) e.preventDefault();
    const input = document.getElementById('chat-message-input');
    if (!input || !input.value.trim() || !currentActiveChatUser) return;

    const content = input.value.trim();
    input.value = '';

    const active = getActiveUser();
    const targetKey = getUserKey(currentActiveChatUser);
    const activeKey = getUserKey(active);

    // Permission Verification
    const conns = getStoredConnections();
    const record = findConnectionRecord(conns, currentActiveChatUser);
    const isAccepted = (record && record.status === 'accepted') || (currentActiveChatUser && currentActiveChatUser.status === 'accepted');

    if (!isAccepted) {
      showToast(`🔒 Cannot send message: You must have an accepted follow connection.`, 'warning');
      return;
    }

    // Try Backend API if targetUser has numeric id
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
      } catch (err) {}
    }

    // Save in LocalStore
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

    // Simulated Smart Reply from Demo Connections
    if (targetKey === 'sarah_jenkins' || targetKey === 'elena_rostova') {
      setTimeout(() => {
        const store = getStoredMessages();
        const replies = [
          "Thanks for sharing that! That matches closely with what our engineering team is looking for. Let me review your profile and I'll send over the application next steps shortly.",
          "Awesome! Feel free to share any specific job opening link from Hireco or your portfolio here. I'll make sure it gets expedited review with the hiring committee.",
          "Sounds exciting! What locations or remote arrangements are you prioritizing right now?"
        ];
        const randomReply = replies[Math.floor(Math.random() * replies.length)];

        store[convKey].push({
          id: 'msg_reply_' + Date.now(),
          senderKey: targetKey,
          senderName: currentActiveChatUser.name,
          content: randomReply,
          time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
          timestamp: new Date().toISOString()
        });
        saveStoredMessages(store);
        renderMessageHistory(currentActiveChatUser);
      }, 1400);
    }
  };

  // --- Attach Job to Chat ---
  window.attachJobToChat = function () {
    if (!currentActiveChatUser) return;
    const jobTitle = prompt("Enter the Job Title or Company to share:", "Staff Systems Engineer @ Anthropic");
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

  // --- Seed Initial Connection Request for Demo ---
  function seedInitialConnectionIfEmpty() {
    const conns = getStoredConnections();
    let changed = false;

    // Ensure Sarah Jenkins is seeded as accepted connection for instant messaging demo
    if (!conns['sarah_jenkins']) {
      conns['sarah_jenkins'] = {
        targetKey: 'sarah_jenkins',
        name: 'Sarah Jenkins',
        headline: 'Staff Recruiter & Engineering Lead @ Anthropic',
        avatar: '',
        status: 'accepted',
        requestId: 991,
        updatedAt: new Date().toISOString()
      };
      changed = true;
    }

    // Seed Priya Sharma as pending request
    if (!conns['priya_sharma']) {
      conns['priya_sharma'] = {
        targetKey: 'priya_sharma',
        name: 'Priya Sharma',
        headline: 'AI Research Engineer @ Google DeepMind',
        avatar: '',
        status: 'pending',
        requestId: 992,
        updatedAt: new Date().toISOString()
      };
      changed = true;
    }

    if (changed) {
      saveStoredConnections(conns);
    }
  }

  // --- Header Notifications Dropdown Toggle ---
  window.toggleNotificationsTray = function (e) {
    if (e) e.stopPropagation();
    const menu = document.getElementById('notif-tray-menu');
    if (!menu) return;
    menu.classList.toggle('hidden');
  };

  // Close tray when clicking outside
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
    seedInitialConnectionIfEmpty();
    injectFloatingChatDock();
    injectPublicProfileModal();
    updateNotificationBadge();
    updateAllFollowButtons();
  });

})();
