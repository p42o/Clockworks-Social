#!/usr/bin/env python3
"""
Clockworks Social Scheduler
Headless VPS process — reads Firestore every 60s, fires due posts to Facebook and X.

Start:  sudo systemctl start clockworks-social
Logs:   journalctl -u clockworks-social -f
"""

import os
import sys
import time
import threading
import logging
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import firebase_admin
from firebase_admin import credentials, firestore
import tweepy
import requests

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S UTC",
    handlers=[logging.StreamHandler(sys.stdout)],
    force=True,
)
log = logging.getLogger("cw-social")

CT = ZoneInfo("America/Chicago")

# ── Discord webhooks ──────────────────────────────────────────────────────────
DISCORD_ERRORS  = "https://discord.com/api/webhooks/1489041114081136862/QXBLDjV4ZCuUKTMPuuDZYBq80n3IuaAAM2laZvWm3_5I8AbfJXGlHEkQth7kbne4aMsw"
DISCORD_SUCCESS = "https://discord.com/api/webhooks/1489085094407962644/7oPgMqnA9VhVImgSfix6DY7F7hOdzl325yRmuS3do2wPxqasNcM2-XAJXzRL2_got7jS"

def discord_post(webhook: str, title: str, color: int, fields: list | None = None, description: str | None = None):
    """Fire-and-forget Discord embed. Silently swallows errors so it never breaks the scheduler."""
    try:
        embed: dict = {"title": title, "color": color, "timestamp": datetime.now(timezone.utc).isoformat()}
        if description:
            embed["description"] = description
        if fields:
            embed["fields"] = fields
        requests.post(webhook, json={"embeds": [embed]}, timeout=5)
    except Exception as e:
        log.warning(f"Discord notify failed: {e}")

# ── Firebase init ─────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent
KEY_FILE = BASE_DIR / "serviceAccountKey.json"

if not KEY_FILE.exists():
    log.error(f"serviceAccountKey.json not found at {KEY_FILE}")
    log.error("Download it from Firebase Console → Project Settings → Service Accounts")
    sys.exit(1)

firebase_admin.initialize_app(credentials.Certificate(str(KEY_FILE)))
db = firestore.client()

CRED_DOC  = db.collection("social_credentials").document("config")
CONN_DOC  = db.collection("social_status").document("connection")
LOGS_COL  = db.collection("social_logs")
POSTS_COL = db.collection("posts")

ANA_FB_SNAPS     = db.collection("analytics_fb_snapshots")
ANA_X_SNAPS      = db.collection("analytics_x_snapshots")
ANA_FB_POSTS     = db.collection("analytics_fb_posts")
ANA_X_TWEETS     = db.collection("analytics_x_tweets")
ANA_REFRESH_DOC  = db.collection("social_status").document("analytics_refresh")
TEST_REQ_DOC     = db.collection("social_status").document("test_request")

# ── Shared credential state ───────────────────────────────────────────────────
_creds: dict = {}
_creds_lock  = threading.Lock()

# ── Firestore logging ─────────────────────────────────────────────────────────
ICONS = {
    "info":    "ℹ️",
    "success": "✅",
    "error":   "❌",
    "warning": "⚠️",
    "send":    "📤",
    "save":    "💾",
}

def fslog(level: str, msg: str):
    """Write log entry to Firestore and stdout. Prunes to 200 entries."""
    log.info(f"[{level.upper()}] {msg}")
    try:
        LOGS_COL.add({
            "ts":    firestore.SERVER_TIMESTAMP,
            "level": level,
            "icon":  ICONS.get(level, "•"),
            "msg":   msg,
        })
        _prune_logs()
    except Exception as e:
        log.warning(f"fslog write failed: {e}")

def _prune_logs():
    try:
        docs = list(
            LOGS_COL
            .order_by("ts", direction=firestore.Query.DESCENDING)
            .limit(201)
            .stream()
        )
        if len(docs) > 200:
            for d in docs[200:]:
                d.reference.delete()
    except Exception:
        pass

