# Dashboard Feed Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a live social embeds section (Facebook Page Plugin + X Timeline) and an upcoming queue to the dashboard, replacing the current all-posts table.

**Architecture:** Create a new `feed.js` module that renders the two embed iframes. Add a `renderQueue()` function to `posts.js` for the upcoming pending posts. Wire both into the dashboard via `index.html` container divs and `app.js` boot call.

**Tech Stack:** Vanilla JS ES modules, Firebase Firestore (existing), Facebook Page Plugin iframe, X Embedded Timeline (widgets.js)

---

## File Map

| File | Action | What changes |
|---|---|---|
| `public/index.html` | Modify | Replace `#dashboard-posts-container` with `#dashboard-feed-container` + `#dashboard-queue-container` |
| `public/js/feed.js` | Create | Renders the live embeds card (FB + X iframes side by side) |
| `public/js/posts.js` | Modify | Add `renderQueue()`, update `onSnapshot` to call it, remove dashboard table call |
| `public/js/app.js` | Modify | Import and call `initFeed()` in `bootApp()` |

---

### Task 1: Update index.html dashboard containers

**Files:**
- Modify: `public/index.html:310-321`

- [ ] **Step 1: Replace the dashboard section containers**

Find this block in `public/index.html` (around line 310):

```html
      <!-- Dashboard -->
      <div class="page-section active" id="page-dashboard">
        <div class="page-title">Overview</div>
        <div class="breadcrumb">clockworks / social / dashboard</div>
        <div class="stats">
          <div class="stat fb" ><div class="val" id="stat-fb">—</div><div class="lbl">Facebook</div></div>
          <div class="stat xp" ><div class="val" id="stat-x">—</div><div class="lbl">X Posts</div></div>
          <div class="stat sent"><div class="val" id="stat-sent">—</div><div class="lbl">Sent</div></div>
          <div class="stat pend"><div class="val" id="stat-pend">—</div><div class="lbl">Pending</div></div>
          <div class="stat fail"><div class="val" id="stat-fail">—</div><div class="lbl">Failed</div></div>
        </div>
        <div id="dashboard-posts-container"></div>
      </div>
```

Replace with:

```html
      <!-- Dashboard -->
      <div class="page-section active" id="page-dashboard">
        <div class="page-title">Overview</div>
        <div class="breadcrumb">clockworks / social / dashboard</div>
        <div class="stats">
          <div class="stat fb" ><div class="val" id="stat-fb">—</div><div class="lbl">Facebook</div></div>
          <div class="stat xp" ><div class="val" id="stat-x">—</div><div class="lbl">X Posts</div></div>
          <div class="stat sent"><div class="val" id="stat-sent">—</div><div class="lbl">Sent</div></div>
          <div class="stat pend"><div class="val" id="stat-pend">—</div><div class="lbl">Pending</div></div>
          <div class="stat fail"><div class="val" id="stat-fail">—</div><div class="lbl">Failed</div></div>
        </div>
        <div id="dashboard-feed-container"></div>
        <div id="dashboard-queue-container"></div>
      </div>
```

- [ ] **Step 2: Verify the file saved correctly**

```bash
grep -n "dashboard-feed-container\|dashboard-queue-container\|dashboard-posts-container" ~/Clockworks/social/public/index.html
```

Expected output:
```
NNN:        <div id="dashboard-feed-container"></div>
NNN:        <div id="dashboard-queue-container"></div>
```
`dashboard-posts-container` should NOT appear.

---

### Task 2: Create feed.js — live social embeds

**Files:**
- Create: `public/js/feed.js`

- [ ] **Step 1: Create the file**

