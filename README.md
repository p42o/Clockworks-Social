# Clockworks Social

Social media post scheduler for Facebook and X (Twitter). Manage posts through a Firebase-hosted dashboard — posts are stored in Firestore and published automatically by a background scheduler running 24/7 on a VPS.

---

## Architecture

```
Firebase Hosting (UI)  →  Firestore  ←  VPS scheduler (scheduler.py)
clockwork-social.web.app   (cloud)       publishes posts on schedule
                                         fetches analytics hourly
```

- **Firebase Hosting** — serves the dashboard at `https://clockwork-social.web.app`
- **scheduler.py** — headless background worker on the VPS. Checks Firestore every 60s and:
  - Publishes due posts to Facebook/X
  - Fetches engagement analytics from both platforms hourly
  - Sends Discord notifications on post success/failure and errors
- **Firestore** — shared state between the UI and scheduler. No direct connection needed.

---

## Dashboard Pages

| Page | Purpose |
|------|---------|
| **Overview** | Stats, engagement panel, live feed cards, scheduled post cards |
| **Analytics** | Follower growth charts, reach/engagement trends, top post tables |
| **Facebook** | Schedule Facebook posts |
| **X** | Schedule X posts (supports threads) |
| **Credentials** | Configure platform API tokens (stored in Firestore, hot-reload) |
| **Import CSV** | Bulk-import posts from a spreadsheet |
| **Activity Log** | Real-time log of all scheduler events |
| **Settings** | Backup/restore posts |

---

## Discord Notifications

The scheduler sends notifications to two Discord channels:

| Webhook | When |
|---------|------|
| **Error channel** | Post failed, analytics/heartbeat failure, scheduler crash, Firestore errors |
| **Success channel** | Post published successfully (includes direct link to the post) |

Notifications are embedded Discord messages with platform, status, and error details.

---

## Engagement & Analytics

The scheduler fetches metrics from both platforms **once per hour** (this also serves as the hourly heartbeat). Data is stored in Firestore and displayed in the dashboard.

**Dashboard Overview panel shows:**
- Follower count + delta vs previous hour
- Facebook: weekly reach, engaged users, new fans, engagement rate
- X: following count, total tweet count, listed count

**Analytics page shows:**
- Follower growth chart (FB + X, 24h or 7d)
- Facebook weekly reach + engagement trend
- X follower trend
- Top posts by impressions (with likes, comments/RTs, engagement rate)

**Manual refresh:** Click ↺ on the engagement panel. This writes a trigger to Firestore, the scheduler picks it up within 60s and runs an immediate fetch, then the UI updates automatically. The action is logged to the Activity Log.

**X impressions note:** `impression_count` is `0` on the X free API tier. Upgrade to X Basic ($100/mo) to get real impression data — no code changes required.

---

## Server Details

| | |
|---|---|
| **Host** | `76.13.107.170` (hostname: `srv1303823`) |
| **User** | `park` |
| **App directory** | `/home/park/clockworks-social/` |
| **Service name** | `clockworks-social` |

```bash
ssh park@76.13.107.170
```

---

## Managing the VPS Service

```bash
# Check status
sudo systemctl status clockworks-social

# Start / stop / restart
sudo systemctl restart clockworks-social

# View live logs
journalctl -u clockworks-social -f -q

# View last 50 log lines
journalctl -u clockworks-social -n 50 --no-pager -q
```

---

## Deploying Updates

### Frontend (HTML/CSS/JS changes)
```bash
cd "/Users/parkerswanson/Clockworks social"
firebase deploy --only hosting
```

### Scheduler (Python changes)
```bash
scp "/Users/parkerswanson/Clockworks social/scheduler.py" park@76.13.107.170:/home/park/clockworks-social/scheduler.py
ssh park@76.13.107.170 "sudo systemctl restart clockworks-social"
```

---

## Troubleshooting

**Posts not publishing**
```bash
journalctl -u clockworks-social -n 50 --no-pager -q
```
Also check the Credentials page — connection status shows live.

**Analytics / engagement panel empty**
- Panel populates on the scheduler's next hourly run, or click ↺ Refresh (waits up to 60s)
- If it stays empty, check the Activity Log for analytics error messages
- Verify credentials are valid on the Credentials page

**Engagement refresh timed out**
- Scheduler is likely not running: `sudo systemctl status clockworks-social`

**Firestore index error (400)**
- A composite index is missing. The VPS log contains a Firebase Console URL — open it to auto-create. Takes 1-2 min, then restart service.

**Facebook credential warnings**
- Your Page Access Token may have expired (they expire periodically). Re-enter on Credentials page.

---

## Firestore Collections

| Collection | Written by | Purpose |
|-----------|-----------|---------|
| `posts` | UI | Scheduled posts |
| `social_logs` | Scheduler + UI | Activity log entries |
| `social_credentials/config` | UI | Platform API credentials |
| `social_status/connection` | Scheduler | Live connection status |
| `social_status/analytics_refresh` | UI | Manual analytics refresh trigger |
| `analytics_fb_snapshots` | Scheduler | Hourly Facebook page metrics |
| `analytics_x_snapshots` | Scheduler | Hourly X account metrics |
| `analytics_fb_posts` | Scheduler | Per-post Facebook engagement |
| `analytics_x_tweets` | Scheduler | Per-tweet X engagement |

---

## Build Details

| | |
|---|---|
| **Frontend** | Vanilla JS ES modules, Firebase SDK 10.12.2, Chart.js 4.4.4 |
| **Scheduler** | Python 3.12, Tweepy, firebase-admin, requests |
| **Database** | Firebase Firestore — project: `clockwork-social` |
| **Hosting** | Firebase Hosting — `https://clockwork-social.web.app` |
| **VPS OS** | Ubuntu 24.04, systemd |
| **Social APIs** | Facebook Graph API v19.0, X API v2 |