# ── Credentials ───────────────────────────────────────────────────────────────
def load_credentials():
    try:
        snap = CRED_DOC.get()
        with _creds_lock:
            _creds.clear()
            if snap.exists:
                _creds.update(snap.to_dict())
        log.info("Credentials loaded from Firestore")
    except Exception as e:
        log.error(f"Failed to load credentials: {e}")

def watch_credentials():
    """Hot-reload credentials when updated in the UI — no restart needed."""
    def on_snapshot(doc_snapshot, changes, read_time):
        for doc in doc_snapshot:
            with _creds_lock:
                _creds.clear()
                if doc.exists:
                    _creds.update(doc.to_dict())
            fslog("save", "Credentials updated — reconnecting…")
            test_connections()

    CRED_DOC.on_snapshot(on_snapshot)
    log.info("Watching credentials for live updates")

def get_creds() -> dict:
    with _creds_lock:
        return dict(_creds)

# ── Last-connected helper ─────────────────────────────────────────────────────
def touch_last_connected(platform: str):
    """Stamp the current time as last_connected for a platform in Firestore."""
    ts = datetime.now(CT).strftime("%-I:%M %p CT, %b %-d")
    try:
        CONN_DOC.update({f"{platform}.last_connected": ts})
    except Exception as e:
        log.warning(f"Could not update last_connected for {platform}: {e}")

# ── Connection tests ──────────────────────────────────────────────────────────
def test_facebook() -> tuple[bool, str]:
    c = get_creds()
    token   = c.get("fb_page_access_token", "")
    page_id = c.get("fb_page_id", "")
    if not token or not page_id:
        return False, "Credentials not configured"
    try:
        r = requests.get(
            "https://graph.facebook.com/v19.0/me",
            params={"fields": "name,id", "access_token": token},
            timeout=10,
        )
        data = r.json()
        if "error" in data:
            raise Exception(data["error"].get("message", "API error"))
        r.raise_for_status()
        return True, f"{data.get('name')} (id={data.get('id')})"
    except Exception as e:
        return False, str(e)

def test_x() -> tuple[bool, str]:
    c = get_creds()
    required = ["x_api_key", "x_api_secret", "x_access_token", "x_access_token_secret", "x_bearer_token"]
    missing  = [k for k in required if not c.get(k)]
    if missing:
        return False, f"Missing: {', '.join(missing)}"
    try:
        client = tweepy.Client(
            consumer_key=c["x_api_key"],
            consumer_secret=c["x_api_secret"],
            access_token=c["x_access_token"],
            access_token_secret=c["x_access_token_secret"],
            bearer_token=c["x_bearer_token"],
        )
        me = client.get_me()
        return True, f"@{me.data.username}"
    except Exception as e:
        return False, str(e)

def test_connections():
    ts     = datetime.now(CT).strftime("%-I:%M %p CT")
    fb_ok, fb_msg = test_facebook()
    x_ok,  x_msg  = test_x()
    try:
        CONN_DOC.set({
            "facebook": {"ok": fb_ok, "msg": fb_msg, "ts": ts},
            "x":        {"ok": x_ok,  "msg": x_msg,  "ts": ts},
        }, merge=True)
    except Exception as e:
        log.warning(f"Failed to write connection status: {e}")
    if fb_ok:
        touch_last_connected("facebook")
    if x_ok:
        touch_last_connected("x")
    fslog("success" if fb_ok else "warning", f"Facebook — {fb_msg}")
    fslog("success" if x_ok  else "warning", f"X — {x_msg}")

