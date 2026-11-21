/**
 * Hireco Service Worker
 * Provides offline caching, background sync, and push notifications
 */

const CACHE_NAME = 'hireco-v3';
const STATIC_CACHE = 'hireco-static-v3';
const DYNAMIC_CACHE = 'hireco-dynamic-v3';
const API_CACHE = 'hireco-api-v3';

// Assets to cache on install
const STATIC_ASSETS = [
  '/',
  '/static/css/style.css',
  '/static/js/app.js',
  '/static/js/search-engine.js',
  '/static/js/auth-sync.js',
  '/static/manifest.json',
  '/static/favicon.svg',
  '/static/icons/icon-192x192.png',
  '/static/icons/icon-512x512.png',
  'https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css',
  'https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap'
];

// Cache strategies
const CACHE_STRATEGIES = {
  // Cache first for static assets
  static: 'cache-first',
  // Network first for API calls
  api: 'network-first',
  // Stale while revalidate for HTML pages
  html: 'stale-while-revalidate',
  // Cache only for images
  images: 'cache-first'
};

// Install event - cache static assets
self.addEventListener('install', (event) => {
  console.log('[SW] Installing service worker...');
  event.waitUntil(
    caches.open(STATIC_CACHE)
      .then((cache) => {
        console.log('[SW] Caching static assets');
        // Use no credentials for cross-origin, same-origin for local
  return Promise.all(STATIC_ASSETS.map(url => {
    const urlObj = new URL(url, self.location.href);
    const isCrossOrigin = urlObj.origin !== self.location.origin;
    const req = new Request(url, {
      credentials: isCrossOrigin ? 'omit' : 'same-origin',
      mode: isCrossOrigin ? 'cors' : 'same-origin'
    });
    return fetch(req).then(resp => {
      if (resp.ok) return cache.put(req, resp);
    }).catch(err => console.warn('[SW] skip asset:', url, err));
  }));
      })
      .then(() => {
        console.log('[SW] Static assets cached');
        return self.skipWaiting();
      })
      .catch((error) => {
        console.error('[SW] Failed to cache static assets:', error);
      })
  );
});

// Activate event - clean up old caches
self.addEventListener('activate', (event) => {
  console.log('[SW] Activating service worker...');
  event.waitUntil(
    caches.keys()
      .then((cacheNames) => {
        return Promise.all(
          cacheNames
            .filter((name) => name !== STATIC_CACHE && name !== DYNAMIC_CACHE && name !== API_CACHE)
            .map((name) => {
              console.log('[SW] Deleting old cache:', name);
              return caches.delete(name);
            })
        );
      })
      .then(() => {
        console.log('[SW] Service worker activated');
        return self.clients.claim();
      })
  );
});

// Fetch event - handle requests with appropriate strategy
self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);

  // Skip non-GET requests
  if (request.method !== 'GET') {
    return;
  }

  // Skip cross-origin requests entirely: let the browser handle them
  // (with the page's CSP) instead of intercepting and risking a 503 fallback.
  if (url.origin !== location.origin) {
    return;
  }

  // Determine cache strategy based on request type
  const strategy = getCacheStrategy(request, url);

  event.respondWith(handleRequest(request, strategy));
});

// Determine cache strategy
function getCacheStrategy(request, url) {
  // API calls - network first
  if (url.pathname.startsWith('/api/')) {
    return CACHE_STRATEGIES.api;
  }

  // Static assets - cache first
  if (url.pathname.startsWith('/static/') ||
      url.href.includes('cdnjs.cloudflare.com') ||
      url.href.includes('fonts.googleapis.com') ||
      url.href.includes('fonts.gstatic.com')) {
    return CACHE_STRATEGIES.static;
  }

  // Images - cache first
  if (request.destination === 'image' || url.pathname.match(/\.(png|jpg|jpeg|svg|webp|ico)$/)) {
    return CACHE_STRATEGIES.images;
  }

  // HTML pages - stale while revalidate
  if (request.headers.get('accept')?.includes('text/html') || url.pathname === '/') {
    return CACHE_STRATEGIES.html;
  }

  // Default - network first
  return CACHE_STRATEGIES.api;
}

