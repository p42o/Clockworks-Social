# Clockworks Social — System Architecture & Deployment Guide

## Three-Part System (This Is Critical)

```
┌─────────────────────────────────────────────────────────────────┐
│ CLOCKWORKS SOCIAL — THREE INDEPENDENT DEPLOYMENT TARGETS        │
└─────────────────────────────────────────────────────────────────┘

1. FIREBASE HOSTING (Frontend Web UI)
   └─ Serves: https://clockwork-social.web.app
   └─ Contains: ~/Clockworks/social/public/* (HTML, CSS, JS)
   └─ Deploy: firebase deploy --only hosting
   └─ What it is: Static React/Vue-like SPA built with vanilla JS
   └─ Files to change: public/js/*.js, public/index.html, public/css/

2. VPS SCHEDULER (Background Worker)
   └─ Server: 76.13.107.170 (srv1303823)
   └─ User: park
   └─ Path: /home/park/clockworks-social/
   └─ Service: clockworks-social (systemd)
   └─ Deploy: scp files, then sudo systemctl restart clockworks-social
   └─ What it is: Python scheduler.py that publishes posts to Facebook/X
   └─ Files to change: scheduler.py, .env (credentials), requirements.txt

3. FIRESTORE DATABASE (Shared State)
   └─ Project: clockwork-social
   └─ Collections: posts, social_logs, credentials
   └─ Auth: serviceAccountKey.json (in repo root)
   └─ Used by: Both frontend (via Firebase SDK) and VPS scheduler
   └─ Deploy: No deployment needed — database changes are instant
```

---

## Common Mistakes (Don't Repeat Them)

### ❌ Mistake: Editing code, then expecting it to work
**Why it fails:** You're serving from Firebase Hosting, not your local machine or VPS.
**Fix:** After editing `public/*` files, ALWAYS run:
```bash
cd ~/Clockworks/social
firebase deploy --only hosting
```
Then hard-refresh browser (Cmd+Shift+R).

### ❌ Mistake: Pushing changes to VPS, but they're not live
**Why it fails:** You probably edited the frontend code. VPS only runs the scheduler (Python).
**Fix:** If you edited `public/js/*.js` or `public/index.html`, deploy to Firebase, not VPS.

### ❌ Mistake: Changes not showing after hard refresh
**Why it fails:** Firebase might still be serving cached files from CDN.
**Fix:** Wait 30 seconds, then do another hard refresh. Or check DevTools to confirm the file timestamp updated.

### ❌ Mistake: Breaking the scheduler with UI changes
**Why it fails:** It shouldn't happen — but only if you change Firestore schema or field names.
**Fix:** Never change collection names or field names in the `posts` collection. Only edit `public/` folder.

---

## Safe vs Risky Changes (The Golden Rule)

### ✅ Safe Changes (Won't Break Scheduler)
- **Everything in `public/js/*.js`** — UI logic, forms, displays
- **Everything in `public/index.html`** — HTML, structure, styling
- **CSS changes** — colors, fonts, layout
- **Dashboard rendering** — how posts appear
- **Activity log formatting** — timestamps, colors
- **Import/export UI** — forms, buttons, previews

**Why?** The scheduler reads from Firestore. Your UI is completely independent. You can redesign the entire dashboard and the scheduler keeps publishing posts.

### ❌ Risky Changes (Can Break Scheduler)
- **Firestore collection names** — Don't rename `posts`, `social_logs`, `credentials`
- **Field names in `posts` collection:**
  - Don't change `platform`, `text`, `scheduled_at`, `status`, `thread`, `link`, `created_at`
  - The scheduler expects these exact names
- **Database schema** — Don't add required fields the scheduler won't provide
- **scheduler.py** — Changes need careful testing on VPS
- **Date/time storage format** — Keep using Firestore Timestamps
- **Authentication logic** — Only change if you understand Firebase rules

