#!/usr/bin/env node
/**
 * Build the Tailwind utility layer used by Hireco's Jinja templates.
 *
 * Hireco's own design system lives in app/static/css/style.css. The templates
 * also use Tailwind utility classes for layout/spacing, so we compile only the
 * `utilities` layer (no Preflight/reset) to avoid clashing with the design
 * system. Tailwind's CSS variable defaults are emitted at the top so transform,
 * shadow, ring, and backdrop utilities work correctly.
 *
 * Usage (from the repo root):
 *   npx tailwindcss -c tailwind.config.js -i scripts/tailwind.input.css \
 *     -o app/static/css/tailwind.css --minify
 */
