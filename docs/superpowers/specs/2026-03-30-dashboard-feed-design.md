# Dashboard Feed Design

**Date:** 2026-03-30
**Status:** Approved

---

## Overview

Redesign the dashboard Overview page to show:
1. **Live social embeds** (top) — Facebook Page Plugin + X Timeline widget, side by side
2. **Upcoming queue** (below) — compact list of pending/scheduled posts from Firestore with countdown timers

The existing stats row (FB, X, Sent, Pending, Failed) remains at the top, above both sections. The current "Scheduled Posts" table on the dashboard is removed — it's redundant with the queue section.

---

## Section 1: Live Embeds

Two iframes side by side, full width, inside a card with the `// Live Feed` header.

**Facebook:**
- Uses the [Facebook Page Plugin](https://developers.facebook.com/docs/plugins/page-plugin)
- Page URL: `https://www.facebook.com/people/Clockworks-MN/61580475420690/`
- Embed via `<iframe src="https://www.facebook.com/plugins/page.php?href=...&tabs=timeline&width=500&height=500&small_header=true&adapt_container_width=true&hide_cover=false&show_facepile=false">`
- No SDK required — iframe-only approach

**X:**
- Uses [X Embedded Timeline](https://developer.x.com/en/docs/twitter-for-websites/timelines/overview)
- Profile: `https://x.com/ClockworksMN`
- Embed via `<a class="twitter-timeline" data-theme="dark" href="https://x.com/ClockworksMN">` + `widgets.js` script
- Dark theme matches the app

Both panels have a platform-colored header (FB blue / X white) with the real logo images (`facebook-logo.png`, `x-logo.png`). Height fixed at ~500px with scrolling inside the embed.

---

## Section 2: Upcoming Queue

Compact list of posts with `status === "pending"`, ordered by `scheduled_at` ascending. Shows next 10 posts maximum.

Each row contains:
- Platform badge with logo (FB / X)
- Post text preview (truncated, single line)
- Scheduled date/time (CT)
- Countdown timer (e.g. "2d 4h")

Data comes from the existing Firestore `onSnapshot` listener in `posts.js` — no new data fetching needed. A new `renderQueue(containerId, posts)` function is added to `posts.js` that filters and renders the queue rows.

If no pending posts, show a `no-posts` empty state.

---

## Files Changed

| File | Change |
|---|---|
| `public/index.html` | Replace `#dashboard-posts-container` with two new containers: `#dashboard-feed-container` and `#dashboard-queue-container` |
| `public/js/posts.js` | Add `renderQueue()` function; call it from the `onSnapshot` listener; remove dashboard table render call |
| `public/js/app.js` | Call `initFeed()` on boot |
| `public/js/feed.js` | New file — renders the live embeds section |

---

## Notes

- Facebook Page Plugin iframe may render with a white background inside the embed — this is a Facebook constraint and cannot be overridden with CSS. The surrounding card will remain dark-themed.
- X dark theme embed blends naturally with the app.
- The `widgets.js` script for X must only be loaded once; `feed.js` handles this.
- No changes to `scheduler.py` or Firestore data model.