**Why?** The scheduler (running on VPS) polls Firestore every 60 seconds, looking for:
- Collection: `posts`
- Fields: `platform`, `text`, `scheduled_at`, `status`
- If you change these, the scheduler crashes or can't find posts to publish.

### The Safe Approach
**Only edit files in the `public/` folder.** You literally cannot break the scheduler this way. Deploy with:
```bash
firebase deploy --only hosting
```

---

## File Structure & Responsibility

```
~/Clockworks/social/
├── public/                           ← FIREBASE HOSTING (deploy to web.app)
│   ├── index.html                    ← Main page (all page sections as divs)
│   ├── facebook-logo.png
│   ├── x-logo.png
│   └── js/
│       ├── app.js                    ← Bootstrap, auth, nav routing, initAnalytics()
│       ├── auth.js                   ← Firebase auth (Google Sign-In)
│       ├── feed.js                   ← Live feed cards rendering
│       ├── posts.js                  ← Post CRUD, dashboard cards, timeline
│       ├── logs.js                   ← Activity log listener & formatting
│       ├── csv.js                    ← CSV import parser & preview
│       ├── credentials.js            ← Platform credentials form + test-live endpoint
│       ├── settings.js               ← Backup/restore
│       ├── analytics.js              ← Engagement panel + analytics page + charts
│       └── firebase-init.js          ← Firebase SDK init
│
├── scheduler.py                      ← VPS SCHEDULER (runs on 76.13.107.170)
│                                        Polls Firestore every 60s
│                                        Publishes posts to Facebook/X
│                                        Fetches analytics hourly
│                                        Sends Discord notifications
├── web.py                            ← DEPRECATED local Flask server (not used in prod)
├── .env                              ← Credentials (SECRET - never commit)
├── serviceAccountKey.json            ← Firebase service account (SECRET)
├── firebase.json                     ← Firebase config
├── .firebaserc                       ← Firebase project ID
├── README.md                         ← User-facing docs
└── ClaudeReadme.md                   ← This file (technical reference)
```

---

## Deployment Paths

### Scenario 1: Edit HTML/CSS/JavaScript in `public/`
**Example:** Adding a Clear button, changing colors, fixing UI bugs

**Deploy to:** Firebase Hosting

**Commands:**
```bash
cd ~/Clockworks/social
firebase deploy --only hosting
```

**Verify:** Check https://clockwork-social.web.app (wait 10-30s, hard refresh)

---

### Scenario 2: Edit Python scheduler or credentials handling
**Example:** Changing how often scheduler checks, new social platform support

**Deploy to:** VPS

**Commands:**
```bash
# Upload changed Python files
scp ~/Clockworks/social/scheduler.py park@76.13.107.170:/home/park/clockworks-social/scheduler.py
scp ~/Clockworks/social/.env park@76.13.107.170:/home/park/clockworks-social/.env

# SSH and restart
ssh park@76.13.107.170
sudo systemctl restart clockworks-social
```

**Verify:**
```bash
sudo systemctl status clockworks-social
journalctl -u clockworks-social -n 20 --no-pager -q
```

---

### Scenario 3: Update CSV import parsing
**Example:** Fixing the CSV parser to handle multiline fields

**THIS IS FRONTEND CODE** — Deploy to Firebase, not VPS!

**Commands:**
```bash
cd ~/Clockworks/social
firebase deploy --only hosting
```

---

## Key System Components

### Firebase Authentication
- **File:** `public/js/auth.js`
- **How it works:** Google Sign-In → Firebase Auth → Firestore access
- **Only trusted emails allowed** (check serviceAccountKey.json rules)

### Firestore Collections

