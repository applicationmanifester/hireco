/**
 * Hireco Network Following, Direct 1-on-1 Messaging & Member Directory Engine v2
 *
 * Clean, production-ready implementation:
 * - NO fake bots, NO canned auto-replies, NO seeded mock data.
 * - Enforces follow-acceptance permissions: users can only send direct messages (DMs)
 *   to real individuals they follow and who have accepted their follow request.
 * - Server-first sync: conversations, chat history, pending requests and the member
 *   directory are pulled from the FastAPI backend, with localStorage as offline cache.
 * - Live updates: open chats poll for new messages every few seconds.
 * - All user-generated content is HTML-escaped before rendering (XSS-safe).
 */

(function () {
  'use strict';

  // --- State & Storage Keys ---
  const STORAGE_KEY_CONNECTIONS = 'hireco_network_connections';
  const STORAGE_KEY_MESSAGES = 'hireco_direct_messages';
  const STORAGE_KEY_CONVERSATIONS = 'hireco_direct_conversations';
  const STORAGE_KEY_SERVER_MEMBERS = 'hireco_server_members';
  const STORAGE_KEY_SERVER_CONVOS = 'hireco_server_conversations';

  const CHAT_POLL_INTERVAL_MS = 5000;

  let currentActiveChatUser = null;
  let isChatDockOpen = false;
  let pendingAttachment = null; // { title, jobId }
  let pollTimer = null;
  let isSyncing = false;
  let lastSyncAt = 0;

  // Server-derived state (refreshed by syncFromServer)
  let serverPendingRequests = [];
  let serverMembersCache = loadCache(STORAGE_KEY_SERVER_MEMBERS, []);
  let serverConversationsCache = loadCache(STORAGE_KEY_SERVER_CONVOS, []);
  let serverUnread = { total: 0, by_user: {} };

  function loadCache(key, fallback) {
    try {
      const parsed = JSON.parse(localStorage.getItem(key) || 'null');
      return parsed === null ? fallback : parsed;
    } catch (e) {
      return fallback;
    }
  }

  /** Extracts a numeric backend user id from a number, object, or targetKey like "uid_12". */
  function idFromKey(keyOrUser) {
    if (typeof keyOrUser === 'number') return keyOrUser > 1 ? keyOrUser : null;
    if (typeof keyOrUser === 'object' && keyOrUser) {
      if (keyOrUser.id && Number(keyOrUser.id) > 1) return Number(keyOrUser.id);
      keyOrUser = keyOrUser.targetKey || '';
    }
    const s = String(keyOrUser || '');
    if (s.startsWith('uid_')) {
      const n = Number(s.slice(4));
      return n > 0 ? n : null;
    }
    return null;
  }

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

  // --- XSS-safe HTML escaping ---
  function esc(value) {
    if (value === null || value === undefined) return '';
    return String(value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  /** Encodes an object for safe embedding inside a single-quoted onclick JS string. */
  function safePayload(obj) {
    return encodeURIComponent(JSON.stringify(obj)).replace(/'/g, '%27');
  }

  // --- API base override (set localStorage 'hireco_api_base' or window.HIRECO_API_BASE
  //     when the static site is hosted separately from the FastAPI backend) ---
  const API_BASE = (function () {
    try {
      return localStorage.getItem('hireco_api_base') || window.HIRECO_API_BASE || '';
    } catch (_) {
      return window.HIRECO_API_BASE || '';
    }
  })();

  // --- API layer (timeout + JSON guard; returns null when backend unreachable) ---
  async function apiFetch(path, options = {}, timeoutMs = 6000) {
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), timeoutMs);
      const res = await fetch(API_BASE + path, Object.assign({}, options, { signal: controller.signal }));
      clearTimeout(timer);
      if (!res.ok) return null;
      const ct = res.headers.get('content-type') || '';
      if (!ct.includes('application/json')) return null; // static-host rewrite fallback returns HTML
      return await res.json();
    } catch (e) {
      return null;
    }
  }

  function authHeaders(extra) {
    const active = getActiveUser();
    return Object.assign({ 'X-User-Id': String(active.id || 1) }, extra || {});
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
      if (userOrName.targetKey) return String(userOrName.targetKey);
      if (userOrName.id && Number(userOrName.id) > 1) return 'uid_' + userOrName.id;
      const raw = userOrName.username || userOrName.email || userOrName.id || userOrName.name || userOrName.author || userOrName.full_name || 'unknown';
      return String(raw).toLowerCase().trim().replace(/[\s\.\-]+/g, '_');
    }
    return String(userOrName).toLowerCase().trim().replace(/[\s\.\-]+/g, '_');
  }

  // --- Strict Self Identification Checker (guarantees user never recommends/follows themselves) ---
  function isSelfCandidate(userOrKey) {
    if (!userOrKey) return false;
    if (userOrKey === 'self') return true;
    const active = getActiveUser();
    if (userOrKey === active) return true;

    const selfTokens = [
      'bhargav',
      'bhargavgk',
      'bhargavgk00',
      'bhargavgk00@gmail.com',
      'bhargavgk00@gmail_com'
    ];

    if (active.email) {
      const em = String(active.email).toLowerCase().trim();
      selfTokens.push(em);
      selfTokens.push(em.replace(/[\s\.\-]+/g, '_'));
      const prefix = em.split('@')[0];
      selfTokens.push(prefix);
      selfTokens.push(prefix.replace(/[^a-z0-9]/g, ''));
    }

    if (active.name) {
      const nm = String(active.name).toLowerCase().trim();
      selfTokens.push(nm);
      selfTokens.push(nm.replace(/[^a-z0-9]/g, ''));
    }

    if (active.id && Number(active.id) > 0) {
      selfTokens.push('uid_' + active.id);
      selfTokens.push(String(active.id));
    }

    const candidateParts = [];
    if (typeof userOrKey === 'object') {
      if (userOrKey.id) candidateParts.push(String(userOrKey.id), 'uid_' + userOrKey.id);
      if (userOrKey.targetKey) candidateParts.push(String(userOrKey.targetKey));
      if (userOrKey.email) candidateParts.push(String(userOrKey.email));
      if (userOrKey.name) candidateParts.push(String(userOrKey.name));
      if (userOrKey.full_name) candidateParts.push(String(userOrKey.full_name));
      if (userOrKey.author) candidateParts.push(String(userOrKey.author));
      if (userOrKey.authorEmail) candidateParts.push(String(userOrKey.authorEmail));
      if (userOrKey.username) candidateParts.push(String(userOrKey.username));
      if (userOrKey.handle) candidateParts.push(String(userOrKey.handle));
      candidateParts.push(JSON.stringify(userOrKey));
    } else {
      candidateParts.push(String(userOrKey));
    }

    const candidateString = candidateParts.join(' ').toLowerCase();
    const candidateAlphanum = candidateString.replace(/[^a-z0-9]/g, '');

    for (const tok of selfTokens) {
      if (!tok || tok.length < 3) continue;
      const tokLower = tok.toLowerCase();
      const tokAlphanum = tokLower.replace(/[^a-z0-9]/g, '');

      if (candidateString.includes(tokLower)) return true;
      if (tokAlphanum.length >= 4 && candidateAlphanum.includes(tokAlphanum)) return true;
    }

    const h = normalizeUserHandle(userOrKey);
    const actH = normalizeUserHandle(active);
    if (h && actH && h === actH) return true;

    return false;
  }
  window.isSelfCandidate = isSelfCandidate;

  // --- Strict Identity Equivalence Matcher ---
  function isSameUser(u1, u2) {
    if (!u1 || !u2) return false;

    // Numeric identity is authoritative when both sides have real ids
    const idOf = (u) => {
      if (typeof u === 'object') return u.id && Number(u.id) > 1 ? Number(u.id) : null;
      return null;
    };
    const id1 = idOf(u1);
    const id2 = idOf(u2);
    if (id1 && id2) return id1 === id2;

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
    if (id1 && id2 && id1 === id2) return true;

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
        'karthik ramanathan', 'stackwave', 'cloudscale', 'seed round', 'cncf ambassador', 'ex-razorpay',
        'aarav', 'sen', 'arjun', 'mehta', 'rohan verma', 'sneha patel', 'vikram joshi',
        'usr_101', 'usr_102', 'usr_103', 'usr_104', 'usr_105', 'demo_user'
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

        const isDemo = demoKeywords.some(kw => lowerK.includes(kw) || lowerName.includes(kw));
        const isSelf = isSelfCandidate(k) || isSelfCandidate(rec) || isSameUser(rec || k, active);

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

  // ===========================================================================
  // SERVER SYNC: conversations, pending requests, unread counts, member directory
  // ===========================================================================

  async function syncFromServer(force) {
    if (isSyncing) return;
    if (!force && Date.now() - lastSyncAt < 1500) return;
    isSyncing = true;
    try {
      const [convos, pend, unread, members] = await Promise.all([
        apiFetch('/api/messages/conversations', { headers: authHeaders() }),
        apiFetch('/api/network/requests/pending', { headers: authHeaders() }),
        apiFetch('/api/messages/unread/count', { headers: authHeaders() }),
        apiFetch('/api/network/members?limit=100', { headers: authHeaders() }, 8000)
      ]);

      let changed = false;

      if (Array.isArray(convos)) {
        serverConversationsCache = convos;
        localStorage.setItem(STORAGE_KEY_SERVER_CONVOS, JSON.stringify(convos));
        changed = true;
      }
      if (Array.isArray(pend)) {
        serverPendingRequests = pend;
        changed = true;
      }
      if (unread && typeof unread.total !== 'undefined') {
        serverUnread = unread;
        changed = true;
      }
      if (Array.isArray(members)) {
        serverMembersCache = members;
        localStorage.setItem(STORAGE_KEY_SERVER_MEMBERS, JSON.stringify(members));
        changed = true;
      }

      if (changed) {
        lastSyncAt = Date.now();
        updateNotificationBadge();
        updateDockUnreadBadge();
        if (isChatDockOpen) renderChatConversationsList();
        if (currentActiveChatUser) await refreshActiveChatFromServer();
        updateAllFollowButtons();
      }
    } finally {
      isSyncing = false;
    }
  }

  /** Pulls fresh chat history for the open conversation and merges it locally. */
  async function refreshActiveChatFromServer() {
    const target = currentActiveChatUser;
    if (!target || !target.id || Number(target.id) <= 1) return;

    const data = await apiFetch(`/api/messages/${Number(target.id)}`, { headers: authHeaders() });
    if (!data || !Array.isArray(data.messages)) return;
    if (currentActiveChatUser !== target) return; // user switched chats mid-flight

    const active = getActiveUser();
    const activeKey = getUserKey(active);
    const targetKey = getUserKey(target);
    const convKey = [activeKey, targetKey].sort().join('_');

    const serverMsgs = data.messages.map(m => ({
      id: 'srv_' + m.id,
      serverId: m.id,
      senderKey: Number(m.sender_id) === Number(active.id) ? activeKey : targetKey,
      senderName: Number(m.sender_id) === Number(active.id) ? active.name : (target.name || 'Member'),
      content: m.content || '',
      attachment: m.job_id_attachment || '',
      time: formatMsgTime(m.created_at),
      timestamp: m.created_at,
      status: 'sent',
      read: Boolean(m.is_read)
    }));

    const store = getStoredMessages();
    const localMsgs = store[convKey] || [];
    const now = Date.now();
    let localChanged = false;

    // Drop local copies that were already acknowledged by the server;
    // promote stale 'pending' messages to retryable 'failed'
    const merged = serverMsgs.slice();
    localMsgs.forEach(lm => {
      const matched = serverMsgs.some(sm =>
        sm.senderKey === lm.senderKey &&
        sm.content === lm.content &&
        Math.abs(new Date(sm.timestamp).getTime() - new Date(lm.timestamp).getTime()) < 15000
      );
      if (!matched) {
        if (lm.status === 'pending' && now - new Date(lm.timestamp).getTime() > 30000) {
          lm.status = 'failed';
          localChanged = true;
        }
        merged.push(lm);
      } else {
        localChanged = true; // matched copy will be dropped from the local store
      }
    });
    merged.sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));

    if (localChanged) {
      store[convKey] = merged;
      saveStoredMessages(store);
    }

    store[convKey] = merged;
    saveStoredMessages(store);
    renderMessageHistory(target);
  }

  function startPolling() {
    if (pollTimer) return;
    pollTimer = setInterval(() => {
      if (document.visibilityState === 'visible') {
        syncFromServer();
      }
    }, CHAT_POLL_INTERVAL_MS);
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') syncFromServer();
    });
  }

  // --- Time formatting helpers ---
  function formatMsgTime(iso) {
    try {
      const d = new Date(iso);
      if (isNaN(d.getTime())) return '';
      return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch (e) {
      return '';
    }
  }

  function timeAgo(iso) {
    try {
      const then = new Date(iso).getTime();
      if (isNaN(then)) return '';
      const secs = Math.floor((Date.now() - then) / 1000);
      if (secs < 60) return 'now';
      if (secs < 3600) return Math.floor(secs / 60) + 'm';
      if (secs < 86400) return Math.floor(secs / 3600) + 'h';
      if (secs < 604800) return Math.floor(secs / 86400) + 'd';
      return new Date(iso).toLocaleDateString([], { month: 'short', day: 'numeric' });
    } catch (e) {
      return '';
    }
  }

  // --- Core API Namespace ---
  window.hirecoNetwork = {
    // Returns only real community members: registered users (server), stored
    // connections, and genuine feed post authors. Never includes demo bots.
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
      }
      if (active.name) seen.add(getUserKey(active.name));
      if (activeHandle) seen.add(activeHandle);
      seen.add('bhargavgk00');
      seen.add('bhargavgk00@gmail_com');
      seen.add('bhargavgk00@gmail.com');

      // 1. Registered members from the backend directory (highest fidelity)
      (Array.isArray(serverMembersCache) ? serverMembersCache : []).forEach(m => {
        if (!m || !m.id || isSelfCandidate(m)) return;
        const key = 'uid_' + m.id;
        if (seen.has(key)) return;
        const rec = {
          targetKey: key,
          id: m.id,
          name: m.full_name || 'Member',
          headline: m.headline || 'Community Member',
          company: '',
          roleType: 'engineer',
          location: m.location || 'Global',
          bio: m.bio || '',
          skills: Array.isArray(m.skills) ? m.skills : [],
          badge: 'Hireco Member',
          badgeColor: 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800',
          status: m.status || 'none',
          stats: { posts: 0, connections: m.connections || 0, hires: 0 },
          avatar: m.avatar_url || '',
          server: true
        };
        list.push(rec);
        seen.add(key);
        if (m.full_name) seen.add(getUserKey(m.full_name));
      });

      // 2. From real stored connections to OTHER genuine individuals
      Object.keys(conns).forEach(k => {
        const rec = conns[k];
        if (!rec || isSelfCandidate(k) || isSelfCandidate(rec)) return;
        if (isSameUser(rec, active) || isSameUser(k, active)) return;
        const kHandle = normalizeUserHandle(rec);
        if (activeHandle && kHandle === activeHandle) return;

        const recKey = getUserKey(rec);
        if (!seen.has(recKey) && !seen.has(k)) {
          list.push(rec);
          seen.add(recKey);
          seen.add(k);
        }
      });

      // 3. From real community feed post authors (EXCLUDING active user)
      try {
        const posts = JSON.parse(localStorage.getItem('hireco_community_posts') || '[]');
        if (Array.isArray(posts)) {
          posts.forEach(p => {
            if (!p || !p.author || isSelfCandidate(p.author) || isSelfCandidate(p.authorEmail) || isSelfCandidate(p)) return;
            if (isSameUser(p.author, active)) return;
            const pHandle = normalizeUserHandle(p.author);
            if (activeHandle && pHandle === activeHandle) return;

            const pKey = getUserKey(p.author);
            if (!seen.has(pKey)) {
              const rec = findConnectionRecord(conns, pKey);
              list.push({
                targetKey: pKey,
                name: p.author,
                headline: p.headline || p.role || 'Community Member',
                company: p.company || (p.headline && p.headline.includes('@') ? p.headline.split('@')[1].trim() : 'Tech Company'),
                location: p.location || 'Global',
                bio: esc(`${p.author} is an active contributor on Hireco.`),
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

      return list.filter(m => !isSelfCandidate(m));
    },

    getUserProfile: function (userOrKey) {
      const key = getUserKey(userOrKey);
      const conns = getStoredConnections();
      const active = getActiveUser();
      const activeHandle = normalizeUserHandle(active);
      const targetHandle = normalizeUserHandle(userOrKey);

      // If active user
      if (isSelfCandidate(userOrKey) || isSameUser(userOrKey, active) || (activeHandle && targetHandle && activeHandle === targetHandle)) {
        return {
          targetKey: getUserKey(active),
          name: active.name || 'Bhargav G K',
          headline: active.headline || 'Product Management · Software Engineer',
          company: 'Hireco Community',
          roleType: 'engineer',
          location: active.location || 'Bangalore, India (Open to Remote)',
          bio: (typeof userOrKey === 'object' && userOrKey.bio) || 'Building next-generation hiring intelligence, agentic workflows, and high-scale job discovery platforms.',
          skills: (localStorage.getItem('hireco_user_skills') || 'Python, React, TypeScript, FastAPI, Docker, AWS').split(/[,;]+/).map(s => s.trim()).filter(Boolean),
          badge: 'Verified Member',
          badgeColor: 'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border-blue-200 dark:border-blue-800',
          status: 'self',
          stats: { posts: 0, connections: 0, hires: 0 },
          avatar: active.avatar
        };
      }

      // Registered member from the backend directory (by numeric id or name)
      const numericId = typeof userOrKey === 'object' && userOrKey && userOrKey.id ? Number(userOrKey.id) : (String(userOrKey).startsWith('uid_') ? Number(String(userOrKey).slice(4)) : NaN);
      const member = (Array.isArray(serverMembersCache) ? serverMembersCache : []).find(m => {
        if (!m) return false;
        if (!isNaN(numericId)) return Number(m.id) === numericId;
        if (normalizeUserHandle(m.full_name) && normalizeUserHandle(m.full_name) === targetHandle) return true;
        return false;
      });
      if (member) {
        return {
          targetKey: 'uid_' + member.id,
          id: member.id,
          name: member.full_name || 'Member',
          headline: member.headline || 'Community Member',
          company: '',
          roleType: 'engineer',
          location: member.location || 'Global',
          bio: member.bio || `${member.full_name || 'This member'} is part of the Hireco network.`,
          skills: Array.isArray(member.skills) ? member.skills : [],
          badge: 'Hireco Member',
          badgeColor: 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800',
          status: member.status || 'none',
          stats: { posts: 0, connections: member.connections || 0, hires: 0 },
          avatar: member.avatar_url || '',
          server: true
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
      const targetId = idFromKey(targetUser);
      if (targetId) {
        const data = await apiFetch(`/api/network/status/${Number(targetId)}`, { headers: authHeaders() });
        if (data && typeof data.status !== 'undefined') {
          return {
            status: data.status,
            canMessage: Boolean(data.can_message)
          };
        }

        // Fall back to cached member status
        const cached = (Array.isArray(serverMembersCache) ? serverMembersCache : []).find(m => Number(m.id) === Number(targetId));
        if (cached && cached.status) {
          return { status: cached.status, canMessage: cached.status === 'accepted' };
        }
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

      const targetId = idFromKey(targetUser);
      let serverStatus = null;
      if (targetId) {
        const data = await apiFetch(`/api/network/follow/${Number(targetId)}`, { method: 'POST', headers: authHeaders() });
        if (data && data.status) serverStatus = data.status;
      }

      const conns = getStoredConnections();
      conns[targetKey] = {
        ...profile,
        status: serverStatus || 'pending',
        direction: 'outgoing',
        updatedAt: new Date().toISOString()
      };
      saveStoredConnections(conns);

      updateAllFollowButtons();
      updateNotificationBadge();
      syncFromServer(true);
      notifyNetworkChanged();

      if ((serverStatus || 'pending') === 'accepted') {
        showToast(`You and ${esc(profile.name)} are now connected — direct messaging is unlocked!`, 'success');
        return 'accepted';
      }
      showToast(`Follow request sent to ${esc(profile.name)}. Messaging unlocks once they accept!`, 'info');
      return 'pending';
    },

    acceptFollowRequest: async function (targetKey) {
      const active = getActiveUser();
      const conns = getStoredConnections();
      const record = findConnectionRecord(conns, targetKey) || window.hirecoNetwork.getUserProfile(targetKey);
      const cleanKey = getUserKey(targetKey);

      if (record.requestId) {
        await apiFetch(`/api/network/requests/${Number(record.requestId)}/accept`, { method: 'POST', headers: authHeaders() });
      }
      // Also accept by member id when the request came from the server cache
      const memberId = idFromKey(record.id || cleanKey);
      if (!record.requestId && memberId) {
        const serverReq = (serverPendingRequests || []).find(r => Number(r.user_id) === memberId);
        if (serverReq) {
          await apiFetch(`/api/network/requests/${Number(serverReq.request_id)}/accept`, { method: 'POST', headers: authHeaders() });
        }
      }

      record.status = 'accepted';
      record.updatedAt = new Date().toISOString();
      conns[cleanKey] = record;
      saveStoredConnections(conns);

      updateNotificationBadge();
      updateAllFollowButtons();
      renderChatConversationsList();
      showToast(`Follow request accepted! You can now direct message with ${esc(record.name || 'this member')}.`, 'success');

      syncFromServer(true);
      notifyNetworkChanged();
      window.hirecoNetwork.openDirectChat(record);
    },

    declineFollowRequest: async function (targetKey) {
      const conns = getStoredConnections();
      const cleanKey = getUserKey(targetKey);
      const record = findConnectionRecord(conns, targetKey);

      if (record && record.requestId) {
        await apiFetch(`/api/network/requests/${Number(record.requestId)}/decline`, { method: 'POST', headers: authHeaders() });
      } else {
        const memberId = idFromKey((record && record.id) || targetKey);
        if (memberId) {
          const serverReq = (serverPendingRequests || []).find(r => Number(r.user_id) === memberId);
          if (serverReq) {
            await apiFetch(`/api/network/requests/${Number(serverReq.request_id)}/decline`, { method: 'POST', headers: authHeaders() });
          }
        }
      }

      if (conns[cleanKey]) {
        delete conns[cleanKey];
        saveStoredConnections(conns);
      }
      updateNotificationBadge();
      updateAllFollowButtons();
      showToast(`Follow request declined.`, 'info');
      syncFromServer(true);
      notifyNetworkChanged();
    },

    unfollowUser: async function (targetUser) {
      const active = getActiveUser();
      const conns = getStoredConnections();
      const cleanKey = getUserKey(targetUser);
      const rec = conns[cleanKey];

      const targetId = idFromKey(targetUser) || (rec && rec.id ? Number(rec.id) : null);
      if (targetId && Number(targetId) > 1) {
        await apiFetch(`/api/network/unfollow/${Number(targetId)}`, { method: 'DELETE', headers: authHeaders() });
      }

      if (conns[cleanKey]) {
        delete conns[cleanKey];
        saveStoredConnections(conns);
      }
      updateAllFollowButtons();
      renderChatConversationsList();
      showToast(`Unfollowed. Direct messaging with this member is now locked.`, 'info');
      syncFromServer(true);
      notifyNetworkChanged();
      void active;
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
      if (targetUser && targetUser.id && !profile.id) profile.id = targetUser.id;
      currentActiveChatUser = profile;
      openChatDock();
      renderActiveChatPane(profile);
      syncFromServer(true);
    },

    // --- Public Profile Modal Viewer ---
    viewUserProfile: function (userOrKey) {
      const profile = window.hirecoNetwork.getUserProfile(userOrKey);
      injectPublicProfileModal();
      renderProfileModalContent(profile);
    },

    // Manual refresh hook for pages
    refresh: function () {
      syncFromServer(true);
    }
  };

  // --- Notification Badge & Tray Updater ---
  function getPendingIncomingRequests() {
    // Server pending requests (authoritative) merged with local records
    const byKey = new Map();

    (serverPendingRequests || []).forEach(r => {
      if (!r || !r.user_id) return;
      byKey.set('uid_' + r.user_id, {
        targetKey: 'uid_' + r.user_id,
        id: r.user_id,
        name: r.full_name || 'Member',
        headline: r.headline || 'Member',
        avatarUrl: r.avatar_url || '',
        requestId: r.request_id,
        createdAt: r.created_at,
        status: 'incoming_pending',
        server: true
      });
    });

    const conns = getStoredConnections();
    Object.values(conns).forEach(c => {
      if (!c || c.status !== 'incoming_pending') return;
      const k = getUserKey(c);
      if (!byKey.has(k)) byKey.set(k, c);
    });

    return [...byKey.values()];
  }

  function updateNotificationBadge() {
    const badge = document.getElementById('notif-badge');
    const trayList = document.getElementById('notif-tray-list');

    const pendingIncoming = getPendingIncomingRequests();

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
              <div class="w-8 h-8 rounded-full bg-blue-600 text-white font-bold flex items-center justify-center text-xs shrink-0 cursor-pointer overflow-hidden"
                   onclick="window.hirecoNetwork.viewUserProfile('${esc(req.targetKey)}')">
                ${req.avatarUrl ? `<img src="${esc(req.avatarUrl)}" alt="" class="w-full h-full object-cover" referrerpolicy="no-referrer">` : esc((req.name || 'U')[0].toUpperCase())}
              </div>
              <div class="min-w-0 flex-1 cursor-pointer" onclick="window.hirecoNetwork.viewUserProfile('${esc(req.targetKey)}')">
                <div class="font-bold text-slate-900 dark:text-white text-xs truncate hover:text-blue-600">${esc(req.name)}</div>
                <div class="text-[10px] text-slate-400 truncate">${esc(req.headline || 'Engineer')}</div>
              </div>
            </div>
            <div class="flex items-center gap-2 pt-1 border-t border-slate-200/60 dark:border-slate-700">
              <button onclick="window.hirecoNetwork.acceptFollowRequest('${esc(req.targetKey)}')" class="flex-1 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-[11px] font-bold shadow-xs transition">
                <i class="fa-solid fa-check mr-1"></i> Accept &amp; Chat
              </button>
              <button onclick="window.hirecoNetwork.declineFollowRequest('${esc(req.targetKey)}')" class="px-2.5 py-1.5 rounded-lg bg-slate-200 dark:bg-slate-700 hover:bg-slate-300 text-slate-700 dark:text-slate-300 text-[11px] font-semibold transition">
                Decline
              </button>
            </div>
          </div>
        `).join('');
      }
    }
  }

  function updateDockUnreadBadge() {
    const dockBadge = document.getElementById('chat-dock-unread');
    if (!dockBadge) return;
    const total = Number(serverUnread && serverUnread.total) || 0;
    if (total > 0) {
      dockBadge.textContent = total > 9 ? '9+' : String(total);
      dockBadge.classList.remove('hidden');
    } else {
      dockBadge.classList.add('hidden');
    }
  }

  // --- Dynamic Action Buttons for Post Cards & Profiles ---
  window.renderFollowAndChatButtons = function (targetUser) {
    const active = getActiveUser();
    const targetKey = getUserKey(targetUser);
    const activeKey = getUserKey(active);

    if (isSelfCandidate(targetUser) || targetKey === activeKey || isSameUser(targetUser, active)) return '';

    const conns = getStoredConnections();
    let record = findConnectionRecord(conns, targetUser);
    // Fall back to cached server relationship
    if (!record && targetUser && targetUser.id) {
      const cached = (Array.isArray(serverMembersCache) ? serverMembersCache : []).find(m => Number(m.id) === Number(targetUser.id));
      if (cached && cached.status && cached.status !== 'none') {
        record = { status: cached.status };
      }
    }
    const status = record ? record.status : (targetUser.status || 'none');

    const safePayloadStr = safePayload({
      targetKey: targetKey,
      id: targetUser.id || null,
      name: targetUser.author || targetUser.name || 'User',
      headline: targetUser.headline || targetUser.role || 'Member',
      avatarUrl: targetUser.avatarUrl || targetUser.avatar || ''
    });

    if (status === 'accepted') {
      return `
        <div class="flex items-center gap-1.5">
          <button type="button" onclick="window.hirecoNetwork.unfollowUser(JSON.parse(decodeURIComponent('${safePayloadStr}')))" 
                  class="px-2.5 py-1 rounded-xl bg-emerald-50 dark:bg-emerald-950/80 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 text-xs font-bold flex items-center gap-1 hover:bg-rose-50 hover:text-rose-600 hover:border-rose-200 transition group" title="Click to Unfollow">
            <i class="fa-solid fa-check group-hover:hidden"></i>
            <i class="fa-solid fa-user-minus hidden group-hover:inline"></i>
            <span class="group-hover:hidden">Following</span>
            <span class="hidden group-hover:inline">Unfollow</span>
          </button>
          <button type="button" onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${safePayloadStr}')))" 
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
          <button type="button" onclick="window.hirecoNetwork.acceptFollowRequest('${esc(targetKey)}')" 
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
          <button type="button" onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${safePayloadStr}')))" 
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
        <button type="button" onclick="window.hirecoNetwork.sendFollowRequest(JSON.parse(decodeURIComponent('${safePayloadStr}')))" 
                class="px-2.5 py-1 rounded-xl bg-blue-50 dark:bg-blue-950/70 hover:bg-blue-600 hover:text-white text-blue-600 dark:text-blue-300 border border-blue-200 dark:border-blue-800 text-xs font-bold flex items-center gap-1 transition">
          <i class="fa-solid fa-user-plus text-[10px]"></i>
          <span>Follow</span>
        </button>
        <button type="button" onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${safePayloadStr}')))" 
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
      showToast(`⏳ Messaging Locked: Your follow request to ${esc(name)} is pending. Direct messaging will unlock once they accept.`, 'warning');
    } else if (status === 'incoming_pending') {
      showToast(`📥 ${esc(name)} sent you a connection request. Click "Accept & Chat" in notifications to unlock direct messaging!`, 'info');
    } else {
      showToast(`🔒 Messaging Locked: You can only direct message users you follow and who have accepted your follow request. Click '+ Follow' on ${esc(name)}'s profile to send a request!`, 'warning');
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
      : (type === 'warning' ? 'bg-amber-950/95 border-amber-500 text-amber-100' : (type === 'error' ? 'bg-rose-950/95 border-rose-500 text-rose-100' : 'bg-slate-900/95 border-blue-500 text-slate-100'));

    const icon = type === 'success'
      ? 'fa-circle-check text-emerald-400'
      : (type === 'warning' ? 'fa-triangle-exclamation text-amber-400' : (type === 'error' ? 'fa-circle-exclamation text-rose-400' : 'fa-circle-info text-blue-400'));

    toast.className = `p-3.5 rounded-2xl border shadow-xl text-xs flex items-start gap-2.5 transition-all duration-300 pointer-events-auto transform translate-y-3 opacity-0 ${bgClass}`;
    
    // Create elements safely to prevent XSS
    const iconElem = document.createElement('i');
    iconElem.className = `fa-solid ${icon} text-sm mt-0.5 shrink-0`;
    
    const msgDiv = document.createElement('div');
    msgDiv.className = 'flex-1 leading-snug';
    msgDiv.textContent = msg;
    
    const closeBtn = document.createElement('button');
    closeBtn.className = 'text-white/60 hover:text-white text-xs ml-1';
    closeBtn.textContent = '×';
    closeBtn.onclick = () => toast.remove();
    
    toast.appendChild(iconElem);
    toast.appendChild(msgDiv);
    toast.appendChild(closeBtn);
    container.appendChild(toast);

    setTimeout(() => {
      toast.classList.remove('translate-y-3', 'opacity-0');
    }, 10);

    setTimeout(() => {
      toast.classList.add('opacity-0', 'translate-y-2');
      setTimeout(() => toast.remove(), 300);
    }, 4500);
  }

  // Expose for other pages (profile.html etc.)
  window.hirecoToast = showToast;

  /** Notifies listening pages that a connection state changed. */
  function notifyNetworkChanged() {
    try {
      window.dispatchEvent(new CustomEvent('hireco:network-changed'));
    } catch (_) { }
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
    const status = rec.status || profile.status || 'none';

    let statusPill = '';
    let actionButtons = '';

    const safePayloadStr = safePayload({
      targetKey: profile.targetKey,
      id: profile.id || null,
      name: profile.name,
      headline: profile.headline,
      status: status
    });

    const isSelfUser = isSelfCandidate(profile) || profile.status === 'self' || status === 'self';
    if (isSelfUser) {
      statusPill = `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-800 dark:bg-slate-800 dark:text-slate-200 border border-slate-300 dark:border-slate-700">Your Public Profile</span>`;
      actionButtons = `
        <a href="/profile" class="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-2 transition">
          <i class="fa-solid fa-pencil"></i> Edit Profile
        </a>
      `;
    } else if (status === 'accepted') {
      statusPill = `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-800 flex items-center gap-1.5"><span class="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span> Connected · Direct Chat Unlocked</span>`;
      actionButtons = `
        <button type="button" onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${safePayloadStr}'))); window.closeProfileModal();" 
                class="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-2 shadow-sm transition">
          <i class="fa-solid fa-message"></i> Direct Message
        </button>
        <button type="button" onclick="window.hirecoNetwork.unfollowUser(JSON.parse(decodeURIComponent('${safePayloadStr}'))); renderProfileModalContent(window.hirecoNetwork.getUserProfile('${esc(profile.targetKey)}'));" 
                class="px-3.5 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-rose-50 hover:text-rose-600 text-slate-700 dark:text-slate-300 text-xs font-semibold border border-slate-200 dark:border-slate-700 transition">
          Unfollow
        </button>
      `;
    } else if (status === 'incoming_pending') {
      statusPill = `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border border-blue-300 dark:border-blue-800 flex items-center gap-1.5"><i class="fa-solid fa-bell text-blue-500"></i> Follow Request Received</span>`;
      actionButtons = `
        <button type="button" onclick="window.hirecoNetwork.acceptFollowRequest('${esc(profile.targetKey)}'); window.closeProfileModal();" 
                class="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-2 shadow-sm transition">
          <i class="fa-solid fa-check"></i> Accept Connection &amp; Chat
        </button>
        <button type="button" onclick="window.hirecoNetwork.declineFollowRequest('${esc(profile.targetKey)}'); renderProfileModalContent(window.hirecoNetwork.getUserProfile('${esc(profile.targetKey)}'));" 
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
        <button type="button" onclick="window.hirecoNetwork.sendFollowRequest(JSON.parse(decodeURIComponent('${safePayloadStr}'))); renderProfileModalContent(window.hirecoNetwork.getUserProfile('${esc(profile.targetKey)}'));" 
                class="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold flex items-center gap-2 shadow-sm transition">
          <i class="fa-solid fa-user-plus"></i> Connect / Follow
        </button>
      `;
    }

    const skillsHtml = (profile.skills || []).map(s => `
      <span class="px-2.5 py-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-200/80 dark:border-slate-700 text-xs font-medium">
        ${esc(s)}
      </span>
    `).join('');

    const avatarHtml = profile.avatar
      ? `<img src="${esc(profile.avatar)}" alt="${esc(profile.name)}" class="w-full h-full object-cover" referrerpolicy="no-referrer">`
      : esc((profile.name || 'U')[0].toUpperCase());

    body.innerHTML = `
      <div class="flex items-end justify-between gap-4">
        <div class="w-20 h-20 rounded-2xl bg-gradient-to-tr from-blue-600 to-indigo-600 text-white font-black text-2xl flex items-center justify-center border-4 border-white dark:border-slate-900 shadow-xl shrink-0 overflow-hidden">
          ${avatarHtml}
        </div>
        <div class="flex items-center gap-2">
          ${actionButtons}
        </div>
      </div>

      <div>
        <div class="flex items-center gap-2 flex-wrap mt-2">
          <h2 class="text-xl font-extrabold text-slate-900 dark:text-white">${esc(profile.name)}</h2>
          <span class="px-2 py-0.5 rounded-full text-[10px] font-bold border ${profile.badgeColor || 'bg-blue-50 text-blue-700 border-blue-200'}">
            <i class="fa-solid fa-shield-check text-[9px] mr-1"></i> ${esc(profile.badge || 'Verified')}
          </span>
        </div>
        <p class="text-xs font-semibold text-slate-600 dark:text-slate-300 mt-1">${esc(profile.headline)}</p>
        <div class="flex items-center gap-3 text-slate-400 text-xs mt-1.5 flex-wrap">
          <span><i class="fa-solid fa-location-dot text-slate-400 mr-1"></i> ${esc(profile.location || 'Global')}</span>
          ${profile.company ? `<span>&middot;</span><span><i class="fa-solid fa-building text-slate-400 mr-1"></i> ${esc(profile.company)}</span>` : ''}
          ${profile.stats && profile.stats.connections ? `<span>&middot;</span><span><i class="fa-solid fa-user-group text-slate-400 mr-1"></i> ${esc(profile.stats.connections)} connections</span>` : ''}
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
            ${esc(profile.bio)}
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
        <button type="button" onclick="navigator.clipboard.writeText(window.location.origin + '/profile?u=${encodeURIComponent(profile.targetKey)}'); showToast('Profile link copied to clipboard!', 'success');" 
                class="hover:text-blue-600 flex items-center gap-1 font-medium">
          <i class="fa-solid fa-share-nodes"></i> Share Profile
        </button>
        <a href="/profile?u=${encodeURIComponent(profile.targetKey)}" class="hover:text-blue-600 flex items-center gap-1 font-medium">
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
            <button onclick="window.hirecoNetwork.refresh()" class="hover:text-blue-500 p-1" title="Refresh messages">
              <i class="fa-solid fa-rotate text-xs"></i>
            </button>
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

            <!-- Attachment Chip Row -->
            <div id="chat-attachment-row" class="hidden px-2.5 pt-1.5">
              <div class="flex items-center gap-2 px-2.5 py-1.5 rounded-xl bg-blue-50 dark:bg-blue-950/60 border border-blue-100 dark:border-blue-900 text-[11px] text-blue-700 dark:text-blue-300">
                <i class="fa-solid fa-briefcase"></i>
                <span id="chat-attachment-label" class="flex-1 truncate font-semibold"></span>
                <button type="button" onclick="window.clearChatAttachment()" class="text-blue-400 hover:text-rose-500 shrink-0" title="Remove attachment">
                  <i class="fa-solid fa-xmark"></i>
                </button>
              </div>
            </div>

            <!-- Chat Input Footer -->
            <div class="p-2.5 border-t border-slate-100 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col gap-1.5">
              <div class="flex items-center gap-1.5">
                <button type="button" onclick="window.attachJobToChat()" class="px-2 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-blue-50 hover:text-blue-600 text-slate-600 dark:text-slate-300 text-[10px] font-semibold transition" title="Share a job listing">
                  <i class="fa-solid fa-briefcase text-blue-500 mr-1"></i> Share Job
                </button>
              </div>
              <form id="chat-send-form" onsubmit="window.handleSendChatMessage(event)" class="flex items-center gap-2">
                <input type="text" id="chat-message-input" placeholder="Type a direct message..." autocomplete="off" maxlength="2000"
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
      syncFromServer();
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
    renderChatConversationsList();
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
    currentActiveChatUser = null;
    renderChatConversationsList();
  };

  function buildConversationEntries() {
    const entries = new Map();

    // 1. Server conversations (authoritative: real partner ids, unread counts)
    (Array.isArray(serverConversationsCache) ? serverConversationsCache : []).forEach(c => {
      if (!c || !c.partner_id) return;
      entries.set('uid_' + c.partner_id, {
        key: 'uid_' + c.partner_id,
        id: c.partner_id,
        name: c.partner_name || ('User ' + c.partner_id),
        headline: c.partner_headline || 'Member',
        avatar: c.partner_avatar || '',
        lastText: c.last_message_text || '',
        lastAt: c.last_message_at || '',
        unread: Number(c.unread_count) || 0,
        status: 'accepted'
      });
    });

    // 2. Local-only accepted connections (e.g. offline demo connections)
    const conns = getStoredConnections();
    Object.values(conns).forEach(c => {
      if (!c || c.status !== 'accepted') return;
      const k = getUserKey(c);
      const duplicate = [...entries.values()].some(e =>
        (c.id && e.id && Number(c.id) === Number(e.id)) ||
        (c.name && e.name && String(c.name).toLowerCase() === String(e.name).toLowerCase())
      );
      if (duplicate) return;

      const active = getActiveUser();
      const msgs = getStoredMessages()[[getUserKey(active), k].sort().join('_')] || [];
      const last = msgs[msgs.length - 1];
      entries.set(k, {
        key: k,
        id: c.id || null,
        name: c.name || 'Member',
        headline: c.headline || 'Member',
        avatar: c.avatar || c.avatarUrl || '',
        lastText: last ? last.content : '',
        lastAt: last ? last.timestamp : '',
        unread: 0,
        status: 'accepted',
        localRecord: c
      });
    });

    return [...entries.values()].sort((a, b) => String(b.lastAt || '').localeCompare(String(a.lastAt || '')));
  }

  function renderChatConversationsList() {
    const list = document.getElementById('chat-convos-list');
    if (!list) return;

    const entries = buildConversationEntries();

    if (entries.length === 0) {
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

    list.innerHTML = entries.map(c => {
      const payload = c.localRecord
        ? safePayload(c.localRecord)
        : safePayload({ targetKey: c.key, id: c.id, name: c.name, headline: c.headline, avatarUrl: c.avatar, status: 'accepted' });
      const avatarHtml = c.avatar
        ? `<img src="${esc(c.avatar)}" alt="" class="w-full h-full object-cover" referrerpolicy="no-referrer">`
        : esc((c.name || 'U')[0].toUpperCase());
      const unreadPill = c.unread > 0
        ? `<span class="px-1.5 py-0.5 rounded-full bg-blue-600 text-white text-[10px] font-bold min-w-[18px] text-center">${c.unread > 9 ? '9+' : c.unread}</span>`
        : `<span class="text-[10px] text-slate-400 font-semibold">${timeAgo(c.lastAt) || 'Connected'}</span>`;
      return `
        <div onclick="window.hirecoNetwork.openDirectChat(JSON.parse(decodeURIComponent('${payload}')))" 
             class="p-2.5 rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer flex items-center gap-3 border border-transparent hover:border-slate-200 dark:hover:border-slate-700 group">
          <div class="w-9 h-9 rounded-full bg-gradient-to-tr from-blue-600 to-indigo-600 text-white font-bold text-xs flex items-center justify-center shrink-0 overflow-hidden">
            ${avatarHtml}
          </div>
          <div class="min-w-0 flex-1">
            <div class="flex items-center justify-between gap-2">
              <span class="font-bold text-slate-900 dark:text-white text-xs truncate">${esc(c.name)}</span>
              ${unreadPill}
            </div>
            <div class="text-[11px] truncate mt-0.5 ${c.lastText ? 'text-slate-500 dark:text-slate-400' : 'text-slate-400'}">
              ${c.lastText ? esc(c.lastText) : esc(c.headline || 'Member')}
            </div>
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
        <div class="flex items-center gap-2 truncate cursor-pointer hover:opacity-80 transition" onclick="window.hirecoNetwork.viewUserProfile('${esc(targetKey)}')">
          <div class="w-6 h-6 rounded-full bg-blue-600 text-white font-bold text-[10px] flex items-center justify-center shrink-0 overflow-hidden">
            ${targetUser.avatar ? `<img src="${esc(targetUser.avatar)}" alt="" class="w-full h-full object-cover" referrerpolicy="no-referrer">` : esc((name || 'U')[0].toUpperCase())}
          </div>
          <div class="truncate">
            <span class="font-bold text-slate-900 dark:text-white">${esc(name)}</span>
            <span class="text-slate-400 text-[10px] ml-1 truncate">· ${esc(headline)}</span>
          </div>
        </div>
        <div class="flex items-center gap-1.5 shrink-0">
          <button type="button" onclick="window.hirecoNetwork.viewUserProfile('${esc(targetKey)}')" class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-[10px] font-semibold hover:bg-slate-200" title="View Full Profile">
            Profile
          </button>
          <span class="px-1.5 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950 text-emerald-600 dark:text-emerald-400 text-[9px] font-bold">
            ✓ Connected
          </span>
        </div>
      `;
    }

    renderMessageHistory(targetUser);
    const input = document.getElementById('chat-message-input');
    if (input) input.focus();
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
            You and ${esc(targetUser.name || 'this user')} are connected. Send a message or share an opportunity!
          </p>
        </div>
      `;
      return;
    }

    stream.innerHTML = messages.map(m => {
      const isMine = m.senderKey === activeKey;
      const statusIcon = m.status === 'pending'
        ? '<i class="fa-solid fa-clock text-[9px] ml-1" title="Sending…"></i>'
        : (m.status === 'failed' ? '<i class="fa-solid fa-triangle-exclamation text-[9px] ml-1 text-rose-400" title="Not delivered"></i>' : '');
      const failedChip = m.status === 'failed'
        ? `<button type="button" onclick="window.retryChatMessage('${esc(m.id)}')" class="text-[9px] text-rose-500 hover:text-rose-600 font-bold underline">Not delivered — tap to retry</button>`
        : '';
      const attachmentHtml = m.attachment ? `
        <div class="mb-1.5 p-2 rounded-xl bg-black/10 dark:bg-black/30 border border-white/20 text-[11px] flex items-center gap-1.5 font-bold">
          <i class="fa-solid fa-briefcase"></i>
          <span class="truncate">${esc(m.attachment)}</span>
        </div>
      ` : '';
      return `
        <div class="flex flex-col ${isMine ? 'items-end' : 'items-start'}">
          <div class="max-w-[85%] rounded-2xl px-3.5 py-2 text-xs leading-relaxed ${isMine
          ? 'bg-blue-600 text-white rounded-br-xs shadow-xs'
          : 'bg-white dark:bg-slate-800 text-slate-900 dark:text-white rounded-bl-xs border border-slate-200/80 dark:border-slate-700 shadow-xs'
        }">
            ${attachmentHtml}
            <div>${esc(m.content)}</div>
          </div>
          <span class="text-[9px] text-slate-400 mt-1 px-1 flex items-center gap-1">
            ${m.time || 'Just now'}${statusIcon}${failedChip}
          </span>
        </div>
      `;
    }).join('');

    stream.scrollTop = stream.scrollHeight;
  }

  // --- Handle Send Message (Pure P2P, No Bot Replies) ---
  window.handleSendChatMessage = async function (e) {
    if (e) e.preventDefault();
    const input = document.getElementById('chat-message-input');
    if (!input || !currentActiveChatUser) return;

    const raw = input.value.trim();
    const attachment = pendingAttachment;
    if (!raw && !attachment) return;
    let content;
    if (!raw && attachment) {
      // Sensible default when sharing a job with an empty message
      content = `Sharing an opportunity with you: ${attachment.title}`;
    } else {
      content = raw;
    }
    input.value = '';

    // Clear attachment chip
    if (attachment) clearChatAttachment();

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

    const now = new Date();
    const localMsg = {
      id: 'msg_' + Date.now(),
      senderKey: activeKey,
      senderName: active.name,
      content: content,
      attachment: attachment ? attachment.title : '',
      jobId: attachment ? (attachment.jobId || '') : '',
      time: now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      timestamp: now.toISOString(),
      status: 'pending'
    };

    // Optimistic append
    const msgsStore = getStoredMessages();
    const convKey = [activeKey, targetKey].sort().join('_');
    if (!msgsStore[convKey]) msgsStore[convKey] = [];
    msgsStore[convKey].push(localMsg);
    saveStoredMessages(msgsStore);
    renderMessageHistory(currentActiveChatUser);
    renderChatConversationsList();

    await deliverMessage(localMsg);
    saveStoredMessages(msgsStore);
    renderMessageHistory(currentActiveChatUser);
    renderChatConversationsList();
  };

  async function deliverMessage(localMsg) {
    const active = getActiveUser();
    const target = currentActiveChatUser;
    const targetId = target && target.id && Number(target.id) > 1 ? Number(target.id) : null;

    if (!targetId) {
      // localStorage-only connection (no backend identity) — stays local
      localMsg.status = 'sent';
      return true;
    }

    const data = await apiFetch('/api/messages/send', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({
        receiver_id: targetId,
        content: localMsg.content,
        job_id_attachment: localMsg.jobId ? String(localMsg.jobId) : (localMsg.attachment || '')
      })
    }, 8000);

    if (data && data.id) {
      localMsg.status = 'sent';
      localMsg.serverId = data.id;
      localMsg.timestamp = data.created_at || localMsg.timestamp;
      localMsg.time = formatMsgTime(localMsg.timestamp);
      return true;
    }

    localMsg.status = 'failed';
    showToast('Message not delivered — check your connection and tap the message to retry.', 'error');
    return false;
  }

  // --- Retry Failed Message ---
  window.retryChatMessage = async function (msgId) {
    if (!currentActiveChatUser) return;
    const active = getActiveUser();
    const targetKey = getUserKey(currentActiveChatUser);
    const activeKey = getUserKey(active);
    const convKey = [activeKey, targetKey].sort().join('_');

    const msgsStore = getStoredMessages();
    const msg = (msgsStore[convKey] || []).find(m => m.id === msgId);
    if (!msg || msg.status !== 'failed') return;

    msg.status = 'pending';
    saveStoredMessages(msgsStore);
    renderMessageHistory(currentActiveChatUser);

    const ok = await deliverMessage(msg);
    saveStoredMessages(msgsStore);
    renderMessageHistory(currentActiveChatUser);
    if (ok) {
      showToast('Message delivered.', 'success');
      syncFromServer(true);
    }
  };

  // --- Job Attachment Picker (replaces prompt()) ---
  window.attachJobToChat = function () {
    if (!currentActiveChatUser) return;

    let picker = document.getElementById('hireco-job-picker');
    if (picker) picker.remove();

    let jobs = [];
    try {
      jobs = JSON.parse(localStorage.getItem('hireco_saved_jobs') || '[]');
      if (!Array.isArray(jobs)) jobs = [];
    } catch (e) {
      jobs = [];
    }

    picker = document.createElement('div');
    picker.id = 'hireco-job-picker';
    picker.className = 'fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs';
    picker.innerHTML = `
      <div class="bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 shadow-2xl max-w-md w-full overflow-hidden max-h-[80vh] flex flex-col">
        <div class="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
          <div class="font-bold text-sm text-slate-900 dark:text-white flex items-center gap-2">
            <i class="fa-solid fa-briefcase text-blue-600"></i> Share a Job
          </div>
          <button type="button" onclick="this.closest('#hireco-job-picker').remove()" class="w-7 h-7 rounded-full bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 text-slate-500 flex items-center justify-center text-xs">
            <i class="fa-solid fa-xmark"></i>
          </button>
        </div>
        <div class="p-4 overflow-y-auto flex-1 space-y-2">
          ${jobs.length === 0 ? `
            <div class="text-center py-6 text-slate-400 text-xs">
              <i class="fa-regular fa-bookmark text-xl mb-2 block text-slate-300"></i>
              No saved jobs yet. Enter a title manually below.
            </div>
          ` : jobs.map((j, idx) => `
            <button type="button" data-job-idx="${idx}" 
                    class="w-full text-left p-3 rounded-xl border border-slate-200 dark:border-slate-700 hover:border-blue-500 hover:bg-blue-50/50 dark:hover:bg-blue-950/40 transition">
              <div class="font-bold text-xs text-slate-900 dark:text-white truncate">${esc(j.title || 'Untitled role')}</div>
              <div class="text-[11px] text-slate-400 truncate">${esc(j.company || '')}${j.location ? ' · ' + esc(j.location) : ''}</div>
            </button>
          `).join('')}
        </div>
        <div class="p-4 border-t border-slate-100 dark:border-slate-800 flex items-center gap-2">
          <input type="text" id="job-picker-custom" placeholder="Or type a job title / company…" maxlength="120"
                 class="flex-1 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500" />
          <button type="button" id="job-picker-attach-btn" 
                  class="px-3 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold transition">Attach</button>
        </div>
      </div>
    `;
    // Wire buttons programmatically to avoid inline-JSON quoting issues
    picker.querySelectorAll('[data-job-idx]').forEach(btn => {
      btn.addEventListener('click', function () {
        const j = jobs[Number(this.getAttribute('data-job-idx'))] || {};
        window.selectJobAttachment(j.title || 'Untitled role', j.id || '');
      });
    });
    const attachBtn = picker.querySelector('#job-picker-attach-btn');
    if (attachBtn) {
      attachBtn.addEventListener('click', function () {
        const custom = picker.querySelector('#job-picker-custom');
        window.selectJobAttachment(custom ? custom.value.trim() : '', '');
      });
    }
    document.body.appendChild(picker);
    picker.addEventListener('click', function (e) {
      if (e.target === picker) picker.remove();
    });
  };

  window.selectJobAttachment = function (title, jobId) {
    const picker = document.getElementById('hireco-job-picker');
    if (picker) picker.remove();
    title = String(title || '').trim();
    if (!title || !currentActiveChatUser) return;

    pendingAttachment = { title: title, jobId: String(jobId || '') };

    const row = document.getElementById('chat-attachment-row');
    const label = document.getElementById('chat-attachment-label');
    if (row) row.classList.remove('hidden');
    if (label) label.textContent = title;

    const input = document.getElementById('chat-message-input');
    if (input) input.focus();
  };

  window.clearChatAttachment = function () {
    pendingAttachment = null;
    const row = document.getElementById('chat-attachment-row');
    if (row) row.classList.add('hidden');
  };

  // --- Header Notifications Dropdown Toggle ---
  window.toggleNotificationsTray = function (e) {
    if (e) e.stopPropagation();
    const menu = document.getElementById('notif-tray-menu');
    if (!menu) return;
    menu.classList.toggle('hidden');
    if (!menu.classList.contains('hidden')) syncFromServer();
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
    updateDockUnreadBadge();
    updateAllFollowButtons();
    syncFromServer(true);
    startPolling();
  });

})();