```javascript
// feed.js — renders live social embeds (Facebook Page Plugin + X Timeline)

const FB_PAGE_URL = "https://www.facebook.com/people/Clockworks-MN/61580475420690/";
const X_HANDLE    = "ClockworksMN";

export function initFeed() {
  const el = document.getElementById("dashboard-feed-container");
  if (!el) return;

  el.innerHTML = `
    <div class="card" style="margin-bottom:16px">
      <div class="card-title">// Live Feed</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px">

        <!-- Facebook Page Plugin -->
        <div style="background:var(--bg);border:1px solid rgba(74,158,255,.2);border-radius:8px;overflow:hidden">
          <div style="display:flex;align-items:center;gap:8px;padding:10px 14px;border-bottom:1px solid rgba(74,158,255,.15);background:rgba(74,158,255,.07)">
            <img src="facebook-logo.png" style="width:14px;height:14px;object-fit:contain">
            <span style="font-family:'JetBrains Mono',monospace;font-size:11px;font-weight:700;color:var(--fb);letter-spacing:.06em">FACEBOOK</span>
          </div>
          <div style="display:flex;justify-content:center;padding:8px 0">
            <iframe
              src="https://www.facebook.com/plugins/page.php?href=${encodeURIComponent(FB_PAGE_URL)}&tabs=timeline&width=380&height=500&small_header=true&adapt_container_width=true&hide_cover=false&show_facepile=false&appId"
              width="380"
              height="500"
              style="border:none;overflow:hidden;display:block"
              scrolling="no"
              frameborder="0"
              allowfullscreen="true"
              allow="autoplay; clipboard-write; encrypted-media; picture-in-picture; web-share">
            </iframe>
          </div>
        </div>

        <!-- X Timeline -->
        <div style="background:var(--bg);border:1px solid rgba(231,233,234,.12);border-radius:8px;overflow:hidden">
          <div style="display:flex;align-items:center;gap:8px;padding:10px 14px;border-bottom:1px solid rgba(231,233,234,.08);background:rgba(231,233,234,.04)">
            <img src="x-logo.png" style="width:14px;height:14px;object-fit:contain;filter:invert(1)">
            <span style="font-family:'JetBrains Mono',monospace;font-size:11px;font-weight:700;color:var(--x);letter-spacing:.06em">X</span>
          </div>
          <div style="padding:0;overflow:hidden;height:516px">
            <a class="twitter-timeline"
               data-theme="dark"
               data-chrome="noheader nofooter noborders transparent"
               data-height="516"
               href="https://x.com/${X_HANDLE}">
            </a>
          </div>
        </div>

      </div>
    </div>`;

  // Load X widgets script once
  if (!document.getElementById("x-widgets-script")) {
    const s = document.createElement("script");
    s.id  = "x-widgets-script";
    s.src = "https://platform.twitter.com/widgets.js";
    s.async = true;
    document.body.appendChild(s);
  } else if (window.twttr?.widgets) {
    window.twttr.widgets.load();
  }
}
```

- [ ] **Step 2: Verify file exists**

```bash
ls -la ~/Clockworks/social/public/js/feed.js
```

Expected: file listed with non-zero size.

---

### Task 3: Add renderQueue() to posts.js

**Files:**
- Modify: `public/js/posts.js`

- [ ] **Step 1: Add renderQueue function after the renderTable function (after line 163)**

Insert this function after the closing `}` of `renderTable` (after line 163):

```javascript
// ── Render upcoming queue ─────────────────────────────────────────────────────
function renderQueue(containerId, posts) {
  const el = document.getElementById(containerId);
  if (!el) return;

  const pending = posts
    .filter(p => p.status === "pending")
    .slice(0, 10);

  if (!pending.length) {
    el.innerHTML = `
      <div class="card" style="margin-bottom:16px">
        <div class="card-title">// Upcoming Queue</div>
        <div class="no-posts">No posts scheduled.</div>
      </div>`;
    return;
  }

  const rows = pending.map(({ id, ...p }) => {
    const cdId  = `qcd-${id}`;
    const secs  = secondsUntil(p.scheduled_at);
    const cdTxt = secs !== null && secs > 0 ? fmtCountdown(secs) : "due now";
    const isFb  = p.platform === "facebook";

    requestAnimationFrame(() => {
      const cdEl = document.getElementById(cdId);
      if (cdEl && secs !== null && secs > 0) cdRegistry.set(`q-${id}`, { el: cdEl, ts: p.scheduled_at });
    });

    return `
      <div style="display:flex;align-items:center;gap:12px;padding:9px 12px;background:var(--bg);border:1px solid var(--border);border-radius:6px;font-size:12px">
        <span class="badge ${p.platform}" style="white-space:nowrap;flex-shrink:0">
          ${isFb
            ? `<img src="facebook-logo.png" style="width:10px;height:10px;object-fit:contain;vertical-align:middle;margin-right:3px"> FB`
            : `<img src="x-logo.png" style="width:10px;height:10px;object-fit:contain;vertical-align:middle;margin-right:3px;filter:invert(1)"> X`}
        </span>
        <div style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text)">${escHtml(p.text || "")}</div>
        <span style="font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--muted);white-space:nowrap;flex-shrink:0">${fmt12h(p.scheduled_at)}</span>
        <span id="${cdId}" style="font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--yellow);white-space:nowrap;flex-shrink:0;min-width:48px;text-align:right">${cdTxt}</span>
      </div>`;
  }).join("");

  el.innerHTML = `
    <div class="card" style="margin-bottom:16px">
      <div class="card-title">// Upcoming Queue</div>
      <div style="display:flex;flex-direction:column;gap:8px">${rows}</div>
    </div>`;
}
```

