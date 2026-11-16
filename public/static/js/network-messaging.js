/**
 * Hireco Network Following & Direct 1-on-1 Messaging Engine
 * 
 * Enforces follow-acceptance permissions: users can only send direct messages (DMs)
 * to individuals they follow and who have accepted their follow request.
 * 
 * Works with FastAPI backend (/api/network and /api/messages) with graceful LocalStorage
 * fallback for static Firebase hosting.
 */

(function () {
  'use strict';

  // --- State & Storage Keys ---
  const STORAGE_KEY_CONNECTIONS = 'hireco_network_connections';
  const STORAGE_KEY_MESSAGES = 'hireco_direct_messages';
  const STORAGE_KEY_CONVERSATIONS = 'hireco_direct_conversations';

  let currentActiveChatUser = null;
  let isChatDockOpen = false;
  let isChatDockMinimized = false;

  // --- Helper: Get Current Authenticated User ---
  function getActiveUser() {
    try {
      const u = JSON.parse(localStorage.getItem('hireco_user') || 'null');
      if (u && (u.email || u.id)) {
        return {
          id: u.id || 1,
          email: u.email || 'demo@hireco.dev',
          name: u.full_name || u.name || 'Bhargav Gandhodhi Krishna',
          headline: u.headline || 'Product Management · Software Engineer',
          avatar: u.avatar_url || ''
        };
      }
    } catch (e) {
      console.warn('NetworkMessaging: User parse error', e);
    }
    // Default demo active user
    return {
      id: 1,
      email: 'bhargav@hireco.dev',
      name: 'Bhargav Gandhodhi Krishna',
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

  // --- Deterministic User Key ---
  function getUserKey(userOrName) {
    if (!userOrName) return 'user_unknown';
    if (typeof userOrName === 'object') {
      return String(userOrName.id || userOrName.email || userOrName.name || 'unknown').toLowerCase().trim();
    }
    return String(userOrName).toLowerCase().trim();
  }

  // --- Check Relationship Status ---
  // returns: 'none' | 'pending' | 'accepted' | 'incoming_pending'
  window.hirecoNetwork = {
    getRelationshipStatus: async function (targetUser) {
      const active = getActiveUser();
      const targetKey = getUserKey(targetUser);
      const activeKey = getUserKey(active);

      if (targetKey === activeKey) return { status: 'self', canMessage: false };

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
        } catch (err) {
          // Fall back to local store
        }
      }

      // 2. LocalStorage Fallback (Static Firebase Resilience)
      const conns = getStoredConnections();
      const record = conns[targetKey];

      if (!record) return { status: 'none', canMessage: false };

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

    // --- Send Follow Request ---
    sendFollowRequest: async function (targetUser) {
      const active = getActiveUser();
      const targetKey = getUserKey(targetUser);
      const targetName = typeof targetUser === 'object' ? (targetUser.name || targetUser.author || targetUser.full_name) : targetUser;
      const targetHeadline = typeof targetUser === 'object' ? (targetUser.headline || targetUser.role || '') : '';
      const targetAvatar = typeof targetUser === 'object' ? (targetUser.avatarUrl || targetUser.avatar || '') : '';

      // Try Backend API
      const targetId = targetUser.id || (typeof targetUser === 'number' ? targetUser : null);
      if (targetId) {
        try {
          const res = await fetch(`/api/network/follow/${targetId}`, {
            method: 'POST',
            headers: { 'X-User-Id': String(active.id) }
          });
          if (res.ok) {
            console.log('Follow request delivered via API');
          }
        } catch (err) {
          console.warn('API follow offline, using local store');
        }
      }

      // Update LocalStore
      const conns = getStoredConnections();
      conns[targetKey] = {
        targetKey,
        name: targetName,
        headline: targetHeadline,
        avatar: targetAvatar,
        status: 'pending',
        direction: 'outgoing',
        updatedAt: new Date().toISOString()
      };
      saveStoredConnections(conns);

      // Refresh UI buttons and notifications
      updateAllFollowButtons();
      showToast(`Follow request sent to ${targetName}. Chat will unlock once accepted!`, 'info');
      return 'pending';
    },

    // --- Accept Incoming Follow Request ---
    acceptFollowRequest: async function (targetKey) {
      const active = getActiveUser();
      const conns = getStoredConnections();
      const record = conns[targetKey];

      if (!record) return;

      // Try Backend API
      if (record.requestId) {
        try {
          await fetch(`/api/network/requests/${record.requestId}/accept`, {
            method: 'POST',
            headers: { 'X-User-Id': String(active.id) }
          });
        } catch (err) {
          console.warn('API accept offline');
        }
      }

      // Mark Accepted locally
      record.status = 'accepted';
      record.updatedAt = new Date().toISOString();
      conns[targetKey] = record;
      saveStoredConnections(conns);

      updateNotificationBadge();
      updateAllFollowButtons();
      renderChatConversationsList();
      showToast(`Follow request accepted! You can now direct message with ${record.name}.`, 'success');
    },

    // --- Decline Incoming Follow Request ---
    declineFollowRequest: async function (targetKey) {
      const conns = getStoredConnections();
      if (conns[targetKey]) {
        delete conns[targetKey];
        saveStoredConnections(conns);
      }
      updateNotificationBadge();
      showToast(`Follow request declined.`, 'info');
    },

    // --- Unfollow / Disconnect ---
    unfollowUser: async function (targetUser) {
      const active = getActiveUser();
      const targetKey = getUserKey(targetUser);

      // Try API
      const targetId = targetUser.id || (typeof targetUser === 'number' ? targetUser : null);
      if (targetId) {
        try {
          await fetch(`/api/network/unfollow/${targetId}`, {
            method: 'DELETE',
            headers: { 'X-User-Id': String(active.id) }
          });
        } catch (e) {}
      }

      const conns = getStoredConnections();
      if (conns[targetKey]) {
        delete conns[targetKey];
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

      if (statusRes.status !== 'accepted') {
        showLockedChatNotice(targetUser, statusRes.status);
        return;
      }

      currentActiveChatUser = targetUser;
      openChatDock();
      renderActiveChatPane(targetUser);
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
              <div class="w-8 h-8 rounded-full bg-blue-600 text-white font-bold flex items-center justify-center text-xs shrink-0">
                ${(req.name || 'U')[0].toUpperCase()}
              </div>
              <div class="min-w-0 flex-1">
                <div class="font-bold text-slate-900 dark:text-white text-xs truncate">${req.name}</div>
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
    const record = conns[targetKey];
    const status = record ? record.status : 'none';

    // JSON encoded target payload for onclick
    const safePayload = encodeURIComponent(JSON.stringify({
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
  }

  // --- Locked Chat Notification Modal / Toast ---
  function showLockedChatNotice(targetUser, status) {
    const name = targetUser.name || targetUser.author || 'this user';
    if (status === 'pending') {
      showToast(`⏳ Messaging Locked: Your follow request to ${name} is pending. Direct messaging will unlock once they accept.`, 'warning');
    } else {
      showToast(`🔒 Messaging Locked: You can only direct message users you follow and who have accepted your follow request. Click '+ Follow' on ${name}'s post to send a request!`, 'warning');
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
      <div id="chat-dock-window" class="hidden pointer-events-auto w-80 sm:w-[480px] h-[440px] bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-tl-2xl shadow-2xl flex flex-col overflow-hidden">
        
        <!-- Dock Header -->
        <div class="px-4 py-2.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between bg-slate-50/60 dark:bg-slate-800/40">
          <div class="flex items-center gap-2">
            <button id="chat-back-btn" onclick="window.showChatConversationsList()" class="hidden text-slate-400 hover:text-slate-600 dark:hover:text-white p-1 mr-1">
              <i class="fa-solid fa-arrow-left text-xs"></i>
            </button>
            <div id="chat-header-title" class="font-bold text-slate-900 dark:text-white text-xs truncate">
              Connected Messages
            </div>
          </div>
          <div class="flex items-center gap-2 text-slate-400">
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
            <div class="text-[11px] font-bold text-slate-400 uppercase tracking-wider mb-2 px-1">
              Accepted Connections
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

  window.openChatDock = function () {
    const win = document.getElementById('chat-dock-window');
    const icon = document.getElementById('chat-dock-icon');
    if (win) win.classList.remove('hidden');
    if (icon) icon.className = 'fa-solid fa-chevron-down';
    isChatDockOpen = true;
  };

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
    const accepted = Object.values(conns).filter(c => c.status === 'accepted');

    if (accepted.length === 0) {
      list.innerHTML = `
        <div class="text-center py-10 px-4 text-slate-400">
          <div class="w-10 h-10 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-400 flex items-center justify-center mx-auto mb-2 text-sm">
            <i class="fa-solid fa-user-group"></i>
          </div>
          <div class="font-bold text-slate-700 dark:text-slate-300 text-xs">No Connections Yet</div>
          <p class="text-[11px] text-slate-400 mt-1 leading-relaxed">
            Follow users from the Community Feed. Once they accept your request, they will appear here for 1-on-1 direct messaging.
          </p>
        </div>
      `;
      return;
    }

    list.innerHTML = accepted.map(c => `
      <div onclick="window.hirecoNetwork.openDirectChat(${JSON.stringify(c).replace(/"/g, '&quot;')})" 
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
    `).join('');
  }

  // --- Render Active Chat Pane ---
  function renderActiveChatPane(targetUser) {
    document.getElementById('chat-pane-convos').classList.add('hidden');
    document.getElementById('chat-pane-active').classList.remove('hidden');
    document.getElementById('chat-back-btn').classList.remove('hidden');

    const name = targetUser.name || targetUser.author || 'User';
    const headline = targetUser.headline || targetUser.role || 'Member';
    document.getElementById('chat-header-title').textContent = name;

    const bar = document.getElementById('chat-active-partner-bar');
    if (bar) {
      bar.innerHTML = `
        <div class="flex items-center gap-2 truncate">
          <div class="w-6 h-6 rounded-full bg-blue-600 text-white font-bold text-[10px] flex items-center justify-center shrink-0">
            ${(name || 'U')[0].toUpperCase()}
          </div>
          <div class="truncate">
            <span class="font-bold text-slate-900 dark:text-white">${name}</span>
            <span class="text-slate-400 text-[10px] ml-1 truncate">· ${headline}</span>
          </div>
        </div>
        <span class="px-1.5 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950 text-emerald-600 dark:text-emerald-400 text-[9px] font-bold shrink-0">
          ✓ Connected
        </span>
      `;
    }

    renderMessageHistory(targetUser);
  }

  // --- Render Message History ---
  function renderMessageHistory(targetUser) {
    const stream = document.getElementById('chat-messages-stream');
    if (!stream) return;

    const active = getActiveUser();
    const targetKey = getUserKey(targetUser);
    const msgsStore = getStoredMessages();
    const convKey = [getUserKey(active), targetKey].sort().join('_');
    const messages = msgsStore[convKey] || [];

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

    const activeKey = getUserKey(active);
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
    const record = conns[targetKey];
    if (!record || record.status !== 'accepted') {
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
      } catch (err) {
        console.warn('API send offline, using local store');
      }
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
  };

  // --- Share Job Attachment Shortcut ---
  window.attachJobToChat = function () {
    const jobTitle = prompt('Enter Job Title to share (e.g. Senior Backend Engineer @ Stripe):', 'Senior Full Stack Engineer (Python/React)');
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
      content: `I wanted to share this role on Hireco with you! Let me know if you are interested.`,
      attachment: jobTitle,
      time: now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      timestamp: now.toISOString()
    });
    saveStoredMessages(msgsStore);
    renderMessageHistory(currentActiveChatUser);
  };

  // --- Seed Realistic Initial Connection Request for Demo ---
  function seedInitialConnectionIfEmpty() {
    const conns = getStoredConnections();
    if (Object.keys(conns).length === 0) {
      // Seed an incoming follow request from a hiring lead so user can immediately test Accept & Chat!
      conns['sarah_jenkins'] = {
        targetKey: 'sarah_jenkins',
        name: 'Sarah Jenkins',
        headline: 'Staff Recruiter & Engineering Lead @ Anthropic',
        avatar: '',
        status: 'incoming_pending',
        requestId: 991,
        updatedAt: new Date().toISOString()
      };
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
    updateNotificationBadge();
    updateAllFollowButtons();
  });

})();