// Handle request with appropriate strategy
async function handleRequest(request, strategy) {
  switch (strategy) {
    case 'cache-first':
      return cacheFirst(request);
    case 'network-first':
      return networkFirst(request);
    case 'stale-while-revalidate':
      return staleWhileRevalidate(request);
    default:
      return networkFirst(request);
  }
}

// Cache first strategy
async function cacheFirst(request) {
  const cached = await caches.match(request);
  if (cached) {
    return cached;
  }

  try {
    const response = await fetch(request);
    if (response.ok) {
      const cache = await caches.open(STATIC_CACHE);
      cache.put(request, response.clone());
    }
    return response;
  } catch (error) {
    console.error('[SW] Cache-first fetch failed:', error);
    return new Response('Offline', { status: 503 });
  }
}

// Network first strategy
async function networkFirst(request) {
  const cacheName = request.url.includes('/api/') ? API_CACHE : DYNAMIC_CACHE;

  try {
    const response = await fetch(request);
    if (response.ok) {
      const cache = await caches.open(cacheName);
      cache.put(request, response.clone());
    }
    return response;
  } catch (error) {
    console.log('[SW] Network failed, trying cache:', request.url);
    const cached = await caches.match(request);
    if (cached) {
      return cached;
    }
    // Return offline page for navigation requests
    if (request.mode === 'navigate') {
      const cachedHome = await caches.match('/');
      return cachedHome || new Response('Offline', { status: 503, headers: { 'Content-Type': 'text/html' } });
    }
    return new Response(JSON.stringify({ error: 'Offline', message: 'No cached version available' }), {
      status: 503,
      headers: { 'Content-Type': 'application/json' }
    });
  }
}

// Stale while revalidate strategy
async function staleWhileRevalidate(request) {
  const cacheName = DYNAMIC_CACHE;
  const cached = await caches.match(request);

  const fetchPromise = fetch(request).then((response) => {
    if (response.ok) {
      const clone = response.clone();
      caches.open(cacheName).then(c => c.put(request, clone));
    }
    return response;
  }).catch(() => cached || new Response('Offline', { status: 503 }));

  const result = cached || await fetchPromise;
  return result instanceof Response ? result : new Response('Offline', { status: 503 });
}

// Background sync for offline actions
self.addEventListener('sync', (event) => {
  console.log('[SW] Background sync:', event.tag);

  if (event.tag === 'save-job') {
    event.waitUntil(syncSavedJobs());
  } else if (event.tag === 'track-job') {
    event.waitUntil(syncTrackedJobs());
  } else if (event.tag === 'post-job') {
    event.waitUntil(syncPostedJobs());
  }
});

// Sync saved jobs when online
async function syncSavedJobs() {
  try {
    const db = await openDB();
    const pending = await getPendingActions(db, 'save-job');

    for (const action of pending) {
      try {
        const response = await fetch('/api/save-job', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(action.data)
        });

        if (response.ok) {
          await removePendingAction(db, action.id);
        }
      } catch (error) {
        console.error('[SW] Failed to sync save-job:', error);
      }
    }
  } catch (error) {
    console.error('[SW] Sync saved jobs failed:', error);
  }
}

// Sync tracked jobs when online
async function syncTrackedJobs() {
  try {
    const db = await openDB();
    const pending = await getPendingActions(db, 'track-job');

    for (const action of pending) {
      try {
        const response = await fetch('/api/track-job', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(action.data)
        });

        if (response.ok) {
          await removePendingAction(db, action.id);
        }
      } catch (error) {
        console.error('[SW] Failed to sync track-job:', error);
      }
    }
  } catch (error) {
    console.error('[SW] Sync tracked jobs failed:', error);
  }
}