#### `posts` — Scheduled posts (CRITICAL — don't rename fields)
| Field | Type | Notes |
|-------|------|-------|
| `platform` | string | `facebook` or `x` |
| `text` | string | Post body |
| `scheduled_at` | Timestamp | When to publish |
| `status` | string | `pending` → `sending` → `sent` / `failed` |
| `thread` | array | X thread tweets (index 0 = first tweet) |
| `link` | string | Facebook first-comment link |
| `created_at` | Timestamp | When post was created in UI |
| `error` | string | Set on failure |
| `post_id` | string | Platform-assigned ID after publishing |
| `post_url` | string | Direct URL to published post |
| `sent_at` | Timestamp | When post was published |

#### `social_logs` — Activity log (written by both scheduler and frontend)
| Field | Type | Notes |
|-------|------|-------|
| `ts` | Timestamp | Server timestamp |
| `level` | string | `success`, `error`, `warning`, `send`, `save`, `info` |
| `icon` | string | Emoji matching level |
| `msg` | string | Human-readable message |

Pruned to 200 entries by the scheduler after each write.

#### `social_credentials/config` — Platform credentials (single document)
All fields stored as plain strings. Read by scheduler on startup and on live changes.
- `fb_page_access_token`, `fb_page_id`
- `x_api_key`, `x_api_secret`, `x_access_token`, `x_access_token_secret`, `x_bearer_token`

#### `social_status/connection` — Live connection status
Written by scheduler after each credential test:
```json
{
  "facebook": { "ok": true, "msg": "Page Name (id=...)", "ts": "3:00 PM CT" },
  "x":        { "ok": true, "msg": "@ClockworksMN",      "ts": "3:00 PM CT" }
}
```

#### `social_status/analytics_refresh` — Manual refresh trigger
Frontend writes `{requested: true}` to trigger an immediate analytics fetch.
Scheduler clears it to `{requested: false}` and runs analytics.

#### `analytics_fb_snapshots` — Hourly Facebook page metrics
One document added per hour by the scheduler:
| Field | Notes |
|-------|-------|
| `page_fans` | Current follower count |
| `page_name` | Page display name |
| `reach_week` | Unique accounts reached this week |
| `engaged_week` | Engaged users this week |
| `fan_adds_week` | New fans this week |
| `views_week` | Page views this week |
| `fetched_at` | Server timestamp |

#### `analytics_x_snapshots` — Hourly X account metrics
| Field | Notes |
|-------|-------|
| `username` | Handle (no @) |
| `followers_count` | Current follower count |
| `following_count` | |
| `tweet_count` | Lifetime tweet count |
| `listed_count` | Times added to lists |
| `fetched_at` | Server timestamp |

#### `analytics_fb_posts` — Per-post Facebook metrics (upserted hourly)
Document ID = Facebook post ID. Fields: `message`, `created_time`, `likes`, `comments`, `shares`, `impressions`, `reach`, `engaged`, `fetched_at`.

#### `analytics_x_tweets` — Per-tweet X metrics (upserted hourly)
Document ID = tweet ID. Fields: `text`, `created_at`, `likes`, `retweets`, `replies`, `quotes`, `bookmarks`, `impressions`, `fetched_at`.
Note: `impressions` is `0` on X free tier; requires Basic ($100/mo) for real data.

---

## Discord Notifications

Two webhooks are hardcoded in `scheduler.py`:

| Constant | Channel | Fires when |
|----------|---------|-----------|
| `DISCORD_ERRORS` | Error channel | Post failed, analytics/heartbeat failure, Firestore query error, unexpected post error, scheduler loop crash |
| `DISCORD_SUCCESS` | Success channel | Post published — includes platform, result ID, and direct link to the post |

All notifications use Discord embedded message format (`embeds` array with `title`, `color`, `fields`, `timestamp`). The helper `discord_post(webhook, title, color, fields, description)` is fire-and-forget — errors are swallowed so it never blocks the scheduler.

Color codes: `0x22C55E` (green = success), `0xEF4444` (red = error), `0xF59E0B` (amber = warning).

---

## Scheduler Analytics & Heartbeat

`run_analytics()` runs **once per hour** (tracked by `_last_analytics_hour`). It:

