# Hireco One-Click Save (browser extension)

Save whatever job page you have open into your Hireco board with one click.

## Load it (Chrome/Edge)

1. Open `chrome://extensions` (or `edge://extensions`)
2. Enable **Developer mode** (top right)
3. Click **Load unpacked** and pick this `extension/` folder
4. Pin the Hireco icon to your toolbar

## Use it

1. Open any job posting (Amazon, Greenhouse board, LinkedIn view, company careers site…)
2. Click the Hireco icon
3. Fix anything it guessed wrong (title/company/location/mode), then **Save to Hireco**

The job lands in your **saved jobs** board, which on a persistent install is stored in
`hireco.db` (see `HIRECO_DB_PATH`) and survives server restarts.

## Configuration

Bottom of the popup: the Hireco base URL. Defaults to `http://127.0.0.1:8000`.
If you serve Hireco elsewhere, set the URL there — and make sure the
`host_permissions` in `manifest.json` include that origin (only `127.0.0.1:8000`
and `localhost:8000` are granted by default).
