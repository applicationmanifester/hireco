/**
 * Hireco Telemetry & Analytics Beacon Tracker
 * Captures user interactions, searches, outbound application clicks, and performance
 * Uses navigator.sendBeacon with fetch fallback for non-blocking telemetry.
 */
(function() {
  'use strict';

  // Generate or retrieve persistent anonymous session ID
  let sessionId = sessionStorage.getItem('hireco_session_id');
  if (!sessionId) {
    sessionId = 'sess_' + Math.random().toString(36).substring(2, 11) + '_' + Date.now().toString(36);
    sessionStorage.setItem('hireco_session_id', sessionId);
  }

  // Get current logged-in user if available in localStorage
  function getCurrentUserId() {
    try {
      const userStr = localStorage.getItem('hireco_user');
      if (userStr) {
        const u = JSON.parse(userStr);
        return u.id || u.user_id || null;
      }
    } catch(e) {}
    return null;
  }

  // Core beacon sender
  function sendEvent(eventType, eventData = {}) {
    const payload = {
      event_type: eventType,
      user_id: getCurrentUserId(),
      session_id: sessionId,
      path: window.location.pathname + window.location.search,
      event_data: eventData
    };

    // 1. Record authentic event in local telemetry log
    try {
      const stored = JSON.parse(localStorage.getItem('hireco_real_telemetry') || '[]');
      stored.push({
        event_type: eventType,
        session_id: sessionId,
        path: window.location.pathname,
        data: eventData,
        timestamp: Date.now()
      });
      // Keep last 300 authentic user events
      if (stored.length > 300) stored.splice(0, stored.length - 300);
      localStorage.setItem('hireco_real_telemetry', JSON.stringify(stored));
    } catch (_) {}

    // 2. Transmit to server
    const url = '/api/telemetry/event';
    const blob = new Blob([JSON.stringify(payload)], { type: 'application/json' });

    if (navigator.sendBeacon) {
      navigator.sendBeacon(url, blob);
    } else {
      fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        keepalive: true
      }).catch(() => {});
    }
  }

  // Track initial page view
  sendEvent('page_view', {
    referrer: document.referrer || '',
    title: document.title,
    screen: `${window.innerWidth}x${window.innerHeight}`
  });

  // Track outbound apply button clicks (CTR tracking)
  document.addEventListener('click', function(e) {
    const target = e.target.closest('a, button');
    if (!target) return;

    // Detect apply link / button
    const isApply = target.classList.contains('apply-btn') || 
                    target.textContent.toLowerCase().includes('apply now') ||
                    target.textContent.toLowerCase().includes('apply');

    if (isApply) {
      const jobCard = target.closest('[data-job-id]') || target.closest('.job-card');
      const jobId = jobCard ? (jobCard.getAttribute('data-job-id') || '') : '';
      const jobTitle = jobCard ? (jobCard.querySelector('h3, .job-title')?.textContent?.trim() || '') : '';
      const company = jobCard ? (jobCard.querySelector('.company-name, .company')?.textContent?.trim() || '') : '';

      sendEvent('job_apply_click', {
        job_id: jobId,
        job_title: jobTitle,
        company: company,
        href: target.href || ''
      });
    }

    // Detect save / bookmark
    const isSave = target.closest('.save-btn') || target.closest('[data-action="save"]');
    if (isSave) {
      sendEvent('job_saved', {
        timestamp: Date.now()
      });
    }
  }, true);

  // Debounced search query tracker
  let searchTimer = null;
  window.HirecoTelemetry = {
    trackSearch: function(query, location = '', resultsCount = 0) {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        if (!query && !location) return;
        const qTrim = (query || '').trim();
        const locTrim = (location || '').trim();
        sendEvent('search_query', {
          query: qTrim,
          location: locTrim,
          results_count: resultsCount,
          is_zero_result: resultsCount === 0
        });

        // Store authentic search query for Admin Search Insights
        try {
          const queries = JSON.parse(localStorage.getItem('hireco_search_queries') || '[]');
          queries.unshift({
            query: qTrim,
            location: locTrim,
            results_count: resultsCount,
            timestamp: Date.now()
          });
          if (queries.length > 200) queries.pop();
          localStorage.setItem('hireco_search_queries', JSON.stringify(queries));
        } catch (_) {}
      }, 700);
    },
    trackEvent: function(type, data) {
      sendEvent(type, data);
    }
  };
  };
})();