1. Checks `social_status/analytics_refresh` for a manual trigger from the UI
2. If triggered: clears the flag and resets `_last_analytics_hour` to bypass the hourly gate
3. Calls `fetch_facebook_analytics(creds)` — fetches page metrics + recent post metrics
4. Calls `fetch_x_analytics(creds)` — fetches user metrics + recent tweet metrics
5. Stores results in the four analytics Firestore collections
6. On any failure: sends a Discord embed to `DISCORD_ERRORS` (this IS the hourly heartbeat — no separate heartbeat Discord ping when analytics runs cleanly)

The old `run_heartbeat()` function (once/day at 8am) is still in `scheduler.py` but is no longer called — `run_analytics()` provides hourly coverage.

**Facebook API calls per hour:**
- `GET /{page_id}?fields=fan_count,name` — current followers
- `GET /{page_id}/insights?metric=...&period=week` — weekly engagement
- `GET /{page_id}/published_posts?limit=15` — recent post IDs
- `GET /{post_id}?fields=likes,comments,shares,insights...` × 10 posts

**X API calls per hour:**
- `client.get_me(user_fields=["public_metrics"])` — account stats
- `client.get_users_tweets(user_id, max_results=20, tweet_fields=["public_metrics","created_at"])` — recent tweets

Both are well within rate limits (FB: 200 calls/hr; X: 25 user lookups/15min, 5 timelines/15min).

---

## Engagement Panel (Dashboard)

`#engagement-panel` is a card div in `#page-dashboard`. Content is rendered by `renderEngagementPanel()` in `analytics.js`.

**Event listener pattern:** A single delegated listener on `document` (set up once in `initAnalytics()`) handles the `↺ Refresh` button. It survives `innerHTML` replacements of the panel. Never attach the listener inside a render function.

**Manual refresh flow:**
1. Click `↺ Refresh` → button shows "↺ Fetching…"
2. Writes `{requested: true}` to `social_status/analytics_refresh`
3. Sets up `onSnapshot` on `analytics_fb_snapshots` watching for a document newer than the pre-refresh latest
4. Scheduler picks up the trigger within 60s, runs analytics, writes new snapshot
5. `onSnapshot` fires → `renderEngagementPanel()` → logs success
6. 90s timeout guard: if scheduler doesn't respond, shows warning in Activity Log

**Auto-refresh:** `setInterval(renderEngagementPanel, 3_600_000)` — re-reads Firestore every hour. Does NOT re-trigger a scheduler fetch; just re-reads existing data.

---

## Analytics Page

`#page-analytics` section rendered by `renderAnalyticsPage()` in `analytics.js`, called from the nav click in `app.js`.

**Charts** use `window.Chart` (Chart.js 4.4.4 loaded as a regular `<script>` tag before the module in `index.html`). Chart instances are tracked in `_charts` object and destroyed before redraw.

**Range toggle:** `_analyticsRange` module variable (24 or 168). Controls how many snapshot documents are fetched (`limit(n)`).

**Post performance tables** query `analytics_fb_posts` / `analytics_x_tweets` ordered by `impressions desc limit 15`. Engagement rate = `(likes + comments + shares) / impressions * 100`.

---

## CSV Import Flow (How It Works)

**User Journey:**
1. User navigates to Import CSV page
2. User uploads CSV file (or drags it)
3. JavaScript parser (csv.js) parses the CSV
4. Parser validates each row (date, time, text required)
5. Preview shows valid/invalid rows
6. User selects rows and clicks "Import Selected"
7. Each row calls `addPost()` which adds to Firestore
8. Firestore triggers onSnapshot listener in posts.js
9. Dashboard updates with new posts

**CSV Format Expected:**
```
scheduled_date,scheduled_time,post_text,first_comment,notes
2026-04-01,09:11,"Post text here",https://link.com,optional notes
```