// Sync posted jobs when online
async function syncPostedJobs() {
  try {
    const db = await openDB();
    const pending = await getPendingActions(db, 'post-job');

    for (const action of pending) {
      try {
        const response = await fetch('/api/post-job', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(action.data)
        });

        if (response.ok) {
          await removePendingAction(db, action.id);
        }
      } catch (error) {
        console.error('[SW] Failed to sync post-job:', error);
      }
    }
  } catch (error) {
    console.error('[SW] Sync posted jobs failed:', error);
  }
}

// IndexedDB helpers for background sync
function openDB() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('HirecoOffline', 1);

    request.onerror = () => reject(request.error);
    request.onsuccess = () => resolve(request.result);

    request.onupgradeneeded = (event) => {
      const db = event.target.result;
      if (!db.objectStoreNames.contains('pendingActions')) {
        db.createObjectStore('pendingActions', { keyPath: 'id', autoIncrement: true });
      }
    };
  });
}

function getPendingActions(db, type) {
  return new Promise((resolve, reject) => {
    const transaction = db.transaction(['pendingActions'], 'readonly');
    const store = transaction.objectStore('pendingActions');
    const index = store.index('type');
    const request = index.getAll(type);

    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function removePendingAction(db, id) {
  return new Promise((resolve, reject) => {
    const transaction = db.transaction(['pendingActions'], 'readwrite');
    const store = transaction.objectStore('pendingActions');
    const request = store.delete(id);

    request.onsuccess = () => resolve();
    request.onerror = () => reject(request.error);
  });
}

// Push notifications
self.addEventListener('push', (event) => {
  console.log('[SW] Push received');

  let data = { title: 'Hireco', body: 'New job alert!', icon: '/static/icons/icon-192x192.png' };

  if (event.data) {
    try {
      data = { ...data, ...event.data.json() };
    } catch (e) {
      data.body = event.data.text();
    }
  }

  const options = {
    body: data.body,
    icon: data.icon,
    badge: '/static/icons/badge-72x72.png',
    vibrate: [200, 100, 200],
    tag: data.tag || 'hireco-notification',
    requireInteraction: true,
    actions: [
      { action: 'view', title: 'View Job', icon: '/static/icons/action-view.png' },
      { action: 'dismiss', title: 'Dismiss', icon: '/static/icons/action-dismiss.png' }
    ],
    data: data.url || '/'
  };

  event.waitUntil(
    self.registration.showNotification(data.title, options)
  );
});

// Notification click handler
self.addEventListener('notificationclick', (event) => {
  console.log('[SW] Notification clicked:', event.action);

  event.notification.close();

  if (event.action === 'view') {
    event.waitUntil(
      clients.matchAll({ type: 'window', includeUncontrolled: true })
        .then((clientList) => {
          for (const client of clientList) {
            if (client.url === event.notification.data && 'focus' in client) {
              return client.focus();
            }
          }
          return clients.openWindow(event.notification.data);
        })
    );
  }
});

// Message handler for communication with main thread
self.addEventListener('message', (event) => {
  console.log('[SW] Message received:', event.data);

  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }

  if (event.data && event.data.type === 'CACHE_URLS') {
    event.waitUntil(
      caches.open(DYNAMIC_CACHE)
        .then((cache) => cache.addAll(event.data.urls))
    );
  }

  if (event.data && event.data.type === 'GET_VERSION') {
    event.ports[0].postMessage({ version: CACHE_NAME });
  }
});

// Periodic background sync (if supported)
self.addEventListener('periodicsync', (event) => {
  if (event.tag === 'refresh-jobs') {
    event.waitUntil(refreshJobsCache());
  }
});

async function refreshJobsCache() {
  try {
    const response = await fetch('/api/jobs?limit=50');
    if (response.ok) {
      const cache = await caches.open(API_CACHE);
      await cache.put('/api/jobs?limit=50', response.clone());
      console.log('[SW] Jobs cache refreshed');
    }
  } catch (error) {
    console.error('[SW] Failed to refresh jobs cache:', error);
  }
}

console.log('[SW] Service worker loaded:', CACHE_NAME);