# ── Platform posting ──────────────────────────────────────────────────────────
def post_to_facebook(text: str, link: str | None = None) -> tuple[bool, str, dict]:
    c = get_creds()
    token = c.get("fb_page_access_token", "")
    page_id = c.get("fb_page_id", "")
    if not token:
        return False, "FB_PAGE_ACCESS_TOKEN not configured", {}
    try:
        r = requests.post(
            "https://graph.facebook.com/v19.0/me/feed",
            data={"message": text, "access_token": token},
            timeout=30,
        )
        body = r.json()
        if "error" in body:
            fb_err = body["error"]
            return False, f"FB error {fb_err.get('code')}: {fb_err.get('message')}", {}
        post_id = body.get("id", "?")
        if link:
            cr = requests.post(
                f"https://graph.facebook.com/v19.0/{post_id}/comments",
                data={"message": link, "access_token": token},
                timeout=15,
            )
            cb = cr.json()
            if "error" in cb:
                fslog("warning", f"First comment failed: {cb['error'].get('message')}")
            else:
                fslog("info", "Link added as first comment")
        # Build permalink for embedding
        # Graph API returns id as "PAGE_ID_POST_ID"
        parts = post_id.split("_", 1)
        story_id = parts[1] if len(parts) == 2 else post_id
        post_url = f"https://www.facebook.com/{page_id or parts[0]}/posts/{story_id}"
        return True, f"id={post_id}", {"post_id": post_id, "post_url": post_url}
    except Exception as e:
        return False, str(e), {}

def post_to_x(text: str, thread: list | None = None) -> tuple[bool, str, dict]:
    c = get_creds()
    try:
        client = tweepy.Client(
            consumer_key=c.get("x_api_key"),
            consumer_secret=c.get("x_api_secret"),
            access_token=c.get("x_access_token"),
            access_token_secret=c.get("x_access_token_secret"),
            bearer_token=c.get("x_bearer_token"),
            wait_on_rate_limit=True,
        )
        # Get username for building post URL
        me = client.get_me()
        username = me.data.username if me and me.data else "ClockworksMN"

        if thread and len(thread) > 1:
            first_id = None
            prev_id = None
            for tweet in thread:
                kwargs = {"text": tweet}
                if prev_id:
                    kwargs["in_reply_to_tweet_id"] = prev_id
                resp    = client.create_tweet(**kwargs)
                prev_id = resp.data["id"]
                if first_id is None:
                    first_id = prev_id
            tweet_id = first_id
            post_url = f"https://x.com/{username}/status/{tweet_id}"
            return True, f"thread ({len(thread)} tweets)", {"post_id": tweet_id, "post_url": post_url}
        else:
            resp = client.create_tweet(text=text)
            tweet_id = resp.data["id"]
            post_url = f"https://x.com/{username}/status/{tweet_id}"
            return True, f"id={tweet_id}", {"post_id": tweet_id, "post_url": post_url}
    except Exception as e:
        return False, str(e), {}

# ── Post execution ────────────────────────────────────────────────────────────
def execute_post(doc_ref, post: dict):
    pid      = doc_ref.id
    platform = post.get("platform", "")
    text     = post.get("text", "")
    thread   = post.get("thread")
    link     = post.get("link")

    fslog("send", f"🚀 Firing post {pid[:8]}… → {platform}")

    # Mark as sending
    try:
        doc_ref.update({"status": "sending"})
    except Exception as e:
        log.warning(f"Could not mark post as sending: {e}")

    # Fire
    if platform == "facebook":
        ok, msg, meta = post_to_facebook(text, link)
    elif platform == "x":
        ok, msg, meta = post_to_x(text, thread)
    else:
        ok, msg, meta = False, f"Unknown platform: {platform}", {}

    # Write final status
    update = {
        "status":  "sent" if ok else "failed",
        "sent_at": firestore.SERVER_TIMESTAMP,
    }
    if ok and meta:
        if meta.get("post_id"):
            update["post_id"] = meta["post_id"]
        if meta.get("post_url"):
            update["post_url"] = meta["post_url"]
    if not ok:
        update["error"] = msg

    try:
        doc_ref.update(update)
    except Exception as e:
        log.warning(f"Could not update post status: {e}")

    if ok:
        touch_last_connected(platform)
        fslog("success", f"✅ {platform} live — {msg}")
        fields = [{"name": "Platform", "value": platform.capitalize(), "inline": True},
                  {"name": "Result",   "value": msg,                   "inline": True}]
        if meta.get("post_url"):
            fields.append({"name": "Link", "value": meta["post_url"], "inline": False})
        discord_post(DISCORD_SUCCESS, "✅ Post Published", 0x22C55E, fields=fields)
    else:
        fslog("error",   f"❌ {platform} failed — {msg}")
        discord_post(DISCORD_ERRORS, f"❌ Post Failed — {platform.capitalize()}", 0xEF4444,
                     fields=[{"name": "Error", "value": msg, "inline": False},
                              {"name": "Post ID", "value": pid[:8], "inline": True}])