**Column Names (case-insensitive, flexible):**
- Required: `scheduled_date` (YYYY-MM-DD), `scheduled_time` (HH:MM 24h), `post_text`
- Facebook optional: `first_comment` (link)
- X optional: `thread_tweets` (separate with `|` or newlines)

**Parser Location:** `public/js/csv.js` → `parseCSV()` function

---

## Dashboard Pages (SPA Routes)

All routes are client-side SPA — page sections are `div.page-section` elements toggled via `showPage()` in `app.js`.

| Page ID | Nav label | Purpose |
|---------|-----------|---------|
| `dashboard` | 📊 Overview | Stats, engagement panel, live feed cards, scheduled post cards |
| `analytics` | 📈 Analytics | Follower growth charts, reach trends, top post tables |
| `facebook` | Facebook | Post scheduling form + table |
| `x` | X | Post scheduling form + table (supports threads) |
| `credentials` | 🔑 Credentials | Platform API tokens (stored in Firestore; hot-reload without restart) |
| `import` | 📥 Import CSV | Bulk-import posts from spreadsheet |
| `activity` | 📋 Activity Log | Real-time Firestore log listener |
| `settings` | ⚙️ Settings | Backup/restore posts |

**Analytics page** is rendered on-demand via `renderAnalyticsPage()` called from the nav click handler in `app.js`. Charts use Chart.js 4.4.4 (loaded from CDN in `index.html` before the module script).

---

## Real-Time Updates (How Live Updates Work)

**Persistent Firestore onSnapshot Listeners (set up at boot, live for session):**

1. **posts.js → initPosts()** — `posts` collection ordered by `scheduled_at`
   Updates dashboard cards, timeline, stats on every change. Runs countdown timers for pending posts.

2. **logs.js → initLogs()** — `social_logs` last 200 ordered by `ts` desc
   Updates Activity Log in real-time.

3. **credentials.js → initCredentials()** — `social_credentials/config`
   Updates platform connection status pips in the sidebar.

**One-shot onSnapshot (created on demand, unsubscribed after firing):**

4. **analytics.js manual refresh** — `analytics_fb_snapshots` ordered by `fetched_at` desc, limit 1
   Created when user clicks ↺ Refresh. Watches for a snapshot newer than the pre-click latest.
   Unsubscribed immediately after the first new document arrives (or after 90s timeout).
   Pattern: capture `latestTs` before writing trigger → skip initial snapshot fire if same ts → unsubscribe on first newer doc.

---

## Activity Log Format

**Dashboard Activity Log:** `public/index.html` + `public/js/logs.js`

**Display format:** `[Date Time] [Icon] Message`

**Example output:**
```
Mar 31 3:15:23 PM  ✅ Post scheduled — 2026-04-01 09:11 [Facebook]
Mar 31 3:14:12 PM  📤 Sending 🚀 post abc123… → x
Mar 31 3:14:13 PM  ✅ x live — id=2038754226017288433
Mar 31 3:10:05 PM  💾 Credentials updated — reconnecting…
```

**Log Styling by Level:**
- `success` (green ✅)
- `error` (red ❌)
- `warning` (yellow ⚠️)
- `send` (cyan 📤)
- `save` (orange 💾)
- `import` (purple 📥)

---

## Common Tasks & Where to Edit

| Task | Files to Edit | Deploy To |
|------|---------------|-----------|
| Add UI button/element | `public/index.html` | Firebase |
| Fix CSS styling | `public/index.html` (style tag) | Firebase |
| Change how posts display | `public/js/posts.js` | Firebase |
| Fix CSV parsing logic | `public/js/csv.js` | Firebase |
| Change countdown timer format | `public/js/posts.js` | Firebase |
| Update scheduler frequency | `scheduler.py` | VPS |
| Add new social platform | `scheduler.py` | VPS |
| Change log format | `public/js/logs.js` | Firebase |
| Fix auth issues | `public/js/auth.js` | Firebase |
| Change engagement panel layout | `public/js/analytics.js` | Firebase |
| Add analytics chart | `public/js/analytics.js` | Firebase |
| Change analytics fetch logic | `scheduler.py` | VPS |
| Change Discord notifications | `scheduler.py` | VPS |
| Add new analytics Firestore field | `scheduler.py` (write) + `analytics.js` (read) | Both |