- [ ] **Step 2: Update the onSnapshot callback to call renderQueue instead of the dashboard table**

Find this block near line 277:

```javascript
  onSnapshot(q, (snap) => {
    cdRegistry.clear();
    const posts = snap.docs.map(d => ({ id: d.id, ...d.data() }));
    updateStats(posts);
    renderTable("dashboard-posts-container", posts, null);
    renderTable("fb-list-container",         posts, "facebook");
    renderTable("x-list-container",          posts, "x");
  }, err => console.warn("posts listener error:", err));
```

Replace with:

```javascript
  onSnapshot(q, (snap) => {
    cdRegistry.clear();
    const posts = snap.docs.map(d => ({ id: d.id, ...d.data() }));
    updateStats(posts);
    renderQueue("dashboard-queue-container", posts);
    renderTable("fb-list-container",         posts, "facebook");
    renderTable("x-list-container",          posts, "x");
  }, err => console.warn("posts listener error:", err));
```

- [ ] **Step 3: Verify the changes**

```bash
grep -n "dashboard-posts-container\|dashboard-queue-container\|renderQueue" ~/Clockworks/social/public/js/posts.js
```

Expected:
```
NNN:function renderQueue(containerId, posts) {
NNN:    renderQueue("dashboard-queue-container", posts);
```
`dashboard-posts-container` should NOT appear.

---

### Task 4: Wire feed.js into app.js

**Files:**
- Modify: `public/js/app.js:1-7, 80-87`

- [ ] **Step 1: Add the import and call**

At the top of `public/js/app.js`, add the import:

```javascript
// app.js — bootstrap, nav routing, auth wiring
import { onAuth, signIn, signOutUser } from "./auth.js";
import { initPosts } from "./posts.js";
import { initCredentials } from "./credentials.js";
import { initLogs } from "./logs.js";
import { initImport } from "./csv.js";
import { initFeed } from "./feed.js";
```

Then in `bootApp()` (around line 80), add the `initFeed()` call:

```javascript
function bootApp() {
  if (booted) return;
  booted = true;
  initFeed();
  initPosts();
  initCredentials();
  initLogs();
  initImport();
}
```

- [ ] **Step 2: Verify**

```bash
grep -n "initFeed\|feed.js" ~/Clockworks/social/public/js/app.js
```

Expected:
```
NNN:import { initFeed } from "./feed.js";
NNN:  initFeed();
```

---

### Task 5: Deploy and verify

- [ ] **Step 1: Deploy to Firebase Hosting**

```bash
cd ~/Clockworks/social && firebase deploy --only hosting
```

Expected output ends with:
```
✔  hosting[clockwork-social]: release complete
✔  Deploy complete!
Hosting URL: https://clockwork-social.web.app
```

- [ ] **Step 2: Open the app and verify**

Open https://clockwork-social.web.app, sign in, and confirm:
1. Dashboard shows `// Live Feed` card with Facebook and X panels side by side
2. Facebook iframe loads the Clockworks MN page timeline
3. X timeline loads with dark theme for @ClockworksMN
4. `// Upcoming Queue` card appears below with pending posts (or empty state if none scheduled)
5. Stats row still shows correct counts at the top
6. Facebook and X schedule pages still work (forms + tables unaffected)