# ── Manual test-request handler ──────────────────────────────────────────────
def check_test_request():
    """Check if the frontend requested a manual connection test and run it."""
    try:
        snap = TEST_REQ_DOC.get()
        if not snap.exists or not snap.to_dict().get("requested"):
            return
        TEST_REQ_DOC.set({"requested": False})
        fslog("info", "🔌 Manual connection test requested from dashboard")
        test_connections()
    except Exception as e:
        log.warning(f"Could not process test request: {e}")

# ── Analytics ─────────────────────────────────────────────────────────────────
_last_analytics_hour: int = -1

def fetch_facebook_analytics(c: dict):
    token   = c.get("fb_page_access_token", "")
    if not token:
        raise Exception("FB credentials not configured")

    # Use /me to resolve the actual page ID from the token itself — avoids
    # stale/incorrect fb_page_id stored in credentials.
    r = requests.get(
        "https://graph.facebook.com/v19.0/me",
        params={"fields": "fan_count,followers_count,name,id", "access_token": token},
        timeout=10,
    )
    page = r.json()
    if "error" in page:
        raise Exception(page["error"].get("message", "FB page error"))
    page_id = page.get("id") or c.get("fb_page_id", "")
    if not page_id:
        raise Exception("Could not determine Page ID")

    # Weekly insights — page_views_total was deprecated in v14+, omit it
    r2 = requests.get(
        f"https://graph.facebook.com/v19.0/{page_id}/insights",
        params={
            "metric": "page_impressions_unique,page_engaged_users,page_fan_adds",
            "period": "week",
            "access_token": token,
        },
        timeout=10,
    )
    insights_body = r2.json()
    if "error" in insights_body:
        err_msg = insights_body["error"].get("message", "Unknown insights error")
        log.warning(f"FB insights API error: {err_msg}")
        fslog("warning", f"FB insights warning: {err_msg}")

    weekly = {}
    for item in insights_body.get("data", []):
        vals = item.get("values", [])
        if vals:
            weekly[item["name"]] = vals[-1]["value"]

    snapshot = {
        "page_fans":      page.get("fan_count") or page.get("followers_count", 0),
        "page_name":      page.get("name", ""),
        "reach_week":     weekly.get("page_impressions_unique", 0),
        "engaged_week":   weekly.get("page_engaged_users", 0),
        "fan_adds_week":  weekly.get("page_fan_adds", 0),
        "fetched_at":     firestore.SERVER_TIMESTAMP,
    }
    ANA_FB_SNAPS.add(snapshot)
    touch_last_connected("facebook")

    # Recent post metrics (up to 10 posts)
    r3 = requests.get(
        f"https://graph.facebook.com/v19.0/{page_id}/published_posts",
        params={"fields": "id,message,created_time", "limit": 15, "access_token": token},
        timeout=10,
    )
    for post in r3.json().get("data", [])[:10]:
        pid = post["id"]
        try:
            rp = requests.get(
                f"https://graph.facebook.com/v19.0/{pid}",
                params={
                    "fields": "id,message,created_time,likes.summary(true),comments.summary(true),shares,"
                              "insights.metric(post_impressions,post_impressions_unique,post_engaged_users)",
                    "access_token": token,
                },
                timeout=10,
            )
            pd = rp.json()
            if "error" in pd:
                continue
            ins = {v["name"]: (v.get("values") or [{}])[-1].get("value", 0)
                   for v in pd.get("insights", {}).get("data", [])}
            ANA_FB_POSTS.document(pid).set({
                "message":      (pd.get("message") or "")[:280],
                "created_time": pd.get("created_time", ""),
                "likes":        pd.get("likes", {}).get("summary", {}).get("total_count", 0),
                "comments":     pd.get("comments", {}).get("summary", {}).get("total_count", 0),
                "shares":       pd.get("shares", {}).get("count", 0),
                "impressions":  ins.get("post_impressions", 0),
                "reach":        ins.get("post_impressions_unique", 0),
                "engaged":      ins.get("post_engaged_users", 0),
                "fetched_at":   firestore.SERVER_TIMESTAMP,
            }, merge=True)
        except Exception:
            pass