---

## Backup & Recovery (Prevention is Better Than Cure)

**Settings Page:** `⚙️ Settings` in sidebar

### Download Backup
- **Location:** Settings → Download Backup
- **What it does:** Exports all scheduled posts to a JSON file
- **Filename format:** `clockworks-backup-YYYY-MM-DD.json`
- **Contains:** All posts (pending, sent, failed) with full metadata
- **Use case:** Regular backups before making risky changes, or disaster recovery

### Restore from Backup
- **Location:** Settings → Restore from Backup
- **How it works:**
  1. Upload a previously downloaded backup JSON file
  2. Preview shows how many posts will be restored (Facebook + X)
  3. Click "Restore Posts" to import
  4. Existing posts with same ID are skipped (won't duplicate)
- **Safety:** Non-destructive — won't delete current posts
- **Use case:** Recovering from accidental deletion or data loss

**Recommended Workflow:**
1. Before making schema changes or major updates: Download backup
2. Make your changes
3. If something breaks: Restore from backup

---

## Troubleshooting Checklist

**Changes not showing up?**
- [ ] Did you deploy to the correct target? (Firebase for UI, VPS for scheduler)
- [ ] Did you hard-refresh the browser? (Cmd+Shift+R on Mac)
- [ ] Did you wait 30 seconds for Firebase CDN to update?
- [ ] Check browser console (Cmd+Option+I) for JavaScript errors
- [ ] Check `https://clockwork-social.web.app` — is it serving the latest files?

**CSV import failing?**
- [ ] Check the validation error message in the preview
- [ ] Verify CSV columns are named correctly (case-insensitive: `scheduled_date`, `scheduled_time`, `post_text`)
- [ ] Check if `post_text` has newlines (should be in quotes: `"text\nwith\nnewlines"`)
- [ ] Open browser console for parsing errors

**Posts not publishing?**
- [ ] Check VPS scheduler status: `sudo systemctl status clockworks-social`
- [ ] Check VPS logs: `journalctl -u clockworks-social -n 50 --no-pager -q`
- [ ] Verify Facebook/X credentials are configured (Credentials page)
- [ ] Check Firestore console for posts with `status: "failed"`

**Activity log not updating?**
- [ ] Firestore `social_logs` collection has documents? (Check Firebase console)
- [ ] Browser console showing any errors?
- [ ] Try refreshing the page (Firestore listener should reconnect)

---

## Key URLs & Credentials

| Item | Location |
|------|----------|
| **Web UI** | https://clockwork-social.web.app |
| **Firebase Console** | https://console.firebase.google.com/project/clockwork-social |
| **Firestore Database** | Firebase Console → Firestore → clockwork-social project |
| **VPS SSH** | `ssh park@76.13.107.170` |
| **VPS Service** | `/etc/systemd/system/clockworks-social.service` |
| **VPS App Dir** | `/home/park/clockworks-social/` |
| **Service Account Key** | `~/Clockworks/social/serviceAccountKey.json` (LOCAL ONLY) |

---

## Next Steps When You Pick This Up Again

1. **Identify what changed:** UI or scheduler?
2. **Edit the code** in the appropriate files
3. **Deploy to the right target:**
   - UI changes → `firebase deploy --only hosting`
   - Scheduler changes → `scp` to VPS + `sudo systemctl restart`
4. **Verify deployment:**
   - Firebase: Hard refresh, check https://clockwork-social.web.app
   - VPS: `sudo systemctl status clockworks-social`, check logs
5. **Test in browser:** Use DevTools (F12) to debug any issues
