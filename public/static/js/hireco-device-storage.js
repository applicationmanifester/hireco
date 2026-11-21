/**
 * Hireco Device Storage Engine (Client-Side IndexedDB & Local Media Optimization)
 *
 * Keeps heavy files (resumes, media attachments, images, exported archives)
 * stored directly on the user's device rather than pushing raw heavy blobs
 * to cloud storage.
 *
 * Capabilities:
 *   1. IndexedDB Persistent Device Vault: Stores binary blobs (PDF, DOCX, images) on device.
 *   2. Client-Side Image Compression: Compresses 5MB photos down to ~80KB WebP on device.
 *   3. Ephemeral Object URL Generator: Generates instant blob: URLs for zero-bandwidth previews.
 *   4. Quota Estimator: Reports device storage usage.
 */
(function (window) {
  'use strict';

  const DB_NAME = 'HirecoDeviceVault';
  const DB_VERSION = 1;
  const STORE_FILES = 'device_files';
  const STORE_RESUMES = 'device_resumes';

  let _dbPromise = null;

  function openDeviceDB() {
    if (_dbPromise) return _dbPromise;

    _dbPromise = new Promise((resolve, reject) => {
      if (!window.indexedDB) {
        console.warn('[HirecoDeviceStorage] IndexedDB not available on this device');
        resolve(null);
        return;
      }

      const request = window.indexedDB.open(DB_NAME, DB_VERSION);

      request.onupgradeneeded = (e) => {
        const db = e.target.result;
        if (!db.objectStoreNames.contains(STORE_FILES)) {
          db.createObjectStore(STORE_FILES, { keyPath: 'id' });
        }
        if (!db.objectStoreNames.contains(STORE_RESUMES)) {
          db.createObjectStore(STORE_RESUMES, { keyPath: 'id' });
        }
      };

      request.onsuccess = (e) => resolve(e.target.result);
      request.onerror = (e) => {
        console.error('[HirecoDeviceStorage] IndexedDB open error:', e);
        resolve(null);
      };
    });

    return _dbPromise;
  }

  const HirecoDeviceStorage = {
    /**
     * Store a heavy binary file directly in browser device storage.
     * @param {string} id - Unique identifier (e.g. 'resume_primary' or attachment UUID)
     * @param {Blob|File} fileOrBlob - The heavy binary file
     * @param {Object} metadata - Optional meta (filename, size, type, tags)
     * @param {string} storeName - 'device_files' or 'device_resumes'
     */
    async saveFile(id, fileOrBlob, metadata = {}, storeName = STORE_FILES) {
      const db = await openDeviceDB();
      if (!db) return false;

      return new Promise((resolve, reject) => {
        try {
          const tx = db.transaction(storeName, 'readwrite');
          const store = tx.objectStore(storeName);
          const record = {
            id: id,
            blob: fileOrBlob,
            name: metadata.name || fileOrBlob.name || 'unnamed_file',
            type: metadata.type || fileOrBlob.type || 'application/octet-stream',
            size: fileOrBlob.size || 0,
            updatedAt: new Date().toISOString(),
            meta: metadata,
          };
          const req = store.put(record);
          req.onsuccess = () => resolve(true);
          req.onerror = (e) => {
            console.error('[HirecoDeviceStorage] saveFile error:', e);
            resolve(false);
          };
        } catch (err) {
          console.error('[HirecoDeviceStorage] transaction error:', err);
          resolve(false);
        }
      });
    },

    /**
     * Retrieve a heavy file from browser device storage.
     * Returns { record, objectUrl } where objectUrl is a temporary local blob: URL.
     */
    async getFile(id, storeName = STORE_FILES) {
      const db = await openDeviceDB();
      if (!db) return null;

      return new Promise((resolve) => {
        try {
          const tx = db.transaction(storeName, 'readonly');
          const store = tx.objectStore(storeName);
          const req = store.get(id);
          req.onsuccess = (e) => {
            const record = e.target.result;
            if (record && record.blob) {
              const url = URL.createObjectURL(record.blob);
              resolve({ ...record, objectUrl: url });
            } else {
              resolve(null);
            }
          };
          req.onerror = () => resolve(null);
        } catch (err) {
          console.error('[HirecoDeviceStorage] getFile error:', err);
          resolve(null);
        }
      });
    },

    /**
     * Delete a file from device storage.
     */
    async deleteFile(id, storeName = STORE_FILES) {
      const db = await openDeviceDB();
      if (!db) return false;

      return new Promise((resolve) => {
        try {
          const tx = db.transaction(storeName, 'readwrite');
          const store = tx.objectStore(storeName);
          const req = store.delete(id);
          req.onsuccess = () => resolve(true);
          req.onerror = () => resolve(false);
        } catch (err) {
          resolve(false);
        }
      });
    },

    /**
     * Save the user's primary resume to local device storage.
     */
    async saveLocalResume(file, parsedMetadata = {}) {
      return this.saveFile('primary_resume', file, {
        name: file.name,
        type: file.type,
        skills: parsedMetadata.skills || [],
        role: parsedMetadata.suggested_role || '',
      }, STORE_RESUMES);
    },

    /**
     * Get the user's locally cached resume from device storage.
     */
    async getLocalResume() {
      return this.getFile('primary_resume', STORE_RESUMES);
    },

    /**
     * Client-Side Image Compressor
     * Takes an image File (e.g. 5MB JPEG/PNG) and resizes/re-encodes it on device
     * into a lightweight WebP/JPEG blob (~80KB - 150KB), slashing cloud storage load by ~95%.
     */
    async compressImage(file, options = {}) {
      const maxWidth = options.maxWidth || 1280;
      const maxHeight = options.maxHeight || 1280;
      const quality = options.quality !== undefined ? options.quality : 0.8;
      const outputType = options.mimeType || 'image/webp';

      if (!file || !file.type.startsWith('image/')) {
        return file; // Pass through non-images
      }

      return new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = (e) => {
          const img = new Image();
          img.onload = () => {
            let width = img.width;
            let height = img.height;

            if (width > maxWidth || height > maxHeight) {
              const ratio = Math.min(maxWidth / width, maxHeight / height);
              width = Math.round(width * ratio);
              height = Math.round(height * ratio);
            }

            const canvas = document.createElement('canvas');
            canvas.width = width;
            canvas.height = height;

            const ctx = canvas.getContext('2d');
            ctx.drawImage(img, 0, 0, width, height);

            canvas.toBlob(
              (blob) => {
                if (blob && blob.size < file.size) {
                  // Successfully compressed
                  const compressedFile = new File([blob], file.name.replace(/\.[^.]+$/, '.webp'), {
                    type: outputType,
                    lastModified: Date.now(),
                  });
                  console.info(`[HirecoDeviceStorage] Compressed image on device: ${(file.size / 1024).toFixed(1)} KB -> ${(compressedFile.size / 1024).toFixed(1)} KB`);
                  resolve(compressedFile);
                } else {
                  // Fall back to original if compression didn't save size
                  resolve(file);
                }
              },
              outputType,
              quality
            );
          };
          img.onerror = () => resolve(file);
          img.src = e.target.result;
        };
        reader.onerror = () => resolve(file);
        reader.readAsDataURL(file);
      });
    },

    /**
     * Check device storage quota estimate.
     */
    async getDeviceQuota() {
      if (navigator.storage && navigator.storage.estimate) {
        const est = await navigator.storage.estimate();
        return {
          usageBytes: est.usage || 0,
          quotaBytes: est.quota || 0,
          usageMB: Math.round((est.usage || 0) / (1024 * 1024)),
          quotaMB: Math.round((est.quota || 0) / (1024 * 1024)),
          percentUsed: est.quota ? ((est.usage / est.quota) * 100).toFixed(2) : 0,
        };
      }
      return null;
    },
  };

  window.HirecoDeviceStorage = HirecoDeviceStorage;
})(window);