def fetch_x_analytics(c: dict):
    client = tweepy.Client(
        consumer_key=c.get("x_api_key"),
        consumer_secret=c.get("x_api_secret"),
        access_token=c.get("x_access_token"),
        access_token_secret=c.get("x_access_token_secret"),
        bearer_token=c.get("x_bearer_token"),
        wait_on_rate_limit=True,
    )

    # Account metrics
    me = client.get_me(user_fields=["public_metrics"])
    if not me or not me.data:
        raise Exception("X get_me returned no data")
    pm     = me.data.public_metrics or {}
    uid    = me.data.id
    uname  = me.data.username

    ANA_X_SNAPS.add({
        "username":        uname,
        "followers_count": pm.get("followers_count", 0),
        "following_count": pm.get("following_count", 0),
        "tweet_count":     pm.get("tweet_count", 0),
        "listed_count":    pm.get("listed_count", 0),
        "fetched_at":      firestore.SERVER_TIMESTAMP,
    })

    # Recent tweets with public metrics (impressions available on Basic+ tier)
    tweets = client.get_users_tweets(
        uid,
        max_results=20,
        tweet_fields=["public_metrics", "created_at"],
        exclude=["retweets", "replies"],
    )
    if tweets and tweets.data:
        for tweet in tweets.data:
            tm = tweet.public_metrics or {}
            ANA_X_TWEETS.document(str(tweet.id)).set({
                "text":        tweet.text[:280],
                "created_at":  tweet.created_at.isoformat() if tweet.created_at else "",
                "likes":       tm.get("like_count", 0),
                "retweets":    tm.get("retweet_count", 0),
                "replies":     tm.get("reply_count", 0),
                "quotes":      tm.get("quote_count", 0),
                "bookmarks":   tm.get("bookmark_count", 0),
                "impressions": tm.get("impression_count", 0),
                "fetched_at":  firestore.SERVER_TIMESTAMP,
            }, merge=True)

    touch_last_connected("x")

def run_analytics():
    """Hourly — fetch engagement metrics from both platforms. Acts as heartbeat; Discord error on failure.
    Also runs immediately when the frontend writes {requested: true} to social_status/analytics_refresh."""
    global _last_analytics_hour
    now_ct   = datetime.now(CT)
    hour_key = now_ct.year * 100000 + now_ct.month * 1000 + now_ct.day * 100 + now_ct.hour

    # Check for manual refresh request from the dashboard
    manual = False
    try:
        snap = ANA_REFRESH_DOC.get()
        if snap.exists and snap.to_dict().get("requested"):
            ANA_REFRESH_DOC.set({"requested": False})
            _last_analytics_hour = -1  # bypass hourly gate
            manual = True
            fslog("info", "📊 Manual analytics refresh requested from dashboard")
    except Exception as e:
        log.warning(f"Could not read analytics refresh request: {e}")

    if _last_analytics_hour == hour_key:
        return
    _last_analytics_hour = hour_key

    c = get_creds()
    fb_ok = x_ok = False
    fb_err = x_err = ""

    try:
        fetch_facebook_analytics(c)
        fb_ok = True
    except Exception as e:
        fb_err = str(e)
        fslog("warning", f"FB analytics error: {e}")

    try:
        fetch_x_analytics(c)
        x_ok = True
    except Exception as e:
        x_err = str(e)
        fslog("warning", f"X analytics error: {e}")

    if fb_ok and x_ok:
        fslog("info", f"📊 Analytics fetched — {now_ct.strftime('%-I:%M %p CT')}")
    else:
        fields = []
        if not fb_ok:
            fields.append({"name": "Facebook", "value": fb_err or "Unknown error", "inline": False})
        if not x_ok:
            fields.append({"name": "X", "value": x_err or "Unknown error", "inline": False})
        discord_post(DISCORD_ERRORS, "⚠️ Analytics / Heartbeat Failure", 0xF59E0B,
                     fields=fields,
                     description=f"Hourly check at {now_ct.strftime('%-I:%M %p CT')}")

# ── Heartbeat ─────────────────────────────────────────────────────────────────
_last_heartbeat_date: datetime | None = None

def run_heartbeat():
    """Once per day at 8:00 AM CT — test both connections, ping error webhook if either fail."""
    global _last_heartbeat_date
    now_ct = datetime.now(CT)
    today  = now_ct.date()
    if now_ct.hour < 8:
        return
    if _last_heartbeat_date == today:
        return
    _last_heartbeat_date = today
    fb_ok, fb_msg = test_facebook()
    x_ok,  x_msg  = test_x()
    if not fb_ok or not x_ok:
        fields = []
        if not fb_ok:
            fields.append({"name": "Facebook", "value": fb_msg, "inline": False})
        if not x_ok:
            fields.append({"name": "X",        "value": x_msg,  "inline": False})
        discord_post(DISCORD_ERRORS, "⚠️ Daily Heartbeat — Credential Failure", 0xF59E0B,
                     fields=fields,
                     description=f"Checked at {now_ct.strftime('%-I:%M %p CT')}")
        fslog("warning", f"Heartbeat failed — FB:{fb_ok} X:{x_ok}")
    else:
        fslog("info", f"Heartbeat OK — FB and X both live at {now_ct.strftime('%-I:%M %p CT')}")

# ── Scheduler loop ────────────────────────────────────────────────────────────
def fire_due_posts():
    now_utc = datetime.now(timezone.utc)
    try:
        due_docs = list(
            POSTS_COL
            .where("status", "==", "pending")
            .where("scheduled_at", "<=", now_utc)
            .stream()
        )
    except Exception as e:
        fslog("error", f"Firestore query error: {e}")
        discord_post(DISCORD_ERRORS, "❌ Firestore Query Error", 0xEF4444,
                     description=str(e))
        return

    if not due_docs:
        return

    due_list = [(d.reference, d.to_dict()) for d in due_docs]
    fslog("info", f"⏰ {len(due_list)} post(s) due")

    fb_due = [(ref, p) for ref, p in due_list if p.get("platform") == "facebook"]
    x_due  = [(ref, p) for ref, p in due_list if p.get("platform") == "x"]

    def fire_list(lst: list, delay: float = 0):
        if delay:
            time.sleep(delay)
        for ref, post in lst:
            try:
                execute_post(ref, post)
            except Exception as e:
                fslog("error", f"Unexpected error posting {ref.id[:8]}: {e}")
                discord_post(DISCORD_ERRORS, "❌ Unexpected Post Error", 0xEF4444,
                             fields=[{"name": "Error",   "value": str(e),     "inline": False},
                                     {"name": "Post ID", "value": ref.id[:8], "inline": True}])

    # Stagger platforms by 17s to avoid simultaneous API calls
    if fb_due and x_due:
        t1 = threading.Thread(target=fire_list, args=(fb_due, 0),   daemon=True)
        t2 = threading.Thread(target=fire_list, args=(x_due,  17),  daemon=True)
        t1.start(); t2.start()
    elif fb_due:
        threading.Thread(target=fire_list, args=(fb_due,), daemon=True).start()
    elif x_due:
        threading.Thread(target=fire_list, args=(x_due,),  daemon=True).start()

def run():
    log.info("=" * 50)
    log.info("  Clockworks Social Scheduler starting")
    log.info("=" * 50)

    load_credentials()
    watch_credentials()
    test_connections()
    fslog("info", "⏰ Scheduler running — checking every 60s (Central Time)")

    while True:
        try:
            check_test_request()
            run_heartbeat()
            run_analytics()
            fire_due_posts()
        except Exception as e:
            fslog("error", f"Scheduler loop error: {e}")
            discord_post(DISCORD_ERRORS, "❌ Scheduler Loop Error", 0xEF4444,
                         description=str(e))
        time.sleep(60)

if __name__ == "__main__":
    run()
