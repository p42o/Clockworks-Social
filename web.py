#!/usr/bin/env python3
"""
Clockworks Social — Web GUI
Run with: python3 web.py  |  open: http://localhost:5050
"""

import csv
import io
import json
import os
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import tweepy
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, render_template_string, request, Response
from markupsafe import Markup

CT = ZoneInfo("America/Chicago")

def ct_now() -> datetime:
    return datetime.now(CT)

def ct_now_str() -> str:
    return ct_now().strftime("%Y-%m-%d %H:%M")

def fmt_12h(dt_str: str) -> str:
    """Convert 'YYYY-MM-DD HH:MM' stored string → '3/28 2:30 PM' display string."""
    try:
        dt = datetime.strptime(dt_str[:16], "%Y-%m-%d %H:%M")
        hour = dt.strftime("%-I")
        minute = dt.strftime("%M")
        ampm = dt.strftime("%p")
        date = dt.strftime("%-m/%-d")
        return f"{date} {hour}:{minute} {ampm}"
    except Exception:
        return dt_str

def to_epoch(dt_str: str) -> int:
    """Convert stored 'YYYY-MM-DD HH:MM' (CT) to Unix timestamp for JS countdown."""
    try:
        dt = datetime.strptime(dt_str[:16], "%Y-%m-%d %H:%M").replace(tzinfo=CT)
        return int(dt.timestamp())
    except Exception:
        return 0

load_dotenv()
BASE_DIR      = Path(__file__).parent
SCHEDULE_FILE = BASE_DIR / "posts.json"
ENV_FILE      = BASE_DIR / ".env"

app = Flask(__name__)
app.secret_key = "cw-social-local"

# ── In-memory log + connection status cache ───────────────────────────────────

LOG_BUFFER: deque = deque(maxlen=200)
CONN_STATUS = {
    "facebook": {"ok": None, "msg": "not tested", "ts": None},
    "x":        {"ok": None, "msg": "not tested", "ts": None},
}
CRED_SAVED_AT = {"facebook": None, "x": None}

def log(level: str, msg: str):
    icons = {"info":"ℹ️","success":"✅","error":"❌","warning":"⚠️","send":"📤","save":"💾","import":"📥"}
    ts = datetime.now(CT).strftime("%-I:%M:%S %p")
    LOG_BUFFER.append({"ts": ts, "level": level, "icon": icons.get(level,"•"), "msg": msg})

# ── Data helpers ──────────────────────────────────────────────────────────────

def load_posts():
    if not SCHEDULE_FILE.exists():
        return []
    with open(SCHEDULE_FILE) as f:
        return json.load(f)

def save_posts(posts):
    with open(SCHEDULE_FILE, "w") as f:
        json.dump(posts, f, indent=2)

def next_id(posts):
    return max((p["id"] for p in posts), default=0) + 1

def read_env():
    vals = {}
    if ENV_FILE.exists():
        with open(ENV_FILE) as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, _, v = line.partition("=")
                    vals[k.strip()] = v.strip()
    return vals

def write_env(updates: dict):
    vals = read_env()
    vals.update(updates)
    example = BASE_DIR / ".env.example"
    lines, seen = [], set()
    if example.exists():
        with open(example) as f:
            for line in f:
                s = line.strip()
                if s.startswith("#") or not s:
                    lines.append(line.rstrip())
                else:
                    k = s.split("=")[0]
                    lines.append(f"{k}={vals.get(k,'')}")
                    seen.add(k)
    for k, v in vals.items():
        if k not in seen:
            lines.append(f"{k}={v}")
    with open(ENV_FILE, "w") as f:
        f.write("\n".join(lines) + "\n")
    load_dotenv(override=True)

# ── API helpers ───────────────────────────────────────────────────────────────

def test_x():
    keys = ["X_API_KEY","X_API_SECRET","X_ACCESS_TOKEN","X_ACCESS_TOKEN_SECRET","X_BEARER_TOKEN"]
    missing = [k for k in keys if not os.getenv(k)]
    if missing:
        msg = f"Missing: {', '.join(missing)}"
        CONN_STATUS["x"] = {"ok": False, "msg": msg, "ts": datetime.now(CT).strftime("%-I:%M %p")}
        log("error", f"X — {msg}")
        return False, msg
    try:
        client = tweepy.Client(
            consumer_key=os.getenv("X_API_KEY"),
            consumer_secret=os.getenv("X_API_SECRET"),
            access_token=os.getenv("X_ACCESS_TOKEN"),
            access_token_secret=os.getenv("X_ACCESS_TOKEN_SECRET"),
            bearer_token=os.getenv("X_BEARER_TOKEN"),
        )
        me  = client.get_me()
        msg = f"@{me.data.username}"
        CONN_STATUS["x"] = {"ok": True, "msg": msg, "ts": datetime.now(CT).strftime("%-I:%M %p")}
        log("success", f"X — connected as {msg}")
        return True, msg
    except Exception as e:
        CONN_STATUS["x"] = {"ok": False, "msg": str(e), "ts": datetime.now(CT).strftime("%-I:%M %p")}
        log("error", f"X — {e}")
        return False, str(e)

def test_facebook():
    token   = os.getenv("FB_PAGE_ACCESS_TOKEN")
    page_id = os.getenv("FB_PAGE_ID")
    if not token or not page_id:
        msg = "Credentials not set"
        CONN_STATUS["facebook"] = {"ok": False, "msg": msg, "ts": datetime.now(CT).strftime("%-I:%M %p")}
        log("error", f"Facebook — {msg}")
        return False, msg
    try:
        # /me with page token returns the page identity — works across all page types
        r = requests.get(
            "https://graph.facebook.com/v19.0/me",
            params={"fields": "name,id", "access_token": token},
        )
        data = r.json()
        if "error" in data:
            raise Exception(data["error"].get("message", "API error"))
        r.raise_for_status()
        msg = f"Connected as: {data.get('name')} (id={data.get('id')})"
        CONN_STATUS["facebook"] = {"ok": True, "msg": msg, "ts": datetime.now(CT).strftime("%-I:%M %p")}
        log("success", f"Facebook — {msg}")
        return True, msg
    except Exception as e:
        err = str(e)
        CONN_STATUS["facebook"] = {"ok": False, "msg": err, "ts": datetime.now(CT).strftime("%-I:%M %p")}
        log("error", f"Facebook — {err}")
        return False, err

def post_to_x(text, thread=None):
    try:
        client = tweepy.Client(
            consumer_key=os.getenv("X_API_KEY"),
            consumer_secret=os.getenv("X_API_SECRET"),
            access_token=os.getenv("X_ACCESS_TOKEN"),
            access_token_secret=os.getenv("X_ACCESS_TOKEN_SECRET"),
            bearer_token=os.getenv("X_BEARER_TOKEN"),
            wait_on_rate_limit=True,
        )
        if thread:
            prev_id = None
            for tweet in thread:
                kwargs = {"text": tweet}
                if prev_id:
                    kwargs["in_reply_to_tweet_id"] = prev_id
                resp    = client.create_tweet(**kwargs)
                prev_id = resp.data["id"]
            log("success", f"X thread posted ({len(thread)} tweets)")
            return True, f"Thread posted ({len(thread)} tweets)"
        else:
            resp = client.create_tweet(text=text)
            log("success", f"X post live — id={resp.data['id']}")
            return True, f"Posted (id={resp.data['id']})"
    except Exception as e:
        log("error", f"X post error: {e}")
        return False, str(e)

def post_to_facebook(text, link=None):
    token   = os.getenv("FB_PAGE_ACCESS_TOKEN")
    page_id = os.getenv("FB_PAGE_ID")
    if not token or not page_id:
        log("error", "Missing Facebook credentials")
        return False, "Missing Facebook credentials"
    try:
        # Use /me/feed with the page token — avoids page ID issues entirely.
        # When called with a Page Access Token, /me resolves to the page itself.
        r = requests.post(
            "https://graph.facebook.com/v19.0/me/feed",
            data={"message": text, "access_token": token},
        )
        body = r.json()
        if "error" in body:
            fb_err = body["error"]
            msg = f"FB error {fb_err.get('code')}: {fb_err.get('message')}"
            log("error", msg)
            return False, msg
        post_id = body.get("id","?")
        log("success", f"Facebook post live — id={post_id}")
        if link:
            cr = requests.post(
                f"https://graph.facebook.com/v19.0/{post_id}/comments",
                data={"message": link, "access_token": token},
            )
            cb = cr.json()
            if "error" in cb:
                log("warning", f"First comment failed: {cb['error'].get('message')}")
            else:
                log("success", "Link added as first comment")
        return True, f"Posted (id={post_id})"
    except Exception as e:
        log("error", f"Facebook post error: {e}")
        return False, str(e)

def execute_post(post):
    """Mark post as 'sending', fire it, update status. Thread-safe via file reload."""
    pid = post.get("id")
    log("send", f"🚀 Launching post #{pid} → {post.get('platform','?')}…")
    # Mark as sending
    posts = load_posts()
    m = next((p for p in posts if p["id"] == pid), None)
    if m:
        m["status"] = "sending"
        m["sending_at"] = ct_now().strftime("%Y-%m-%d %H:%M:%S CT")
        save_posts(posts)

    if post.get("platform") == "x":
        ok, msg = post_to_x(post.get("text",""), post.get("thread"))
    elif post.get("platform") == "facebook":
        ok, msg = post_to_facebook(post.get("text",""), post.get("link"))
    else:
        ok, msg = False, "Unknown platform"

    # Write final status
    posts = load_posts()
    m = next((p for p in posts if p["id"] == pid), None)
    if m:
        m["status"]  = "sent" if ok else "failed"
        m["sent_at"] = ct_now().strftime("%Y-%m-%d %H:%M:%S CT")
        save_posts(posts)
    return ok, msg


# ── Background scheduler ──────────────────────────────────────────────────────

def _scheduler_loop():
    """Runs in background thread. Checks every 60s for due posts (Central Time)."""
    log("info", "⏰ Background scheduler started (Central Time)")
    while True:
        try:
            _fire_due_posts()
        except Exception as e:
            log("error", f"Scheduler error: {e}")
        time.sleep(60)


def _fire_due_posts():
    now_str = ct_now_str()  # "YYYY-MM-DD HH:MM"
    posts   = load_posts()
    due     = [p for p in posts
               if p.get("status") == "pending"
               and p.get("scheduled_at","") <= now_str]
    if not due:
        return

    log("info", f"⏰ Scheduler: {len(due)} post(s) due at {now_str} CT")

    # Separate by platform so we can stagger
    fb_due = [p for p in due if p.get("platform") == "facebook"]
    x_due  = [p for p in due if p.get("platform") == "x"]

    def fire_list(post_list, delay_before=0):
        if delay_before:
            time.sleep(delay_before)
        for p in post_list:
            execute_post(p)

    # Fire one platform, wait 15s, fire the other
    if fb_due and x_due:
        t1 = threading.Thread(target=fire_list, args=(fb_due, 0),  daemon=True)
        t2 = threading.Thread(target=fire_list, args=(x_due,  17), daemon=True)
        t1.start(); t2.start()
    elif fb_due:
        threading.Thread(target=fire_list, args=(fb_due, 0), daemon=True).start()
    elif x_due:
        threading.Thread(target=fire_list, args=(x_due,  0), daemon=True).start()

# ── CSV helpers ───────────────────────────────────────────────────────────────

# ── Platform-specific CSV templates ──────────────────────────────────────────

FB_CSV_COLUMNS  = ["scheduled_date","scheduled_time","post_text","first_comment","notes"]
X_CSV_COLUMNS   = ["scheduled_date","scheduled_time","post_text","thread_tweets","notes"]

FB_CSV_ROWS = [
    ["2026-04-01","09:00",
     "Most people think AI is complicated. It's not — if someone shows you the right way.\n\nI've spent the last year helping small business owners in the Twin Cities actually use AI.\n\nHere's what I wish someone had told me on day one: [link in first comment 👇]\n\n#AIForBusiness #TwinCitiesBusiness #SmallBizAI",
     "https://mnclockworks.com/blog/ai-vs-automation",
     "Day 1 — Blog bridge. Link in first_comment column."],
    ["2026-04-02","09:00",
     "Quick win for today: ask Claude to rewrite your last email.\n\nCopy your draft → paste into Claude → 'rewrite this clearly, under 150 words'\n\nTakes 30 seconds. Saves 10 minutes.\n\n#AIForBusiness #ProductivityHacks",
     "",
     "Day 2 — Quick win, no link needed"],
    ["2026-04-03","09:00",
     "I saved a client 3 hours last week on a single task.\n\nShe runs a real estate office. Every Monday she'd spend 3 hours writing listing descriptions.\n\nNow she spends 20 minutes reviewing what Claude drafts. That's 2.5 hours back every single week.\n\n#SmallBizAI #TwinCitiesBusiness #AIForBusiness",
     "",
     "Day 3 — Client story post"],
]

X_CSV_ROWS = [
    ["2026-04-01","08:30",
     "Most small business owners are paying for AI tools they don't know how to use. Here's the real problem:",
     "It's not the tool. It's that nobody showed them what to actually do with it.|The prompt matters more than the platform.|I've done 40+ sessions. Same mistake every time: vague instructions to a powerful tool.|Fix the input. Fix the output.",
     "Day 1 — Thread, 4 tweets pipe-separated in thread_tweets"],
    ["2026-04-02","08:30",
     "\"I don't have time to learn AI\" is the most expensive sentence in small business.",
     "",
     "Day 2 — Standalone punchy take, no thread"],
    ["2026-04-03","08:30",
     "I tested 8 AI writing tools last month. Here's the only ranking that matters (thread):",
     "1/ Claude — best for long-form, tone matching, complex tasks|2/ ChatGPT — best for quick back-and-forth brainstorming|3/ Grammarly AI — best for polish after a Claude draft|4/ The rest — marketing tools with AI bolted on. Skip them.",
     "Day 3 — Tool comparison thread"],
]

def parse_csv_row(row: dict, force_platform: str = None) -> dict | None:
    platform = force_platform or row.get("platform","").strip().lower()
    if platform not in ("facebook","x"):
        return None
    date_str = row.get("scheduled_date","").strip()
    time_str = row.get("scheduled_time","").strip()
    if not date_str or not time_str:
        return None
    text = row.get("post_text","").strip()
    if not text:
        return None

    post = {
        "platform":     platform,
        "scheduled_at": f"{date_str} {time_str}",
        "text":         text,
        "status":       "pending",
    }
    fc = row.get("first_comment","").strip()
    if fc:
        post["link"] = fc
    tt = row.get("thread_tweets","").strip()
    if tt and platform == "x":
        extra = [t.strip() for t in tt.split("|") if t.strip()]
        if extra:
            post["thread"] = [text] + extra
    return post

# ── Base HTML ─────────────────────────────────────────────────────────────────

BASE_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Clockworks Social</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600;700&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
*,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
:root{
  --bg:#0a0c0f;--bg2:#0d1117;--bg3:#111820;--panel:#131a22;
  --border:#1e2d3d;--border2:#243447;
  --green:#00ff88;--cyan:#00d4ff;--orange:#ff7b35;
  --red:#ff3b3b;--yellow:#ffd700;--fb:#4a9eff;--x:#e7e9ea;
  --text:#c9d1d9;--muted:#6e8094;--dim:#3d5166;
  --log-w:340px;
}
body{font-family:'Inter',sans-serif;background:var(--bg);color:var(--text);min-height:100vh;font-size:14px}
body::before{content:'';position:fixed;inset:0;z-index:9999;pointer-events:none;
  background:repeating-linear-gradient(0deg,transparent,transparent 2px,rgba(0,255,136,.012) 2px,rgba(0,255,136,.012) 4px)}

/* Layout */
.layout{display:grid;grid-template-columns:230px 1fr;min-height:100vh;transition:grid-template-columns .25s}
.layout.log-open{grid-template-columns:230px 1fr var(--log-w)}

/* Sidebar */
.sidebar{background:var(--bg2);border-right:1px solid var(--border);display:flex;flex-direction:column;position:sticky;top:0;height:100vh}
.sidebar-logo{padding:18px 20px 14px;border-bottom:1px solid var(--border);position:relative}
.sidebar-logo::after{content:'';position:absolute;bottom:0;left:0;right:0;height:1px;background:linear-gradient(90deg,var(--green),transparent);opacity:.4}
.logo-name{font-family:'JetBrains Mono',monospace;font-size:13px;font-weight:700;color:var(--green);letter-spacing:.05em;text-shadow:0 0 12px rgba(0,255,136,.5)}
.logo-sub{font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--muted);margin-top:3px;letter-spacing:.08em}
.logo-blink{display:inline-block;width:7px;height:13px;background:var(--green);margin-left:3px;animation:blink 1s step-end infinite;vertical-align:text-bottom;box-shadow:0 0 6px var(--green)}
@keyframes blink{50%{opacity:0}}

/* Connection indicators in sidebar header */
.conn-indicators{display:flex;gap:8px;margin-top:8px}
.conn-pip{display:flex;align-items:center;gap:4px;font-family:'JetBrains Mono',monospace;font-size:9px;letter-spacing:.06em;padding:2px 7px;border-radius:3px;border:1px solid var(--border)}
.conn-pip.ok  {color:var(--green);border-color:rgba(0,255,136,.2);background:rgba(0,255,136,.06)}
.conn-pip.bad {color:var(--red);border-color:rgba(255,59,59,.2);background:rgba(255,59,59,.06)}
.conn-pip.unk {color:var(--dim);border-color:var(--border)}
.conn-pip .dot{width:6px;height:6px;border-radius:50%}
.conn-pip.ok  .dot{background:var(--green);box-shadow:0 0 4px var(--green);animation:pulse 2s ease-in-out infinite}
.conn-pip.bad .dot{background:var(--red)}
.conn-pip.unk .dot{background:var(--dim)}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.4}}

nav{padding:10px 10px;flex:1}
.nav-section{font-family:'JetBrains Mono',monospace;font-size:9px;font-weight:600;color:var(--dim);letter-spacing:.15em;text-transform:uppercase;padding:12px 10px 4px}
nav a{display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:6px;text-decoration:none;color:var(--muted);font-size:13px;font-weight:500;transition:all .12s;margin-bottom:1px;border:1px solid transparent}
nav a:hover{color:var(--green);background:rgba(0,255,136,.05);border-color:rgba(0,255,136,.15)}
nav a.active{color:var(--green);background:rgba(0,255,136,.08);border-color:rgba(0,255,136,.2);box-shadow:inset 3px 0 0 var(--green)}
.sidebar-footer{padding:12px 16px;border-top:1px solid var(--border);font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--dim);display:flex;align-items:center;justify-content:space-between}

/* Main */
main{padding:30px 34px;overflow-y:auto;min-width:0}

/* Log panel */
.log-panel{background:var(--bg2);border-left:1px solid var(--border);display:flex;flex-direction:column;position:sticky;top:0;height:100vh;width:var(--log-w);overflow:hidden;transform:translateX(100%);transition:transform .25s}
.layout.log-open .log-panel{transform:translateX(0)}
.log-header{padding:13px 16px;border-bottom:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;flex-shrink:0}
.log-title{font-family:'JetBrains Mono',monospace;font-size:11px;font-weight:700;color:var(--green);letter-spacing:.1em;display:flex;align-items:center;gap:8px}
.log-actions{display:flex;gap:6px}
.log-btn{background:none;border:1px solid var(--border2);border-radius:4px;color:var(--muted);font-size:11px;font-family:'JetBrains Mono',monospace;padding:3px 8px;cursor:pointer;transition:all .12s}
.log-btn:hover{color:var(--text);background:rgba(255,255,255,.05)}
.log-entries{flex:1;overflow-y:auto;padding:6px 0}
.log-entry{padding:5px 14px;border-bottom:1px solid rgba(30,45,61,.5);font-family:'JetBrains Mono',monospace;font-size:11px;line-height:1.5}
.log-entry .ts{color:var(--dim);margin-right:5px}
.log-entry .icon{margin-right:3px}
.log-entry .msg{color:var(--text)}
.log-entry.success .msg{color:var(--green)}
.log-entry.error   .msg{color:var(--red)}
.log-entry.warning .msg{color:var(--yellow)}
.log-entry.send    .msg{color:var(--cyan)}
.log-entry.save    .msg{color:var(--orange)}
.log-entry.import  .msg{color:#c084fc}
.log-empty{color:var(--dim);font-family:'JetBrains Mono',monospace;font-size:11px;padding:20px 14px}
.log-toggle-btn{background:rgba(0,255,136,.1);border:1px solid rgba(0,255,136,.25);border-radius:5px;color:var(--green);font-family:'JetBrains Mono',monospace;font-size:11px;font-weight:700;padding:5px 10px;cursor:pointer;display:flex;align-items:center;gap:6px;transition:all .15s}
.log-toggle-btn:hover{background:rgba(0,255,136,.18)}
.log-badge{background:var(--red);color:white;border-radius:99px;font-size:9px;padding:1px 5px;min-width:16px;text-align:center;display:none}
.log-badge.show{display:inline-block}

/* Page header */
.page-title{font-family:'JetBrains Mono',monospace;font-size:17px;font-weight:700;color:var(--green);text-shadow:0 0 20px rgba(0,255,136,.3);margin-bottom:6px;display:flex;align-items:center;gap:10px}
.page-title::before{content:'> ';color:var(--dim)}
.breadcrumb{font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--dim);margin-bottom:22px}

/* Stats */
.stats{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin-bottom:26px}
.stat{background:var(--panel);border:1px solid var(--border);border-radius:8px;padding:14px;text-align:center;position:relative;overflow:hidden}
.stat::before{content:'';position:absolute;top:0;left:0;right:0;height:2px}
.stat.fb::before     {background:var(--fb);box-shadow:0 0 8px var(--fb)}
.stat.xp::before     {background:var(--x)}
.stat.sent::before   {background:var(--green);box-shadow:0 0 8px var(--green)}
.stat.pend::before   {background:var(--yellow);box-shadow:0 0 8px var(--yellow)}
.stat.fail::before   {background:var(--red);box-shadow:0 0 8px var(--red)}
.stat .val{font-family:'JetBrains Mono',monospace;font-size:30px;font-weight:700;line-height:1}
.stat.fb .val   {color:var(--fb);text-shadow:0 0 12px rgba(74,158,255,.4)}
.stat.xp .val   {color:var(--x)}
.stat.sent .val {color:var(--green);text-shadow:0 0 12px rgba(0,255,136,.4)}
.stat.pend .val {color:var(--yellow);text-shadow:0 0 12px rgba(255,215,0,.4)}
.stat.fail .val {color:var(--red);text-shadow:0 0 12px rgba(255,59,59,.4)}
.stat .lbl{font-size:10px;color:var(--muted);margin-top:5px;font-family:'JetBrains Mono',monospace}

/* Cards */
.card{background:var(--panel);border:1px solid var(--border);border-radius:8px;padding:20px;margin-bottom:16px}
.card-title{font-family:'JetBrains Mono',monospace;font-size:11px;font-weight:600;color:var(--cyan);letter-spacing:.08em;text-transform:uppercase;margin-bottom:14px;display:flex;align-items:center;gap:8px}
.card-title::before{content:'//';color:var(--dim);margin-right:2px}

/* Platform hero cards */
.platform-cards{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-bottom:20px}
.platform-card{background:var(--panel);border-radius:10px;overflow:hidden}
.platform-card.fb-card{border:1px solid rgba(74,158,255,.25)}
.platform-card.x-card {border:1px solid rgba(231,233,234,.15)}
.pc-header{padding:16px 20px 12px;border-bottom:1px solid var(--border);display:flex;align-items:center;justify-content:space-between}
.pc-header.fb{background:rgba(74,158,255,.07)}
.pc-header.x {background:rgba(231,233,234,.04)}
.pc-title{font-family:'JetBrains Mono',monospace;font-size:13px;font-weight:700;display:flex;align-items:center;gap:8px}
.pc-title.fb{color:var(--fb)}
.pc-title.x {color:var(--x)}
.pc-status{font-family:'JetBrains Mono',monospace;font-size:10px;padding:3px 9px;border-radius:4px;display:flex;align-items:center;gap:5px}
.pc-status .dot{width:6px;height:6px;border-radius:50%}
.pc-status.ok  {background:rgba(0,255,136,.1);color:var(--green);border:1px solid rgba(0,255,136,.25)}
.pc-status.ok  .dot{background:var(--green);box-shadow:0 0 4px var(--green);animation:pulse 2s ease-in-out infinite}
.pc-status.bad {background:rgba(255,59,59,.1);color:var(--red);border:1px solid rgba(255,59,59,.25)}
.pc-status.bad .dot{background:var(--red)}
.pc-status.unk {background:rgba(100,100,100,.08);color:var(--muted);border:1px solid var(--border)}
.pc-status.unk .dot{background:var(--dim)}
.pc-body{padding:18px 20px}
.pc-steps{list-style:none;margin-bottom:16px}
.pc-steps li{display:flex;gap:12px;padding:6px 0;border-bottom:1px solid var(--border);font-size:12px;color:var(--text)}
.pc-steps li:last-child{border-bottom:none}
.step-num{font-family:'JetBrains Mono',monospace;font-weight:700;min-width:20px;font-size:10px}
.fb-card .step-num{color:var(--fb)}
.x-card  .step-num{color:var(--x)}
.pc-steps li a{color:var(--cyan);font-size:12px}
.pc-warning{font-size:11px;font-family:'JetBrains Mono',monospace;padding:8px 12px;border-radius:5px;margin-bottom:14px}
.pc-warning.yellow{background:rgba(255,215,0,.07);border:1px solid rgba(255,215,0,.2);color:var(--yellow)}
.pc-warning.cyan  {background:rgba(0,212,255,.07);border:1px solid rgba(0,212,255,.2);color:var(--cyan)}
.pc-fields{display:flex;flex-direction:column;gap:10px;margin-bottom:14px}
.pc-field{display:flex;flex-direction:column;gap:4px}
.pc-field label{font-family:'JetBrains Mono',monospace;font-size:9px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;display:flex;align-items:center;justify-content:space-between}
.fb-card .pc-field label{color:var(--fb)}
.x-card  .pc-field label{color:var(--x)}
.pc-field input{background:var(--bg3);border:1px solid var(--border2);border-radius:5px;color:var(--text);padding:7px 10px;font-size:12px;font-family:'JetBrains Mono',monospace;outline:none;transition:border .12s;width:100%}
.pc-field input:focus{border-color:var(--green);box-shadow:0 0 0 2px rgba(0,255,136,.1)}
.field-set  {font-size:10px;font-family:'JetBrains Mono',monospace;color:var(--green)}
.field-unset{font-size:10px;font-family:'JetBrains Mono',monospace;color:var(--red)}
.pc-actions{display:flex;gap:8px;flex-wrap:wrap}
.test-result{font-family:'JetBrains Mono',monospace;font-size:11px;padding:8px 12px;border-radius:5px;margin-top:10px;display:none}
.test-result.ok  {background:rgba(0,255,136,.08);border:1px solid rgba(0,255,136,.2);color:var(--green)}
.test-result.fail{background:rgba(255,59,59,.08);border:1px solid rgba(255,59,59,.2);color:var(--red)}

/* Table */
.table-wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:13px}
thead th{text-align:left;padding:9px 12px;font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:600;color:var(--cyan);letter-spacing:.1em;text-transform:uppercase;border-bottom:1px solid var(--border2);background:rgba(0,212,255,.03)}
tbody tr{border-bottom:1px solid var(--border);transition:background .1s}
tbody tr:hover{background:rgba(0,255,136,.03)}
tbody td{padding:9px 12px;color:var(--text);vertical-align:middle}
.preview{max-width:280px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;color:var(--muted)}

/* Badges */
.badge{display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border-radius:4px;font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:600;letter-spacing:.04em}
.badge.facebook{background:rgba(74,158,255,.12);color:var(--fb);border:1px solid rgba(74,158,255,.2)}
.badge.x       {background:rgba(231,233,234,.07);color:var(--x);border:1px solid rgba(231,233,234,.15)}
.badge.sent    {background:rgba(0,255,136,.1);color:var(--green);border:1px solid rgba(0,255,136,.2)}
.badge.pending {background:rgba(255,215,0,.1);color:var(--yellow);border:1px solid rgba(255,215,0,.2)}
.badge.failed  {background:rgba(255,59,59,.1);color:var(--red);border:1px solid rgba(255,59,59,.2)}
.badge.sending {background:rgba(0,212,255,.12);color:var(--cyan);border:1px solid rgba(0,212,255,.3);animation:sendpulse 1s ease-in-out infinite}
@keyframes sendpulse{0%,100%{opacity:1;box-shadow:0 0 0 0 rgba(0,212,255,.4)}50%{opacity:.8;box-shadow:0 0 0 4px rgba(0,212,255,0)}}
.spin{display:inline-block;animation:spin 1s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}

/* Buttons */
.btn{display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:6px;font-size:12px;font-weight:600;cursor:pointer;border:1px solid transparent;text-decoration:none;transition:all .12s;font-family:'JetBrains Mono',monospace;letter-spacing:.03em}
.btn-primary{background:rgba(0,255,136,.1);color:var(--green);border-color:rgba(0,255,136,.3)}
.btn-primary:hover{background:rgba(0,255,136,.18);border-color:var(--green);box-shadow:0 0 12px rgba(0,255,136,.2)}
.btn-ghost{background:rgba(255,255,255,.04);color:var(--muted);border-color:var(--border2)}
.btn-ghost:hover{background:rgba(255,255,255,.08);color:var(--text)}
.btn-danger{background:rgba(255,59,59,.08);color:var(--red);border-color:rgba(255,59,59,.2)}
.btn-danger:hover{background:rgba(255,59,59,.16)}
.btn-success{background:rgba(0,255,136,.08);color:var(--green);border-color:rgba(0,255,136,.2)}
.btn-success:hover{background:rgba(0,255,136,.15)}
.btn-cyan{background:rgba(0,212,255,.08);color:var(--cyan);border-color:rgba(0,212,255,.2)}
.btn-cyan:hover{background:rgba(0,212,255,.15)}
.btn-fb{background:rgba(74,158,255,.1);color:var(--fb);border-color:rgba(74,158,255,.25)}
.btn-fb:hover{background:rgba(74,158,255,.18)}
.btn-purple{background:rgba(192,132,252,.1);color:#c084fc;border-color:rgba(192,132,252,.25)}
.btn-purple:hover{background:rgba(192,132,252,.18)}
.btn-sm{padding:4px 10px;font-size:11px}
.actions{display:flex;gap:5px;align-items:center}

/* Forms */
.form-grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.form-group{display:flex;flex-direction:column;gap:6px}
.form-group.full{grid-column:1/-1}
label{font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:600;color:var(--cyan);letter-spacing:.1em;text-transform:uppercase}
input,select,textarea{background:var(--bg3);border:1px solid var(--border2);border-radius:6px;color:var(--text);padding:8px 12px;font-size:13px;font-family:'JetBrains Mono',monospace;outline:none;transition:border .12s}
input:focus,select:focus,textarea:focus{border-color:var(--green);box-shadow:0 0 0 2px rgba(0,255,136,.1)}
textarea{resize:vertical;min-height:100px}
select option{background:var(--bg3)}
.hint{font-size:11px;color:var(--dim);font-family:'JetBrains Mono',monospace}

/* Alerts */
.alert{padding:11px 15px;border-radius:6px;font-size:13px;margin-bottom:16px;font-family:'JetBrains Mono',monospace}
.alert-success{background:rgba(0,255,136,.07);border:1px solid rgba(0,255,136,.2);color:var(--green)}
.alert-error  {background:rgba(255,59,59,.07);border:1px solid rgba(255,59,59,.2);color:var(--red)}
.alert-info   {background:rgba(0,212,255,.07);border:1px solid rgba(0,212,255,.2);color:var(--cyan)}
.alert-warning{background:rgba(255,215,0,.07);border:1px solid rgba(255,215,0,.2);color:var(--yellow)}

/* Filters */
.filters{display:flex;gap:8px;align-items:center;margin-bottom:14px;flex-wrap:wrap}
.filter-label{font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--dim);letter-spacing:.08em}
.filter-btn{padding:4px 11px;border-radius:4px;font-size:11px;font-weight:600;cursor:pointer;border:1px solid var(--border2);background:transparent;color:var(--muted);transition:all .12s;font-family:'JetBrains Mono',monospace;text-decoration:none;display:inline-block}
.filter-btn.active,.filter-btn:hover{background:rgba(0,255,136,.08);border-color:rgba(0,255,136,.3);color:var(--green)}

/* Tags */
.tag{display:inline-block;padding:2px 6px;border-radius:3px;font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:600;margin-left:3px}
.tag-thread{background:rgba(255,123,53,.15);color:var(--orange);border:1px solid rgba(255,123,53,.25)}
.tag-link  {background:rgba(74,158,255,.12);color:var(--fb);border:1px solid rgba(74,158,255,.2)}

/* Modal */
.modal-overlay{display:none;position:fixed;inset:0;background:rgba(0,0,0,.8);z-index:100;align-items:flex-start;justify-content:center;padding:40px 20px;overflow-y:auto;backdrop-filter:blur(2px)}
.modal-overlay.open{display:flex}
.modal{background:var(--panel);border:1px solid var(--border2);border-radius:10px;padding:26px;width:680px;max-width:96vw;box-shadow:0 0 40px rgba(0,255,136,.08)}
.modal-title{font-family:'JetBrains Mono',monospace;font-size:14px;font-weight:700;color:var(--green);margin-bottom:20px;display:flex;justify-content:space-between;align-items:center}
.modal-close{background:none;border:none;color:var(--muted);cursor:pointer;font-size:18px;line-height:1}
.modal-close:hover{color:var(--red)}

/* Import preview table */
.import-table{width:100%;border-collapse:collapse;font-size:12px;font-family:'JetBrains Mono',monospace}
.import-table th{text-align:left;padding:7px 10px;color:var(--cyan);font-size:10px;letter-spacing:.08em;text-transform:uppercase;border-bottom:1px solid var(--border2);background:rgba(0,212,255,.03)}
.import-table td{padding:7px 10px;border-bottom:1px solid var(--border);color:var(--text);vertical-align:top}
.import-table tr:hover td{background:rgba(0,255,136,.02)}
.import-table .cell-preview{max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--muted)}
.import-table .row-err td{background:rgba(255,59,59,.05);color:var(--red)}
.row-check{width:16px;height:16px;accent-color:var(--green);cursor:pointer}

/* Upload zone */
.upload-zone{border:2px dashed var(--border2);border-radius:10px;padding:40px;text-align:center;transition:all .2s;cursor:pointer;position:relative}
.upload-zone:hover,.upload-zone.drag{border-color:var(--green);background:rgba(0,255,136,.04)}
.upload-zone input[type=file]{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%;height:100%}
.upload-zone .uz-icon{font-size:36px;margin-bottom:10px}
.upload-zone .uz-label{font-family:'JetBrains Mono',monospace;font-size:13px;color:var(--muted);margin-bottom:4px}
.upload-zone .uz-hint{font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--dim)}

/* Misc */
code{background:var(--bg3);border:1px solid var(--border2);border-radius:4px;padding:1px 6px;font-family:'JetBrains Mono',monospace;font-size:12px;color:var(--orange)}
.divider{border:none;border-top:1px solid var(--border);margin:18px 0;position:relative}
.divider-label{font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--dim);background:var(--panel);padding:0 10px;position:absolute;top:-8px;left:20px;letter-spacing:.1em}
.status-dot{width:8px;height:8px;border-radius:50%;display:inline-block}
.status-dot.on{background:var(--green);box-shadow:0 0 6px var(--green);animation:pulse 2s ease-in-out infinite}

/* Collapsible dashboard sections */
.collapsible-section{background:var(--card);border:1px solid var(--border);border-radius:10px;overflow:hidden}
.collapsible-header{display:flex;align-items:center;padding:12px 16px;cursor:pointer;font-family:'JetBrains Mono',monospace;font-size:13px;font-weight:600;user-select:none;transition:background .15s}
.collapsible-header:hover{background:var(--bg3)}
.collapsible-body{padding:0 16px 16px}

/* Profile link cards */
.profile-link{display:flex;align-items:center;gap:10px;padding:8px 14px;border-radius:8px;border:1px solid var(--border2);background:var(--card);text-decoration:none;transition:border-color .15s,background .15s;min-width:160px}
.profile-link:hover{background:var(--bg3)}
.fb-link:hover{border-color:rgba(74,158,255,.35)}
.x-link:hover{border-color:rgba(231,233,234,.25)}
.web-link:hover{border-color:rgba(0,255,136,.3)}
</style>
</head>
<body>
<div class="layout" id="layout">

<!-- Sidebar -->
<aside class="sidebar">
  <div class="sidebar-logo">
    <div class="logo-name">⚙ CW_SOCIAL<span class="logo-blink"></span></div>
    <div class="logo-sub" id="sidebar-clock">loading…</div>
    <div style="font-family:'JetBrains Mono',monospace;font-size:9px;color:var(--dim);margin-bottom:6px;letter-spacing:.05em">connections — click to test</div>
    <div class="conn-indicators">
      <div class="conn-pip unk" id="hdr-pip-facebook" onclick="runHeaderTest('facebook')" title="Click to test Facebook connection" style="cursor:pointer">
        <div class="dot"></div>FB
      </div>
      <div class="conn-pip unk" id="hdr-pip-x" onclick="runHeaderTest('x')" title="Click to test X connection" style="cursor:pointer">
        <div class="dot"></div>X
      </div>
    </div>
  </div>
  <nav>
    <div class="nav-section">// overview</div>
    <a href="/" class="{{ 'active' if page=='dashboard' else '' }}">📊 dashboard</a>
    <a href="/schedule" class="{{ 'active' if page=='schedule' else '' }}">📋 all_posts</a>
    <div class="nav-section" style="color:rgba(74,158,255,.6)">//  facebook</div>
    <a href="/facebook/schedule" class="{{ 'active' if page=='fb_schedule' else '' }}" style="{{ 'color:var(--fb)' if page=='fb_schedule' else '' }}">📘 schedule</a>
    <a href="/facebook/add" class="{{ 'active' if page=='fb_add' else '' }}" style="{{ 'color:var(--fb)' if page=='fb_add' else '' }}">📘 new_post</a>
    <a href="/facebook/import" class="{{ 'active' if page=='fb_import' else '' }}" style="{{ 'color:var(--fb)' if page=='fb_import' else '' }}">📘 bulk_import</a>
    <div class="nav-section" style="color:rgba(231,233,234,.4)">// x (twitter)</div>
    <a href="/x/schedule" class="{{ 'active' if page=='x_schedule' else '' }}">🐦 schedule</a>
    <a href="/x/add" class="{{ 'active' if page=='x_add' else '' }}">🐦 new_post</a>
    <a href="/x/import" class="{{ 'active' if page=='x_import' else '' }}">🐦 bulk_import</a>
    <div class="nav-section">// config</div>
    <a href="/credentials" class="{{ 'active' if page=='credentials' else '' }}">🔐 credentials</a>
    <a href="/about" class="{{ 'active' if page=='about' else '' }}">📖 about &amp; limits</a>
  </nav>
  <div class="sidebar-footer">
    <span><span class="status-dot on"></span> &nbsp;:5050</span>
    <button class="log-toggle-btn" onclick="toggleLog()">
      📋 logs <span class="log-badge" id="logBadge"></span>
    </button>
  </div>
</aside>

<!-- Main -->
<main>
  {% if flash_msg %}
  <div class="alert alert-{{ flash_type }}">{{ flash_msg }}</div>
  {% endif %}
  {{ content }}
</main>

<!-- Log Panel -->
<div class="log-panel" id="logPanel">
  <div class="log-header">
    <div class="log-title"><span class="status-dot on"></span> activity_log</div>
    <div class="log-actions">
      <button class="log-btn" onclick="clearLog()">clear</button>
      <button class="log-btn" onclick="toggleLog()">✕</button>
    </div>
  </div>
  <div class="log-entries" id="logEntries"><div class="log-empty">// no activity yet</div></div>
</div>
</div>

<!-- Edit Modal -->
<div class="modal-overlay" id="editModal">
  <div class="modal">
    <div class="modal-title">// edit_post <button class="modal-close" onclick="closeModal('editModal')">✕</button></div>
    <form method="POST" action="/edit">
      <input type="hidden" name="id" id="edit_id">
      <div class="form-grid">
        <div class="form-group">
          <label>Platform</label>
          <select name="platform" id="edit_platform" onchange="toggleEditLink()">
            <option value="facebook">📘 Facebook</option>
            <option value="x">🐦 X</option>
          </select>
        </div>
        <div class="form-group">
          <label>Scheduled At</label>
          <input type="datetime-local" name="scheduled_at" id="edit_scheduled">
        </div>
        <div class="form-group full">
          <label>Post Text</label>
          <textarea name="text" id="edit_text" rows="5"></textarea>
        </div>
        <div class="form-group full" id="edit_link_group">
          <label>First Comment (link or text)</label>
          <input type="text" name="link" id="edit_link" placeholder="https://…">
          <div class="hint">// facebook only — posted as first comment</div>
        </div>
      </div>
      <div style="display:flex;gap:10px;margin-top:18px">
        <button type="submit" class="btn btn-primary">💾 save_changes</button>
        <button type="button" class="btn btn-ghost" onclick="closeModal('editModal')">cancel</button>
      </div>
    </form>
  </div>
</div>

<!-- Import Preview Modal -->
<div class="modal-overlay" id="importModal">
  <div class="modal" style="width:860px">
    <div class="modal-title">
      // import_preview — verify &amp; confirm
      <button class="modal-close" onclick="closeModal('importModal')">✕</button>
    </div>
    <div id="importPreviewBody"></div>
  </div>
</div>

<script>
// ── Log panel ──────────────────────────────────────────────────────────────
let logOpen = localStorage.getItem('logOpen')==='true';
let lastCount=0, errCount=0;

function toggleLog(){
  logOpen=!logOpen; localStorage.setItem('logOpen',logOpen);
  document.getElementById('layout').classList.toggle('log-open',logOpen);
  if(logOpen){errCount=0;updateBadge();fetchLogs();}
}
function clearLog(){fetch('/api/log/clear',{method:'POST'}).then(()=>{document.getElementById('logEntries').innerHTML='<div class="log-empty">// cleared</div>';lastCount=0;})}
function updateBadge(){const b=document.getElementById('logBadge');b.textContent=errCount>0?errCount:'';b.classList.toggle('show',errCount>0);}
function fetchLogs(){
  fetch('/api/logs').then(r=>r.json()).then(data=>{
    const el=document.getElementById('logEntries');
    if(!data.length){el.innerHTML='<div class="log-empty">// no activity yet</div>';return;}
    if(data.length!==lastCount){
      if(!logOpen){errCount+=data.slice(lastCount).filter(e=>e.level==='error').length;updateBadge();}
      lastCount=data.length;
      el.innerHTML=data.slice().reverse().map(e=>`<div class="log-entry ${e.level}"><span class="ts">${e.ts}</span><span class="icon">${e.icon}</span><span class="msg">${e.msg}</span></div>`).join('');
    }
  });
}
setInterval(fetchLogs,3000); fetchLogs();
if(logOpen)document.getElementById('layout').classList.add('log-open');

// ── Sidebar live clock ─────────────────────────────────────────────────────
function updateSidebarClock(){
  fetch('/api/ct_now').then(r=>r.json()).then(d=>{
    const el=document.getElementById('sidebar-clock');
    if(el){
      // Format: "Sat Mar 28 • 2:30 PM CT"
      const raw=d.ct; // "YYYY-MM-DD HH:MM"
      const dt=new Date(raw.replace(' ','T'));
      // Use Intl to format nicely in CT display
      el.textContent=d.display||raw;
    }
  });
}
setInterval(updateSidebarClock,30000); updateSidebarClock();

// ── Connection status indicators ───────────────────────────────────────────
function updateHeaderPip(platform,ok,msg){
  const pip=document.getElementById('hdr-pip-'+platform);
  if(!pip)return;
  pip.className='conn-pip '+(ok?'ok':'bad');
  pip.innerHTML='<div class="dot"></div>'+(ok?platform.toUpperCase()+' ✓':platform.toUpperCase()+' ✗');
  pip.title=msg;
}
function pollConnStatus(){
  fetch('/api/conn_status').then(r=>r.json()).then(data=>{
    for(const [plat,info] of Object.entries(data)){
      if(info.ok!==null) updateHeaderPip(plat,info.ok,info.msg);
    }
  });
}
setInterval(pollConnStatus,15000); pollConnStatus();

function runHeaderTest(platform){
  const pip=document.getElementById('hdr-pip-'+platform);
  if(pip){pip.className='conn-pip unk';pip.innerHTML='<div class="dot"></div>testing…';}
  fetch('/api/test/'+platform).then(r=>r.json()).then(data=>{
    updateHeaderPip(platform,data.ok,data.msg);
  });
}

// ── Modals ─────────────────────────────────────────────────────────────────
function closeModal(id){document.getElementById(id).classList.remove('open');}
function openEdit(id,platform,scheduled,text,link){
  document.getElementById('edit_id').value=id;
  document.getElementById('edit_platform').value=platform;
  document.getElementById('edit_scheduled').value=scheduled;
  document.getElementById('edit_text').value=text;
  document.getElementById('edit_link').value=link||'';
  toggleEditLink();
  document.getElementById('editModal').classList.add('open');
}
function toggleEditLink(){
  document.getElementById('edit_link_group').style.display=
    document.getElementById('edit_platform').value==='facebook'?'flex':'none';
}

// ── Per-platform test buttons ──────────────────────────────────────────────
function testPlatform(platform){
  const btn=document.getElementById('test-btn-'+platform);
  const res=document.getElementById('test-result-'+platform);
  const st =document.getElementById('pc-status-'+platform);
  if(btn){btn.textContent='⏳ testing…';btn.disabled=true;}
  res.style.display='none';

  // Collect any values currently in the form fields for this platform
  const fieldMap = platform==='facebook'
    ? {FB_PAGE_ACCESS_TOKEN:'inp-fb-page-access-token', FB_PAGE_ID:'inp-fb-page-id'}
    : {X_API_KEY:'inp-x-api-key', X_API_SECRET:'inp-x-api-secret',
       X_ACCESS_TOKEN:'inp-x-access-token', X_ACCESS_TOKEN_SECRET:'inp-x-access-token-secret',
       X_BEARER_TOKEN:'inp-x-bearer-token'};
  const body={};
  for(const [envKey, inputId] of Object.entries(fieldMap)){
    const el=document.getElementById(inputId);
    if(el) body[envKey]=el.value;
  }

  fetch('/api/test_live/'+platform,{
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body)
  }).then(r=>r.json()).then(data=>{
    res.textContent=(data.ok?'✅ ':'❌ ')+data.msg;
    res.className='test-result '+(data.ok?'ok':'fail');
    res.style.display='block';
    if(st){
      st.className='pc-status '+(data.ok?'ok':'bad');
      st.innerHTML='<div class="dot"></div>'+(data.ok?'connected':'error: '+data.msg.substring(0,30));
    }
    updateHeaderPip(platform,data.ok,data.msg);
    if(btn){btn.textContent='🔌 test_connection';btn.disabled=false;}
  });
}

// ── CSV Import ─────────────────────────────────────────────────────────────
let parsedImportRows=[];

function handleFileUpload(input,_ignored,forcePlatform){
  const file=input.files[0];
  if(!file)return;
  const reader=new FileReader();
  reader.onload=function(e){
    const text=e.target.result;
    const body={csv_text:text};
    if(forcePlatform) body.platform=forcePlatform;
    fetch('/api/parse_csv',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(body)
    }).then(r=>r.json()).then(data=>{
      parsedImportRows=data.rows;
      showImportPreview(data.rows,data.errors);
    });
  };
  reader.readAsText(file);
}

function showImportPreview(rows,errors){
  const modal=document.getElementById('importModal');
  const body=document.getElementById('importPreviewBody');
  let html='';
  if(errors&&errors.length){
    html+=`<div class="alert alert-warning" style="margin-bottom:14px">⚠️ ${errors.length} row(s) skipped: ${errors.join('; ')}</div>`;
  }
  if(!rows.length){
    body.innerHTML=html+'<div style="color:var(--muted);font-family:\'JetBrains Mono\',monospace;padding:20px 0">// no valid rows found</div>';
    modal.classList.add('open'); return;
  }
  html+=`<div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--muted);margin-bottom:10px">${rows.length} post(s) ready to import — uncheck any you want to skip</div>`;
  html+='<div style="overflow-x:auto;max-height:400px;overflow-y:auto"><table class="import-table"><thead><tr>';
  html+='<th><input type="checkbox" class="row-check" id="checkAll" onchange="toggleAll(this)" checked></th>';
  html+='<th>#</th><th>Platform</th><th>Scheduled</th><th>Post Preview</th><th>Comment/Thread</th></tr></thead><tbody>';
  rows.forEach((r,i)=>{
    const plat=r.platform==='facebook'?'📘 fb':'🐦 x';
    const prev=(r.text||'').substring(0,60)+(r.text&&r.text.length>60?'…':'');
    const extra=r.link?'🔗 '+r.link.substring(0,30)+'…':r.thread?'🧵 '+r.thread.length+' tweets':'—';
    html+=`<tr><td><input type="checkbox" class="row-check row-cb" data-idx="${i}" checked></td>`;
    html+=`<td style="color:var(--dim)">${i+1}</td><td>${plat}</td>`;
    html+=`<td style="white-space:nowrap">${r.scheduled_at}</td>`;
    html+=`<td class="cell-preview">${prev}</td><td class="cell-preview">${extra}</td></tr>`;
  });
  html+='</tbody></table></div>';
  html+=`<div style="display:flex;gap:10px;margin-top:18px">
    <button class="btn btn-primary" onclick="confirmImport()">✅ import selected</button>
    <button class="btn btn-ghost" onclick="closeModal('importModal')">cancel</button>
  </div>`;
  body.innerHTML=html;
  modal.classList.add('open');
}

function toggleAll(cb){document.querySelectorAll('.row-cb').forEach(c=>c.checked=cb.checked);}

function confirmImport(){
  const selected=[];
  document.querySelectorAll('.row-cb').forEach(cb=>{
    if(cb.checked) selected.push(parsedImportRows[parseInt(cb.dataset.idx)]);
  });
  fetch('/api/import_posts',{
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({posts:selected})
  }).then(r=>r.json()).then(data=>{
    closeModal('importModal');
    window.location.href='/schedule?flash=success&msg='+encodeURIComponent('Imported '+data.count+' posts');
  });
}
</script>
</body>
</html>"""

def render(page, content, flash_msg=None, flash_type="success"):
    return render_template_string(
        BASE_HTML, page=page, content=Markup(content),
        flash_msg=flash_msg, flash_type=flash_type,
    )

# ── API endpoints ─────────────────────────────────────────────────────────────

@app.route("/api/logs")
def api_logs():
    return jsonify(list(LOG_BUFFER))

@app.route("/api/log/clear", methods=["POST"])
def api_log_clear():
    LOG_BUFFER.clear()
    return jsonify({"ok": True})

@app.route("/api/post_statuses")
def api_post_statuses():
    """Returns lightweight id→status map for live UI polling."""
    posts = load_posts()
    return jsonify({p["id"]: p.get("status","pending") for p in posts})

@app.route("/api/ct_now")
def api_ct_now():
    now = ct_now()
    display = now.strftime("%a %-m/%-d • %-I:%M %p CT")
    return jsonify({"ct": now.strftime("%Y-%m-%d %H:%M:%S"), "display": display, "tz": "America/Chicago"})

@app.route("/api/conn_status")
def api_conn_status():
    return jsonify(CONN_STATUS)

@app.route("/api/fb_pages")
def api_fb_pages():
    """Fetch all Pages the current token has access to, with their page-specific tokens."""
    token = os.getenv("FB_PAGE_ACCESS_TOKEN")
    if not token:
        return jsonify({"error": "No token set"})
    try:
        r = requests.get(
            "https://graph.facebook.com/v19.0/me/accounts",
            params={"access_token": token, "fields": "id,name,access_token,category"},
        )
        data = r.json()
        if "error" in data:
            return jsonify({"error": data["error"].get("message","Unknown error")})
        return jsonify({"pages": data.get("data", [])})
    except Exception as e:
        return jsonify({"error": str(e)})

@app.route("/api/test/<platform>")
def api_test(platform):
    if platform == "x":
        ok, msg = test_x()
    elif platform == "facebook":
        ok, msg = test_facebook()
    else:
        ok, msg = False, "Unknown platform"
    return jsonify({"ok": ok, "msg": msg})

@app.route("/api/test_live/<platform>", methods=["POST"])
def api_test_live(platform):
    """Test credentials from form input without saving. Falls back to stored env for blank/sentinel fields."""
    data = request.get_json(silent=True) or {}

    def get_val(key):
        v = data.get(key, "").strip()
        # All-bullet sentinel or empty → use stored value
        if not v or all(c == "•" for c in v):
            return os.getenv(key, "")
        return v

    if platform == "x":
        keys = ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET", "X_BEARER_TOKEN"]
        missing = [k for k in keys if not get_val(k)]
        if missing:
            return jsonify({"ok": False, "msg": f"Missing: {', '.join(missing)}"})
        try:
            client = tweepy.Client(
                consumer_key=get_val("X_API_KEY"),
                consumer_secret=get_val("X_API_SECRET"),
                access_token=get_val("X_ACCESS_TOKEN"),
                access_token_secret=get_val("X_ACCESS_TOKEN_SECRET"),
                bearer_token=get_val("X_BEARER_TOKEN"),
            )
            me = client.get_me()
            return jsonify({"ok": True, "msg": f"@{me.data.username}"})
        except Exception as e:
            return jsonify({"ok": False, "msg": str(e)})

    elif platform == "facebook":
        token   = get_val("FB_PAGE_ACCESS_TOKEN")
        page_id = get_val("FB_PAGE_ID")
        if not token or not page_id:
            return jsonify({"ok": False, "msg": "Missing credentials"})
        try:
            r = requests.get(
                "https://graph.facebook.com/v19.0/me",
                params={"fields": "name,id", "access_token": token},
            )
            d = r.json()
            if "error" in d:
                raise Exception(d["error"].get("message", "API error"))
            r.raise_for_status()
            return jsonify({"ok": True, "msg": f"Connected as: {d.get('name')} (id={d.get('id')})"})
        except Exception as e:
            return jsonify({"ok": False, "msg": str(e)})

    return jsonify({"ok": False, "msg": "Unknown platform"})

@app.route("/api/parse_csv", methods=["POST"])
def api_parse_csv():
    data     = request.get_json()
    content  = data.get("csv_text", "")
    platform = data.get("platform")  # force platform if uploading platform-specific CSV
    reader   = csv.DictReader(io.StringIO(content))
    rows, errors = [], []
    for i, row in enumerate(reader, 1):
        post = parse_csv_row(row, force_platform=platform)
        if post:
            rows.append(post)
        else:
            notes = row.get("notes", "")
            errors.append(f"row {i}: missing required fields{' — ' + notes[:40] if notes else ''}")
    return jsonify({"rows": rows, "errors": errors})

@app.route("/api/import_posts", methods=["POST"])
def api_import_posts():
    data  = request.get_json()
    posts = load_posts()
    new   = data.get("posts", [])
    for p in new:
        p["id"] = next_id(posts)
        posts.append(p)
    save_posts(posts)
    log("import", f"Bulk imported {len(new)} posts")
    return jsonify({"ok": True, "count": len(new)})

@app.route("/template/facebook.csv")
def template_facebook():
    out = io.StringIO()
    w   = csv.writer(out)
    w.writerow(FB_CSV_COLUMNS)
    w.writerows(FB_CSV_ROWS)
    return Response(out.getvalue(), mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=clockworks_facebook_template.csv"})

@app.route("/template/x.csv")
def template_x():
    out = io.StringIO()
    w   = csv.writer(out)
    w.writerow(X_CSV_COLUMNS)
    w.writerows(X_CSV_ROWS)
    return Response(out.getvalue(), mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=clockworks_x_template.csv"})

# ── Page routes ───────────────────────────────────────────────────────────────

@app.route("/")
def dashboard():
    posts      = load_posts()
    fb         = sum(1 for p in posts if p.get("platform")=="facebook")
    xc         = sum(1 for p in posts if p.get("platform")=="x")
    sent       = sum(1 for p in posts if p.get("status")=="sent")
    pending    = sum(1 for p in posts if p.get("status")=="pending")
    failed     = sum(1 for p in posts if p.get("status")=="failed")
    upcoming   = sorted([p for p in posts if p.get("status")=="pending"], key=lambda p: p.get("scheduled_at",""))[:20]
    flash_msg  = request.args.get("msg")
    flash_type = request.args.get("flash","success")

    def post_row(p, back="/"):
        pl   = p.get("platform","")
        prev = (p.get("text") or "")[:60]+("…" if len(p.get("text",""))>60 else "")
        tt   = '<span class="tag tag-thread">thread</span>' if p.get("thread") else ""
        lt   = '<span class="tag tag-link">+link</span>'   if p.get("link")   else ""
        epoch = to_epoch(p.get("scheduled_at",""))
        return f"""<tr>
          <td style="font-family:'JetBrains Mono',monospace;font-size:12px;color:var(--muted);white-space:nowrap">{fmt_12h(p.get('scheduled_at',''))}</td>
          <td style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--cyan);white-space:nowrap" id="cd-{p['id']}" data-ts="{epoch}">--:--:--</td>
          <td class="preview">{prev}{tt}{lt}</td>
          <td><form method="POST" action="/post_now">
            <input type="hidden" name="id" value="{p['id']}">
            <input type="hidden" name="next" value="{back}">
            <button class="btn btn-success btn-sm">📤</button>
          </form></td></tr>"""

    fb_rows = "".join(post_row(p) for p in upcoming if p.get("platform")=="facebook")
    x_rows  = "".join(post_row(p) for p in upcoming if p.get("platform")=="x")
    fb_empty = '<tr><td colspan="4" style="color:var(--dim);padding:16px;font-family:\'JetBrains Mono\',monospace;font-size:12px">// no pending facebook posts</td></tr>'
    x_empty  = '<tr><td colspan="4" style="color:var(--dim);padding:16px;font-family:\'JetBrains Mono\',monospace;font-size:12px">// no pending x posts</td></tr>'

    content = f"""
    <div class="page-title">dashboard</div>
    <div class="breadcrumb">~/clockworks/social $ status --all</div>

    <!-- Stats -->
    <div class="stats">
      <div class="stat fb"><div class="val">{fb}</div><div class="lbl">FACEBOOK</div></div>
      <div class="stat xp"><div class="val">{xc}</div><div class="lbl">X POSTS</div></div>
      <div class="stat sent"><div class="val">{sent}</div><div class="lbl">SENT</div></div>
      <div class="stat pend"><div class="val">{pending}</div><div class="lbl">PENDING</div></div>
      <div class="stat fail"><div class="val">{failed}</div><div class="lbl">FAILED</div></div>
    </div>

    <!-- Social Profile Links -->
    <div style="display:flex;gap:12px;margin-bottom:20px;flex-wrap:wrap">
      <a href="https://x.com/ClockworksMN" target="_blank" class="profile-link x-link">
        <span style="font-size:16px">🐦</span>
        <div><div style="font-size:11px;font-weight:600;color:var(--x)">@ClockworksMN</div><div style="font-size:10px;color:var(--dim)">x.com</div></div>
        <span style="margin-left:auto;font-size:10px;color:var(--dim)">↗</span>
      </a>
      <a href="https://www.facebook.com/profile.php?id=61580475420690" target="_blank" class="profile-link fb-link">
        <span style="font-size:16px">📘</span>
        <div><div style="font-size:11px;font-weight:600;color:var(--fb)">Clockworks AI</div><div style="font-size:10px;color:var(--dim)">facebook.com</div></div>
        <span style="margin-left:auto;font-size:10px;color:var(--dim)">↗</span>
      </a>
      <a href="https://www.mnclockworks.com" target="_blank" class="profile-link web-link">
        <span style="font-size:16px">🌐</span>
        <div><div style="font-size:11px;font-weight:600;color:var(--green)">mnclockworks.com</div><div style="font-size:10px;color:var(--dim)">website</div></div>
        <span style="margin-left:auto;font-size:10px;color:var(--dim)">↗</span>
      </a>
    </div>

    <!-- Facebook Queue (collapsible) -->
    <div class="collapsible-section" id="sec-fb">
      <div class="collapsible-header" onclick="toggleSection('sec-fb')" style="border-left:3px solid rgba(74,158,255,.5)">
        <span style="color:var(--fb)">📘 Facebook</span>
        <span style="font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--dim);margin-left:8px">upcoming queue</span>
        <span class="sec-count" style="margin-left:auto;font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--fb);background:rgba(74,158,255,.1);border:1px solid rgba(74,158,255,.2);border-radius:3px;padding:1px 7px">{sum(1 for p in upcoming if p.get('platform')=='facebook')} pending</span>
        <span class="chevron" style="margin-left:10px;color:var(--dim);font-size:11px;transition:transform .2s">▶</span>
      </div>
      <div class="collapsible-body" style="display:none">
        <div class="table-wrap"><table>
          <thead><tr><th>Scheduled (CT)</th><th>Countdown</th><th>Preview</th><th>Send</th></tr></thead>
          <tbody>{fb_rows if fb_rows else fb_empty}</tbody>
        </table></div>
        <div style="padding:8px 0 4px;text-align:right">
          <a href="/facebook/schedule" style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--fb)">view full schedule →</a>
        </div>
      </div>
    </div>

    <!-- X Queue (collapsible) -->
    <div class="collapsible-section" id="sec-x" style="margin-top:12px">
      <div class="collapsible-header" onclick="toggleSection('sec-x')" style="border-left:3px solid rgba(231,233,234,.3)">
        <span style="color:var(--x)">🐦 X (Twitter)</span>
        <span style="font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--dim);margin-left:8px">upcoming queue</span>
        <span class="sec-count" style="margin-left:auto;font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--x);background:rgba(231,233,234,.07);border:1px solid rgba(231,233,234,.15);border-radius:3px;padding:1px 7px">{sum(1 for p in upcoming if p.get('platform')=='x')} pending</span>
        <span class="chevron" style="margin-left:10px;color:var(--dim);font-size:11px;transition:transform .2s">▶</span>
      </div>
      <div class="collapsible-body" style="display:none">
        <div class="table-wrap"><table>
          <thead><tr><th>Scheduled (CT)</th><th>Countdown</th><th>Preview</th><th>Send</th></tr></thead>
          <tbody>{x_rows if x_rows else x_empty}</tbody>
        </table></div>
        <div style="padding:8px 0 4px;text-align:right">
          <a href="/x/schedule" style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--x)">view full schedule →</a>
        </div>
      </div>
    </div>

    <script>
    function toggleSection(id){{
      const sec=document.getElementById(id);
      const body=sec.querySelector('.collapsible-body');
      const chev=sec.querySelector('.chevron');
      const open=body.style.display!=='none';
      body.style.display=open?'none':'block';
      chev.style.transform=open?'':'rotate(90deg)';
      try{{localStorage.setItem('dash-'+id,open?'0':'1');}}catch(e){{}}
    }}
    // Restore collapse state
    ['sec-fb','sec-x'].forEach(id=>{{
      const saved=localStorage.getItem('dash-'+id);
      if(saved==='1'){{
        const sec=document.getElementById(id);
        if(!sec)return;
        sec.querySelector('.collapsible-body').style.display='block';
        sec.querySelector('.chevron').style.transform='rotate(90deg)';
      }}
    }});

    // Live countdown timers
    function updateCountdowns(){{
      const now=Math.floor(Date.now()/1000);
      document.querySelectorAll('[data-ts]').forEach(el=>{{
        const ts=parseInt(el.dataset.ts);
        if(!ts)return;
        const diff=ts-now;
        if(diff<=0){{el.textContent='overdue';el.style.color='var(--red)';return;}}
        const h=Math.floor(diff/3600);
        const m=Math.floor((diff%3600)/60);
        const s=diff%60;
        el.textContent=(h>0?h+'h ':'')+String(m).padStart(2,'0')+'m '+String(s).padStart(2,'0')+'s';
      }});
    }}
    setInterval(updateCountdowns,1000); updateCountdowns();
    </script>"""
    return render("dashboard", content, flash_msg=flash_msg, flash_type=flash_type)


@app.route("/schedule")
def schedule_view():
    posts    = load_posts()
    pf       = request.args.get("platform","all")
    st       = request.args.get("status","all")
    filtered = sorted([p for p in posts if
        (pf=="all" or p.get("platform")==pf) and
        (st=="all" or p.get("status")==st)
    ], key=lambda p: p.get("scheduled_at",""))
    flash_msg  = request.args.get("msg")
    flash_type = request.args.get("flash","success")

    def fbtn(label, key, val, current):
        active = "active" if current==val else ""
        return f'<a href="/schedule?platform={val if key=="platform" else pf}&status={val if key=="status" else st}" class="filter-btn {active}">{label}</a>'

    rows = ""
    for p in filtered:
        pl   = p.get("platform","")
        bdg  = f'<span class="badge {pl}">{"📘 fb" if pl=="facebook" else "🐦 x"}</span>'
        stat = p.get("status","pending")
        if stat == "sending":
            sb = f'<span class="badge sending" id="status-{p["id"]}"><span class="spin">🚀</span> sending…</span>'
        elif stat == "sent":
            sb = f'<span class="badge sent" id="status-{p["id"]}">✅ sent</span>'
        elif stat == "failed":
            sb = f'<span class="badge failed" id="status-{p["id"]}">❌ failed</span>'
        else:
            sb = f'<span class="badge pending" id="status-{p["id"]}">⏳ pending</span>'
        prev = (p.get("text") or "")[:65]+("…" if len(p.get("text",""))>65 else "")
        tt   = '<span class="tag tag-thread">thread</span>' if p.get("thread") else ""
        lt   = '<span class="tag tag-link">+link</span>'   if p.get("link")   else ""
        te   = (p.get("text") or "").replace("\\","\\\\").replace("'","\\'").replace("\n","\\n").replace("\r","")
        le   = (p.get("link") or "").replace("'","\\'")
        si   = p.get("scheduled_at","").replace(" ","T")
        sbtn = f"""<form method="POST" action="/post_now" style="display:inline">
          <input type="hidden" name="id" value="{p['id']}">
          <input type="hidden" name="next" value="/schedule?platform={pf}&status={st}">
          <button class="btn btn-success btn-sm">📤</button></form>""" if stat!="sent" else ""
        row_border = "border-left:3px solid rgba(74,158,255,.55)" if pl=="facebook" else "border-left:3px solid rgba(231,233,234,.35)"
        rows += f"""<tr style="{row_border}">
          <td style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--dim)">#{p['id']}</td>
          <td>{bdg}</td>
          <td style="font-family:'JetBrains Mono',monospace;font-size:12px;color:var(--muted);white-space:nowrap">{fmt_12h(p.get('scheduled_at',''))}</td>
          <td>{sb}</td>
          <td class="preview">{prev}{tt}{lt}</td>
          <td><div class="actions">
            <button class="btn btn-cyan btn-sm" onclick="openEdit({p['id']},'{pl}','{si}','{te}','{le}')">✏️</button>
            {sbtn}
            <form method="POST" action="/delete" style="display:inline" onsubmit="return confirm('Delete post #{p['id']}?')">
              <input type="hidden" name="id" value="{p['id']}">
              <button class="btn btn-danger btn-sm">🗑️</button>
            </form>
          </div></td></tr>"""

    empty = '<tr><td colspan="6" style="color:var(--dim);padding:22px;font-family:\'JetBrains Mono\',monospace;font-size:12px">// no posts match filter</td></tr>'
    content = f"""
    <div class="page-title">schedule</div>
    <div class="breadcrumb">~/clockworks/social $ list --posts ({len(filtered)} results)</div>
    <div class="filters">
      <span class="filter-label">PLATFORM:</span>
      {fbtn("all","platform","all",pf)} {fbtn("📘 facebook","platform","facebook",pf)} {fbtn("🐦 x","platform","x",pf)}
      <span class="filter-label" style="margin-left:12px">STATUS:</span>
      {fbtn("all","status","all",st)} {fbtn("⏳ pending","status","pending",st)} {fbtn("✅ sent","status","sent",st)} {fbtn("❌ failed","status","failed",st)}
      <a href="/facebook/add" class="btn btn-fb btn-sm" style="margin-left:auto">📘 fb_post</a>
      <a href="/x/add" class="btn btn-ghost btn-sm" style="color:var(--x);border-color:rgba(231,233,234,.2);margin-left:6px">🐦 x_post</a>
    </div>
    <div class="card" style="padding:0;overflow:hidden">
      <div class="table-wrap"><table>
        <thead><tr><th>ID</th><th>Platform</th><th>Scheduled (CT)</th><th>Status</th><th>Preview</th><th>Actions</th></tr></thead>
        <tbody>{rows if rows else empty}</tbody>
      </table></div>
    </div>
    <div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--dim);margin-top:8px">
      🕐 All times are Central Time (CT) &nbsp;|&nbsp; Current CT: <span id="ct-clock">…</span>
    </div>
    <script>
    // Live status polling — updates badges without page reload
    function pollStatuses(){{
      fetch('/api/post_statuses').then(r=>r.json()).then(map=>{{
        for(const [id,status] of Object.entries(map)){{
          const el=document.getElementById('status-'+id);
          if(!el)continue;
          const cur=el.className.replace('badge ','').split(' ')[0];
          if(cur===status)continue;
          if(status==='sending'){{
            el.className='badge sending';
            el.innerHTML='<span class="spin">🚀</span> sending…';
          }} else if(status==='sent'){{
            el.className='badge sent'; el.textContent='✅ sent';
          }} else if(status==='failed'){{
            el.className='badge failed'; el.textContent='❌ failed';
          }} else {{
            el.className='badge pending'; el.textContent='⏳ pending';
          }}
        }}
      }});
    }}
    setInterval(pollStatuses, 2500);

    // CT clock
    function updateCTClock(){{
      fetch('/api/ct_now').then(r=>r.json()).then(d=>{{
        const el=document.getElementById('ct-clock');
        if(el) el.textContent=d.ct+' CT';
      }});
    }}
    setInterval(updateCTClock,10000); updateCTClock();
    </script>"""
    return render("schedule", content, flash_msg=flash_msg, flash_type=flash_type)


@app.route("/add", methods=["GET","POST"])
def add_post():
    return redirect("/facebook/add")


@app.route("/edit", methods=["POST"])
def edit_post():
    posts = load_posts()
    pid   = int(request.form.get("id",0))
    m     = next((p for p in posts if p["id"]==pid), None)
    if m:
        m["platform"]     = request.form.get("platform", m["platform"])
        m["scheduled_at"] = request.form.get("scheduled_at","").replace("T"," ")
        m["text"]         = request.form.get("text", m["text"])
        link = request.form.get("link","").strip()
        m["link"] = link or None
        save_posts(posts)
        log("save", f"Post #{pid} updated")
    return redirect("/schedule")


@app.route("/delete", methods=["POST"])
def delete_post():
    posts = load_posts()
    pid   = int(request.form.get("id",0))
    posts = [p for p in posts if p["id"]!=pid]
    save_posts(posts); log("warning", f"Post #{pid} deleted")
    return redirect("/schedule")


@app.route("/post_now", methods=["POST"])
def post_now():
    posts     = load_posts()
    pid       = int(request.form.get("id",0))
    m         = next((p for p in posts if p["id"]==pid), None)
    next_page = request.form.get("next","/")
    if not m: return redirect(next_page)
    ok, msg = execute_post(m)  # execute_post handles status writes itself
    posts   = load_posts()     # reload after execute_post wrote status
    sep = "&" if "?" in next_page else "?"
    return redirect(f"{next_page}{sep}flash={'success' if ok else 'error'}&msg={msg}")


@app.route("/import")
def import_page():
    return redirect("/facebook/import")


# ── Platform-specific schedule views ─────────────────────────────────────────

def _platform_schedule(platform, nav_key):
    posts    = load_posts()
    st       = request.args.get("status","all")
    filtered = sorted([p for p in posts if p.get("platform")==platform and
                       (st=="all" or p.get("status")==st)],
                      key=lambda p: p.get("scheduled_at",""))
    flash_msg  = request.args.get("msg")
    flash_type = request.args.get("flash","success")

    def sfbtn(label, val):
        active = "active" if st==val else ""
        return f'<a href="/{platform}/schedule?status={val}" class="filter-btn {active}">{label}</a>'

    rows = ""
    for p in filtered:
        pl   = p.get("platform","")
        stat = p.get("status","pending")
        if stat == "sending":
            sb = f'<span class="badge sending" id="status-{p["id"]}"><span class="spin">🚀</span> sending…</span>'
        elif stat == "sent":
            sb = f'<span class="badge sent" id="status-{p["id"]}">✅ sent</span>'
        elif stat == "failed":
            sb = f'<span class="badge failed" id="status-{p["id"]}">❌ failed</span>'
        else:
            sb = f'<span class="badge pending" id="status-{p["id"]}">⏳ pending</span>'
        prev = (p.get("text") or "")[:65]+("…" if len(p.get("text",""))>65 else "")
        tt   = '<span class="tag tag-thread">thread</span>' if p.get("thread") else ""
        lt   = '<span class="tag tag-link">+link</span>'   if p.get("link")   else ""
        te   = (p.get("text") or "").replace("\\","\\\\").replace("'","\\'").replace("\n","\\n").replace("\r","")
        le   = (p.get("link") or "").replace("'","\\'")
        si   = p.get("scheduled_at","").replace(" ","T")
        sbtn = f"""<form method="POST" action="/post_now" style="display:inline">
          <input type="hidden" name="id" value="{p['id']}">
          <input type="hidden" name="next" value="/{platform}/schedule?status={st}">
          <button class="btn btn-success btn-sm">📤</button></form>""" if stat!="sent" else ""
        rows += f"""<tr>
          <td style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--dim)">#{p['id']}</td>
          <td style="font-family:'JetBrains Mono',monospace;font-size:12px;color:var(--muted);white-space:nowrap">{fmt_12h(p.get('scheduled_at',''))}</td>
          <td>{sb}</td>
          <td class="preview">{prev}{tt}{lt}</td>
          <td><div class="actions">
            <button class="btn btn-cyan btn-sm" onclick="openEdit({p['id']},'{pl}','{si}','{te}','{le}')">✏️</button>
            {sbtn}
            <form method="POST" action="/delete" style="display:inline" onsubmit="return confirm('Delete post #{p['id']}?')">
              <input type="hidden" name="id" value="{p['id']}">
              <button class="btn btn-danger btn-sm">🗑️</button>
            </form>
          </div></td></tr>"""

    is_fb = platform == "facebook"
    plat_color = "var(--fb,#4a9eff)" if is_fb else "var(--x,#e7e9ea)"
    plat_label = "📘 Facebook" if is_fb else "🐦 X (Twitter)"
    add_href   = f"/{platform}/add"
    import_href = f"/{platform}/import"
    empty = f'<tr><td colspan="5" style="color:var(--dim);padding:22px;font-family:\'JetBrains Mono\',monospace;font-size:12px">// no {platform} posts match filter</td></tr>'

    content = f"""
    <div style="display:flex;align-items:center;gap:12px;margin-bottom:4px">
      <div class="page-title" style="margin-bottom:0">{plat_label} schedule</div>
      <span style="font-family:'JetBrains Mono',monospace;font-size:10px;color:{plat_color};background:rgba(128,128,128,.08);border:1px solid {plat_color}33;border-radius:4px;padding:2px 8px">{len(filtered)} post(s)</span>
    </div>
    <div class="breadcrumb">~/clockworks/social $ list --platform={platform}</div>
    <div class="filters">
      <span class="filter-label">STATUS:</span>
      {sfbtn("all","all")} {sfbtn("⏳ pending","pending")} {sfbtn("✅ sent","sent")} {sfbtn("❌ failed","failed")}
      <a href="{add_href}" class="btn btn-sm" style="margin-left:auto;{'background:rgba(74,158,255,.12);border:1px solid rgba(74,158,255,.3);color:#4a9eff' if is_fb else 'background:rgba(231,233,234,.08);border:1px solid rgba(231,233,234,.2);color:var(--x)'}">➕ new_post</a>
      <a href="{import_href}" class="btn btn-ghost btn-sm" style="margin-left:6px">📥 bulk_import</a>
    </div>
    <div class="card" style="padding:0;overflow:hidden;{'border-top:2px solid rgba(74,158,255,.4)' if is_fb else 'border-top:2px solid rgba(231,233,234,.25)'}">
      <div class="table-wrap"><table>
        <thead><tr><th>ID</th><th>Scheduled (CT)</th><th>Status</th><th>Preview</th><th>Actions</th></tr></thead>
        <tbody>{rows if rows else empty}</tbody>
      </table></div>
    </div>
    <div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--dim);margin-top:8px">
      🕐 All times are Central Time (CT) &nbsp;|&nbsp; Current CT: <span id="ct-clock">…</span>
    </div>
    <script>
    function pollStatuses(){{
      fetch('/api/post_statuses').then(r=>r.json()).then(map=>{{
        for(const [id,status] of Object.entries(map)){{
          const el=document.getElementById('status-'+id);
          if(!el)continue;
          const cur=el.className.replace('badge ','').split(' ')[0];
          if(cur===status)continue;
          if(status==='sending'){{el.className='badge sending';el.innerHTML='<span class="spin">🚀</span> sending…';}}
          else if(status==='sent'){{el.className='badge sent';el.textContent='✅ sent';}}
          else if(status==='failed'){{el.className='badge failed';el.textContent='❌ failed';}}
          else{{el.className='badge pending';el.textContent='⏳ pending';}}
        }}
      }});
    }}
    setInterval(pollStatuses,2500);
    function updateCTClock(){{
      fetch('/api/ct_now').then(r=>r.json()).then(d=>{{
        const el=document.getElementById('ct-clock');if(el)el.textContent=d.ct+' CT';
      }});
    }}
    setInterval(updateCTClock,10000);updateCTClock();
    </script>"""
    return render(nav_key, content, flash_msg=flash_msg, flash_type=flash_type)


@app.route("/facebook/schedule")
def fb_schedule():
    return _platform_schedule("facebook", "fb_schedule")


@app.route("/x/schedule")
def x_schedule():
    return _platform_schedule("x", "x_schedule")


# ── Platform-specific add post ────────────────────────────────────────────────

def _platform_add(platform, nav_key):
    flash_msg = flash_type = None
    if request.method == "POST":
        posts        = load_posts()
        scheduled_at = request.form.get("scheduled_at","").replace("T"," ")
        text         = request.form.get("text","").strip()
        link         = request.form.get("link","").strip() or None
        is_thread    = request.form.get("is_thread")=="1"
        thread       = None
        if is_thread and platform=="x":
            raw    = request.form.get("thread_text","")
            thread = [t.strip() for t in raw.strip().splitlines() if t.strip()]
            text   = thread[0] if thread else text
        post = {"id":next_id(posts),"platform":platform,"scheduled_at":scheduled_at,"text":text,"status":"pending"}
        if thread: post["thread"]=thread
        if link:   post["link"]=link
        posts.append(post); save_posts(posts)
        log("save", f"Post #{post['id']} queued — {platform} @ {scheduled_at}")
        return redirect(f"/{platform}/schedule?flash=success&msg=✅ post added")

    is_fb = platform == "facebook"
    plat_label = "📘 Facebook" if is_fb else "🐦 X (Twitter)"
    plat_color_style = "background:rgba(74,158,255,.1);border-color:rgba(74,158,255,.3);color:#4a9eff" if is_fb else "background:rgba(231,233,234,.08);border-color:rgba(231,233,234,.2);color:var(--x)"

    fb_fields = """
      <div class="form-group full" id="link_group">
        <label>First Comment (link or text)</label>
        <input type="text" name="link" placeholder="https://mnclockworks.com/…">
        <div class="hint">// goes in first comment, not post body — ideal for links to avoid reach penalty</div>
      </div>""" if is_fb else ""

    x_fields = """
      <div class="form-group full">
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer;text-transform:none;letter-spacing:0">
          <input type="checkbox" name="is_thread" value="1" id="is_thread_cb" onchange="toggleThreadBox()" style="width:16px;height:16px;accent-color:var(--green)">
          <span style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--muted)"># post as thread (multiple tweets)</span>
        </label>
      </div>
      <div class="form-group full" id="thread_text_group" style="display:none">
        <label>Thread Tweets — one per line</label>
        <textarea name="thread_text" placeholder="// tweet 1 is in Post Text above&#10;// tweet 2 — add insight&#10;// tweet 3 — CTA" rows="8"></textarea>
        <div class="hint">// each line = one tweet | first tweet goes in Post Text</div>
      </div>""" if not is_fb else ""

    x_script = """
    <script>
    function toggleThreadBox(){
      const on=document.getElementById('is_thread_cb').checked;
      document.getElementById('thread_text_group').style.display=on?'flex':'none';
    }
    """ if not is_fb else "<script>"

    content = f"""
    <div style="display:flex;align-items:center;gap:12px;margin-bottom:4px">
      <div class="page-title" style="margin-bottom:0">new {plat_label} post</div>
    </div>
    <div class="breadcrumb">~/clockworks/social $ create --platform={platform}</div>
    <div class="card" style="max-width:660px;{'border-top:2px solid rgba(74,158,255,.4)' if is_fb else 'border-top:2px solid rgba(231,233,234,.25)'}">
      <form method="POST" id="addForm">
        <div class="form-grid">
          <div class="form-group full">
            <label>Schedule Date &amp; Time (Central Time)</label>
            <input type="datetime-local" name="scheduled_at" id="scheduled_at_input" required>
            <div class="hint">// CT now: <span id="add-ct-clock">…</span></div>
          </div>
          <div class="form-group full" id="single_text_group">
            <label>Post Text</label>
            <textarea name="text" placeholder="// write your post here…" rows="6"></textarea>
          </div>
          {x_fields}
          {fb_fields}
        </div>
        <div style="margin-top:20px;display:flex;gap:10px">
          <button type="submit" class="btn btn-sm" style="{plat_color_style}">➕ add_post</button>
          <a href="/{platform}/schedule" class="btn btn-ghost">📅 view_schedule</a>
        </div>
      </form>
    </div>
    {x_script}
    fetch('/api/ct_now').then(r=>r.json()).then(d=>{{
      const el=document.getElementById('add-ct-clock');
      if(el) el.textContent=d.ct+' CT';
      const inp=document.getElementById('scheduled_at_input');
      if(inp&&!inp.value) inp.value=d.ct.substring(0,16);
    }});
    </script>"""
    return render(nav_key, content, flash_msg=flash_msg, flash_type=flash_type)


@app.route("/facebook/add", methods=["GET","POST"])
def fb_add():
    return _platform_add("facebook", "fb_add")


@app.route("/x/add", methods=["GET","POST"])
def x_add():
    return _platform_add("x", "x_add")


# ── Platform-specific bulk import ─────────────────────────────────────────────

def _platform_import(platform, nav_key):
    is_fb = platform == "facebook"
    plat_label  = "📘 Facebook" if is_fb else "🐦 X (Twitter)"
    tmpl_href   = f"/template/facebook.csv" if is_fb else "/template/x.csv"
    tmpl_name   = "facebook_template.csv" if is_fb else "x_template.csv"
    border_top  = "border-top:2px solid rgba(74,158,255,.4)" if is_fb else "border-top:2px solid rgba(231,233,234,.25)"

    if is_fb:
        col_rows = """
            <tr><td style="padding:5px 8px;color:var(--orange)">scheduled_date</td><td style="padding:5px 8px;color:var(--muted)">YYYY-MM-DD</td></tr>
            <tr><td style="padding:5px 8px;color:var(--orange)">scheduled_time</td><td style="padding:5px 8px;color:var(--muted)">HH:MM (24h, CT)</td></tr>
            <tr><td style="padding:5px 8px;color:var(--orange)">post_text</td><td style="padding:5px 8px;color:var(--muted)">Main post body</td></tr>
            <tr><td style="padding:5px 8px;color:var(--orange)">first_comment</td><td style="padding:5px 8px;color:var(--muted)">Optional link or follow-up text posted as first comment</td></tr>
            <tr><td style="padding:5px 8px;color:var(--orange)">notes</td><td style="padding:5px 8px;color:var(--muted)">Internal notes — never posted</td></tr>"""
        format_notes = """
        <div style="margin-bottom:8px"><span style="color:var(--orange)">Two-part post</span> — put main copy in <code>post_text</code> and the link in <code>first_comment</code>. Clockworks posts the link as the first comment automatically, keeping the post text clean and avoiding the reach penalty Facebook applies to posts with links in the body.</div>
        <div><span style="color:var(--orange)">notes column</span> — free text for your reference. Day #, content pillar, campaign tag — whatever helps you plan. Never posted.</div>"""
    else:
        col_rows = """
            <tr><td style="padding:5px 8px;color:var(--orange)">scheduled_date</td><td style="padding:5px 8px;color:var(--muted)">YYYY-MM-DD</td></tr>
            <tr><td style="padding:5px 8px;color:var(--orange)">scheduled_time</td><td style="padding:5px 8px;color:var(--muted)">HH:MM (24h, CT)</td></tr>
            <tr><td style="padding:5px 8px;color:var(--orange)">post_text</td><td style="padding:5px 8px;color:var(--muted)">Tweet 1 — the hook</td></tr>
            <tr><td style="padding:5px 8px;color:var(--orange)">thread_tweets</td><td style="padding:5px 8px;color:var(--muted)">Tweets 2→N, pipe-separated<br><span style="color:var(--dim)">e.g. Tweet 2|Tweet 3|CTA</span></td></tr>
            <tr><td style="padding:5px 8px;color:var(--orange)">notes</td><td style="padding:5px 8px;color:var(--muted)">Internal notes — never posted</td></tr>"""
        format_notes = """
        <div style="margin-bottom:8px"><span style="color:var(--orange)">Single tweet</span> — just fill <code>post_text</code>. Leave <code>thread_tweets</code> empty.</div>
        <div style="margin-bottom:8px"><span style="color:var(--orange)">Thread</span> — put tweet 1 (the hook) in <code>post_text</code>. Put tweets 2–N in <code>thread_tweets</code> separated by pipes: <code>Tweet 2|Tweet 3|CTA</code>. Keep each segment under 280 chars.</div>
        <div><span style="color:var(--orange)">notes column</span> — free text, never posted. Label Day #, content pillar, etc.</div>"""

    content = f"""
    <div style="display:flex;align-items:center;gap:12px;margin-bottom:4px">
      <div class="page-title" style="margin-bottom:0">{plat_label} bulk_import</div>
    </div>
    <div class="breadcrumb">~/clockworks/social $ import --platform={platform}</div>

    <div style="display:grid;grid-template-columns:1fr 1fr;gap:20px;max-width:860px">

      <div class="card" style="{border_top}">
        <div class="card-title">📥 upload CSV</div>
        <div class="upload-zone" id="uploadZone">
          <input type="file" accept=".csv" onchange="handleFileUpload(this,'platform','{platform}')"
            ondragover="this.parentElement.classList.add('drag')"
            ondragleave="this.parentElement.classList.remove('drag')"
            ondrop="this.parentElement.classList.remove('drag')">
          <div class="uz-icon">📂</div>
          <div class="uz-label">Drop CSV here or click to browse</div>
          <div class="uz-hint">// {platform}-format CSV — use the template below</div>
        </div>
        <div style="margin-top:16px">
          <a href="{tmpl_href}" class="btn btn-purple btn-sm">⬇️ {tmpl_name}</a>
        </div>
      </div>

      <div class="card" style="{border_top}">
        <div class="card-title">📋 {platform} CSV columns</div>
        <table style="width:100%;font-size:12px;font-family:'JetBrains Mono',monospace;border-collapse:collapse">
          <thead><tr>
            <th style="text-align:left;padding:5px 8px;color:var(--cyan);font-size:10px;border-bottom:1px solid var(--border2)">Column</th>
            <th style="text-align:left;padding:5px 8px;color:var(--cyan);font-size:10px;border-bottom:1px solid var(--border2)">Description</th>
          </tr></thead>
          <tbody>{col_rows}</tbody>
        </table>
      </div>
    </div>

    <div class="card" style="max-width:860px">
      <div class="card-title">📖 format notes</div>
      <div style="font-size:13px;color:var(--muted);line-height:1.8;font-family:'JetBrains Mono',monospace">
        {format_notes}
      </div>
    </div>"""
    return render(nav_key, content)


@app.route("/facebook/import")
def fb_import():
    return _platform_import("facebook", "fb_import")


@app.route("/x/import")
def x_import():
    return _platform_import("x", "x_import")


@app.route("/credentials", methods=["GET","POST"])
def credentials():
    flash_msg = flash_type = None
    if request.method == "POST":
        platform = request.form.get("platform_target","")
        all_keys = (["FB_PAGE_ACCESS_TOKEN","FB_PAGE_ID"] if platform=="facebook"
                    else ["X_API_KEY","X_API_SECRET","X_ACCESS_TOKEN","X_ACCESS_TOKEN_SECRET","X_BEARER_TOKEN"] if platform=="x"
                    else ["FB_PAGE_ACCESS_TOKEN","FB_PAGE_ID","X_API_KEY","X_API_SECRET","X_ACCESS_TOKEN","X_ACCESS_TOKEN_SECRET","X_BEARER_TOKEN"])
        updates = {k: request.form.get(k,"").strip() for k in all_keys
                   if request.form.get(k,"").strip() and not all(c=="•" for c in request.form.get(k,"").strip())}
        if updates:
            write_env(updates)
            ts = datetime.now().strftime("%H:%M:%S")
            log("save", f"Saved {len(updates)} credential(s) for {platform or 'all'}")
            if platform in ("facebook","x"):
                CRED_SAVED_AT[platform] = ts
            else:
                CRED_SAVED_AT["facebook"] = ts
                CRED_SAVED_AT["x"] = ts
            return redirect(f"/credentials?autotest={platform or 'all'}&saved={platform or 'all'}&ts={ts}")
        else:
            flash_msg="// no values entered"; flash_type="info"

    env = read_env()

    def status_html(platform_id):
        return f'<div class="pc-status unk" id="pc-status-{platform_id}"><div class="dot"></div>not tested</div>'

    def saved_badge(platform_id):
        ts = CRED_SAVED_AT.get(platform_id)
        if ts:
            return f'<span style="font-family:\'JetBrains Mono\',monospace;font-size:10px;color:var(--green)">💾 saved {ts}</span>'
        return ''

    FIELD_PLACEHOLDERS = {
        'FB_PAGE_ACCESS_TOKEN': 'Enter Page Access Token here',
        'FB_PAGE_ID':           'Enter Page ID here',
        'X_API_KEY':            'Enter API Key here',
        'X_API_SECRET':         'Enter API Secret here',
        'X_ACCESS_TOKEN':       'Enter Access Token here',
        'X_ACCESS_TOKEN_SECRET':'Enter Access Token Secret here',
        'X_BEARER_TOKEN':       'Enter Bearer Token here',
    }
    FIELD_INPUT_IDS = {
        'FB_PAGE_ACCESS_TOKEN': 'inp-fb-page-access-token',
        'FB_PAGE_ID':           'inp-fb-page-id',
        'X_API_KEY':            'inp-x-api-key',
        'X_API_SECRET':         'inp-x-api-secret',
        'X_ACCESS_TOKEN':       'inp-x-access-token',
        'X_ACCESS_TOKEN_SECRET':'inp-x-access-token-secret',
        'X_BEARER_TOKEN':       'inp-x-bearer-token',
    }

    def field_row(key, label):
        current = env.get(key,"")
        is_set  = bool(current)
        fstatus = (f'<span class="field-set">✓ set</span>' if is_set
                   else f'<span class="field-unset">✗ not set</span>')
        sentinel = "•" * len(current) if is_set else ""
        placeholder = FIELD_PLACEHOLDERS.get(key, f'Enter {label} here')
        input_id = FIELD_INPUT_IDS.get(key, key.lower())
        val_attr = f'value="{sentinel}" data-sentinel="{sentinel}"' if is_set else 'data-sentinel=""'
        return f"""<div class="pc-field">
          <label>{label} {fstatus}</label>
          <input type="password" id="{input_id}" name="{key}" {val_attr} placeholder="{placeholder}" autocomplete="off"
            onfocus="if(this.value===this.dataset.sentinel)this.value=''"
            onblur="if(this.value==='')this.value=this.dataset.sentinel" {'data-was-set="1"' if is_set else ""}>
        </div>"""

    fb_card = f"""
    <div class="platform-card fb-card">
      <div class="pc-header fb">
        <div class="pc-title fb">📘 Facebook Page API</div>
        {status_html('facebook')}
      </div>
      <div class="pc-body">
        <ol class="pc-steps">
          <li><span class="step-num">01</span>Go to <a href="https://developers.facebook.com/apps" target="_blank">developers.facebook.com/apps</a> → Create App → Business</li>
          <li><span class="step-num">02</span>Add <strong>Pages API</strong> product → open <strong>Graph API Explorer</strong></li>
          <li><span class="step-num">03</span>Select your app → <strong>Generate Access Token</strong></li>
          <li><span class="step-num">04</span>Add permissions: <code>pages_manage_posts</code> + <code>pages_read_engagement</code></li>
          <li><span class="step-num">05</span>Copy token → <code>FB_PAGE_ACCESS_TOKEN</code></li>
          <li><span class="step-num">06</span>Facebook Page → About → bottom of page → <code>FB_PAGE_ID</code></li>
        </ol>
        <div class="pc-warning yellow">
          ⚠️ You need a <strong>Page Access Token</strong> with the right permissions — a plain User token won't work.<br><br>
          <strong>Required permissions (add all 3 in Graph API Explorer before generating token):</strong><br>
          &nbsp;&nbsp;→ <code>pages_manage_posts</code><br>
          &nbsp;&nbsp;→ <code>pages_read_engagement</code><br>
          &nbsp;&nbsp;→ <code>pages_show_list</code><br><br>
          Once your User token has those permissions, paste it below → click <strong>📋 fetch_my_pages</strong> → select your page → it auto-fills the correct Page Token + ID → click Save.
        </div>
        <form method="POST">
          <input type="hidden" name="platform_target" value="facebook">
          <div class="pc-fields">
            {field_row('FB_PAGE_ACCESS_TOKEN','User or Page Access Token')}
            {field_row('FB_PAGE_ID','Page ID')}
          </div>
          <div class="pc-actions">
            <button type="submit" class="btn btn-fb btn-sm">💾 save</button>
            <button type="button" class="btn btn-ghost btn-sm" id="test-btn-facebook" onclick="testPlatform('facebook')">🔌 test_connection</button>
            <button type="button" class="btn btn-ghost btn-sm" id="fetch-pages-btn" onclick="fetchFBPages()" style="color:#c084fc;border-color:rgba(192,132,252,.25)">📋 fetch_my_pages</button>
            {saved_badge('facebook')}
          </div>
          <div id="fb-pages-result" style="margin-top:10px;display:none"></div>
        </form>
        <div class="test-result" id="test-result-facebook"></div>
      </div>
    </div>"""

    x_card = f"""
    <div class="platform-card x-card">
      <div class="pc-header x">
        <div class="pc-title x">🐦 X (Twitter) API v2</div>
        {status_html('x')}
      </div>
      <div class="pc-body">
        <ol class="pc-steps">
          <li><span class="step-num">01</span>Go to <a href="https://developer.twitter.com/en/portal/dashboard" target="_blank">developer.twitter.com</a> → Create Project + App</li>
          <li><span class="step-num">02</span>App → Settings → permissions → <strong>Read and Write</strong></li>
          <li><span class="step-num">03</span>Keys and Tokens tab → <strong>API Key + Secret</strong></li>
          <li><span class="step-num">04</span>Generate → <strong>Access Token + Secret</strong></li>
          <li><span class="step-num">05</span>Copy <strong>Bearer Token</strong> from same page</li>
        </ol>
        <div class="pc-warning cyan">ℹ️ Free tier (Basic) = ~1,500 tweets/month — enough for this campaign.</div>
        <form method="POST">
          <input type="hidden" name="platform_target" value="x">
          <div class="pc-fields">
            {field_row('X_API_KEY','API Key')}
            {field_row('X_API_SECRET','API Secret')}
            {field_row('X_ACCESS_TOKEN','Access Token')}
            {field_row('X_ACCESS_TOKEN_SECRET','Access Token Secret')}
            {field_row('X_BEARER_TOKEN','Bearer Token')}
          </div>
          <div class="pc-actions">
            <button type="submit" class="btn btn-ghost btn-sm" style="color:var(--x);border-color:rgba(231,233,234,.2)">💾 save</button>
            <button type="button" class="btn btn-ghost btn-sm" id="test-btn-x" onclick="testPlatform('x')">🔌 test_connection</button>
            {saved_badge('x')}
          </div>
        </form>
        <div class="test-result" id="test-result-x"></div>
      </div>
    </div>"""

    autotest   = request.args.get("autotest","")
    saved_plat = request.args.get("saved","")
    saved_ts   = request.args.get("ts","")
    if not flash_msg:
        if saved_plat and saved_ts:
            flash_msg  = f"✅ Credentials saved at {saved_ts} — running connection test…"
            flash_type = "success"

    content = f"""
    <div class="page-title">credentials</div>
    <div class="breadcrumb">~/clockworks/social $ config --setup</div>
    <div class="platform-cards">{fb_card}{x_card}</div>
    <script>
    // Restore cached status badges on load
    fetch('/api/conn_status').then(r=>r.json()).then(data=>{{
      for(const [plat,info] of Object.entries(data)){{
        if(info.ok===null)continue;
        const st=document.getElementById('pc-status-'+plat);
        if(st){{
          st.className='pc-status '+(info.ok?'ok':'bad');
          st.innerHTML='<div class="dot"></div>'+(info.ok?'connected':'error');
        }}
      }}
    }});

    // Auto-test if credentials were just saved
    const autotest = '{autotest}';
    if(autotest==='facebook'||autotest==='all') setTimeout(()=>testPlatform('facebook'),400);
    if(autotest==='x'||autotest==='all')        setTimeout(()=>testPlatform('x'),800);

    // Fetch Pages helper — gets page-specific tokens via /me/accounts
    function fetchFBPages(){{
      const res=document.getElementById('fb-pages-result');
      const btn=document.getElementById('fetch-pages-btn');
      res.style.display='block';
      res.style.background='rgba(0,212,255,.06)';
      res.style.border='1px solid rgba(0,212,255,.2)';
      res.style.borderRadius='6px';
      res.style.padding='12px';
      res.innerHTML='<span style="font-family:\'JetBrains Mono\',monospace;font-size:12px;color:var(--cyan)"><span class="spin" style="display:inline-block;animation:spin 1s linear infinite">⚙</span> &nbsp;Contacting Facebook API…</span>';
      if(btn){{btn.disabled=true;btn.textContent='⏳ fetching…';btn.style.opacity='0.6';}}
      fetch('/api/fb_pages').then(r=>r.json()).then(data=>{{
        if(btn){{btn.disabled=false;btn.textContent='📋 fetch_my_pages';btn.style.opacity='1';}}
        if(data.error){{
          res.style.background='rgba(255,59,59,.08)';
          res.style.border='1px solid rgba(255,59,59,.25)';
          res.innerHTML=`<div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--red)">
            ❌ <strong>API error:</strong> ${{data.error}}<br><br>
            <span style="color:var(--muted)">Fix: In Graph API Explorer, add all 3 permissions before generating your token:<br>
            &nbsp;&nbsp;→ <span style="color:var(--orange)">pages_manage_posts</span><br>
            &nbsp;&nbsp;→ <span style="color:var(--orange)">pages_read_engagement</span><br>
            &nbsp;&nbsp;→ <span style="color:var(--orange)">pages_show_list</span><br>
            Then paste the new token above, save it, and try fetch_my_pages again.</span>
          </div>`;
          return;
        }}
        const pages=data.pages;
        if(!pages||!pages.length){{
          res.style.background='rgba(255,215,0,.07)';
          res.style.border='1px solid rgba(255,215,0,.2)';
          res.innerHTML='<div style="font-family:\'JetBrains Mono\',monospace;font-size:11px;color:var(--yellow)">⚠️ Token is valid but no Pages were found. Make sure you admin at least one Facebook Page and that your token has <span style="color:var(--orange)">pages_show_list</span>.</div>';
          return;
        }}
        res.style.background='transparent';
        res.style.border='none';
        res.style.padding='0';
        let html='<div style="font-family:\'JetBrains Mono\',monospace;font-size:11px;color:var(--green);margin-bottom:10px">✅ Found '+pages.length+' page(s) — click the one you want to post as:</div>';
        pages.forEach(p=>{{
          // Escape token for use in onclick attr
          const safeTok=p.access_token.replace(/'/g,"\\'");
          const safeName=p.name.replace(/'/g,"\\'");
          html+=`<div style="display:flex;align-items:center;gap:10px;padding:10px 12px;border:1px solid var(--border2);border-radius:6px;margin-bottom:6px;background:var(--bg3);transition:border-color .15s" onmouseover="this.style.borderColor='rgba(74,158,255,.4)'" onmouseout="this.style.borderColor='var(--border2)'">
            <div style="flex:1">
              <div style="font-family:'JetBrains Mono',monospace;font-size:12px;color:var(--text);font-weight:600">${{p.name}}</div>
              <div style="font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--dim);margin-top:2px">id: ${{p.id}} · ${{p.category||'Page'}}</div>
            </div>
            <button type="button" class="btn btn-fb btn-sm" onclick="selectFBPage('${{p.id}}','${{safeTok}}','${{safeName}}')">✅ use this page</button>
          </div>`;
        }});
        res.innerHTML=html;
      }}).catch(e=>{{
        if(btn){{btn.disabled=false;btn.textContent='📋 fetch_my_pages';btn.style.opacity='1';}}
        res.style.background='rgba(255,59,59,.08)';
        res.style.border='1px solid rgba(255,59,59,.25)';
        res.innerHTML=`<div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--red)">❌ Request failed: ${{e}}</div>`;
      }});
    }}

    function selectFBPage(id, token, name){{
      const tokenInput = document.querySelector('input[name="FB_PAGE_ACCESS_TOKEN"]');
      const idInput    = document.querySelector('input[name="FB_PAGE_ID"]');
      if(tokenInput) tokenInput.value = token;
      if(idInput)    idInput.value    = id;
      // Visual confirmation
      document.getElementById('fb-pages-result').innerHTML=
        `<div style="background:rgba(0,255,136,.08);border:1px solid rgba(0,255,136,.2);border-radius:6px;padding:12px;font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--green)">
          ✅ <strong>${{name}}</strong> selected (id=${{id}})<br>
          <span style="color:var(--muted)">Token + ID filled in above. Click <strong style="color:var(--green)">💾 save</strong> to store and auto-test.</span>
        </div>`;
    }}
    </script>"""
    return render("credentials", content, flash_msg=flash_msg, flash_type=flash_type)


@app.route("/about")
def about():
    content = """
    <div class="page-title">about &amp; rate limits</div>
    <div class="breadcrumb">~/clockworks/social $ info --all</div>

    <!-- Rate Limits -->
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:20px;max-width:900px;margin-bottom:20px">

      <div class="card" style="border-top:2px solid rgba(74,158,255,.4)">
        <div class="card-title" style="color:var(--fb)">📘 Facebook Rate Limits</div>
        <table style="width:100%;font-family:'JetBrains Mono',monospace;font-size:12px;border-collapse:collapse">
          <tbody>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">Posts per day</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right"><strong>~5</strong> recommended</td>
            </tr>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">API calls / hour</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right"><strong>200</strong></td>
            </tr>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">Graph API rate</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right"><strong>200 calls/hr</strong> per token</td>
            </tr>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">Optimal cadence</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right">1–2× / day</td>
            </tr>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">Best posting times</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right">Tue–Thu, 9AM–1PM CT</td>
            </tr>
            <tr>
              <td style="padding:8px 6px;color:var(--muted)">Token expiry</td>
              <td style="padding:8px 6px;color:var(--orange);text-align:right">~60 days — rotate!</td>
            </tr>
          </tbody>
        </table>
        <div style="margin-top:12px;padding:10px;background:rgba(74,158,255,.06);border:1px solid rgba(74,158,255,.15);border-radius:6px;font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--muted)">
          ⚠️ Posting more than 5×/day can trigger Facebook's spam detection. For the 90-day campaign, 1 post/day is sustainable and algorithm-friendly.
        </div>
      </div>

      <div class="card" style="border-top:2px solid rgba(231,233,234,.25)">
        <div class="card-title" style="color:var(--x)">🐦 X (Twitter) Rate Limits</div>
        <table style="width:100%;font-family:'JetBrains Mono',monospace;font-size:12px;border-collapse:collapse">
          <tbody>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">Free tier (Basic)</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right"><strong>1,500 tweets/mo</strong></td>
            </tr>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">Write calls / 15 min</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right"><strong>50</strong> (Basic)</td>
            </tr>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">Posts per day (safe)</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right"><strong>~10</strong></td>
            </tr>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">Thread tweets</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right">Count as 1 call each</td>
            </tr>
            <tr style="border-bottom:1px solid var(--border2)">
              <td style="padding:8px 6px;color:var(--muted)">Best posting times</td>
              <td style="padding:8px 6px;color:var(--text);text-align:right">Weekdays 7–9AM, noon CT</td>
            </tr>
            <tr>
              <td style="padding:8px 6px;color:var(--muted)">90-day budget</td>
              <td style="padding:8px 6px;color:var(--green);text-align:right">~50/day available</td>
            </tr>
          </tbody>
        </table>
        <div style="margin-top:12px;padding:10px;background:rgba(231,233,234,.05);border:1px solid rgba(231,233,234,.12);border-radius:6px;font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--muted)">
          ℹ️ Basic tier = 1,500 writes/month. At 1 post/day that's only 90 tweets for 90 days — well within budget. A 5-tweet thread counts as 5 writes.
        </div>
      </div>
    </div>

    <!-- How It Works -->
    <div class="card" style="max-width:900px;margin-bottom:20px">
      <div class="card-title">⚙ how Clockworks Social works</div>
      <div style="font-family:'JetBrains Mono',monospace;font-size:13px;color:var(--muted);line-height:1.9">
        <div style="margin-bottom:12px">
          <span style="color:var(--cyan)">1. scheduler loop</span> — A background thread wakes every 60 seconds and checks <code>posts.json</code> for any posts where <code>scheduled_at ≤ now (CT)</code> and <code>status == pending</code>.
        </div>
        <div style="margin-bottom:12px">
          <span style="color:var(--cyan)">2. staggered firing</span> — Facebook posts fire first (t=0s), X posts fire 17 seconds later to avoid simultaneous API calls. Each platform fires in its own thread.
        </div>
        <div style="margin-bottom:12px">
          <span style="color:var(--cyan)">3. status lifecycle</span> — Posts transition: <code>pending → sending → sent</code> (or <code>failed</code>). The dashboard polls every 2.5s so you see the 🚀 animation live.
        </div>
        <div style="margin-bottom:12px">
          <span style="color:var(--cyan)">4. Facebook posting</span> — Uses <code>POST /me/feed</code> with the Page Access Token. If a <code>first_comment</code> is set, it's posted immediately after via <code>POST /{post_id}/comments</code>.
        </div>
        <div style="margin-bottom:12px">
          <span style="color:var(--cyan)">5. X threads</span> — Thread tweets are posted sequentially using Tweepy's <code>create_tweet(reply_settings)</code>, each replying to the previous. Tweet 1 is the root.
        </div>
        <div>
          <span style="color:var(--cyan)">6. data storage</span> — All posts are stored in <code>posts.json</code> in the same folder. Credentials live in <code>.env</code>. Both are local-only — nothing is sent to any external service beyond the social APIs.
        </div>
      </div>
    </div>

    <!-- Troubleshooting -->
    <div class="card" style="max-width:900px">
      <div class="card-title">🔧 troubleshooting</div>
      <div style="font-family:'JetBrains Mono',monospace;font-size:12px;line-height:1.8">

        <div style="margin-bottom:16px;padding:12px;border:1px solid var(--border2);border-radius:6px">
          <div style="color:var(--orange);font-weight:600;margin-bottom:6px">❌ Facebook: "OAuthException" or "#200 permissions"</div>
          <div style="color:var(--muted)">Your token is missing required permissions. Go to Graph API Explorer → select your app → add all 3 permissions: <code>pages_manage_posts</code> + <code>pages_read_engagement</code> + <code>pages_show_list</code> → regenerate token → paste in Credentials → Fetch My Pages → Save.</div>
        </div>

        <div style="margin-bottom:16px;padding:12px;border:1px solid var(--border2);border-radius:6px">
          <div style="color:var(--orange);font-weight:600;margin-bottom:6px">❌ Facebook: "global ID not allowed"</div>
          <div style="color:var(--muted)">You're using a Page ID from outside your token's context. Use Fetch My Pages to get the correct page-specific token and ID pair. Do not manually copy a Page ID from Facebook's About page.</div>
        </div>

        <div style="margin-bottom:16px;padding:12px;border:1px solid var(--border2);border-radius:6px">
          <div style="color:var(--orange);font-weight:600;margin-bottom:6px">❌ Facebook token expired</div>
          <div style="color:var(--muted)">Page Access Tokens expire after ~60 days. Regenerate in Graph API Explorer with the same 3 permissions, paste the new token, and Fetch My Pages again. Consider converting to a long-lived token via the Graph API token exchange.</div>
        </div>

        <div style="margin-bottom:16px;padding:12px;border:1px solid var(--border2);border-radius:6px">
          <div style="color:var(--orange);font-weight:600;margin-bottom:6px">❌ X: "453 — access level insufficient"</div>
          <div style="color:var(--muted)">Your app only has Read access. Go to developer.twitter.com → your app → Settings → User authentication settings → set permissions to <strong>Read and Write</strong>. Then regenerate your Access Token + Secret (Read-only tokens can't be upgraded — you must regenerate).</div>
        </div>

        <div style="margin-bottom:16px;padding:12px;border:1px solid var(--border2);border-radius:6px">
          <div style="color:var(--orange);font-weight:600;margin-bottom:6px">⚠️ Posts not firing at scheduled time</div>
          <div style="color:var(--muted)">1) Make sure the app is running — the scheduler only runs while web.py is active. 2) Check the time zone — all times are stored and compared in Central Time. 3) Check the Logs panel for errors. 4) If the scheduled time passed while the app was off, the post will fire within 60 seconds of restart.</div>
        </div>

        <div style="margin-bottom:16px;padding:12px;border:1px solid var(--border2);border-radius:6px">
          <div style="color:var(--orange);font-weight:600;margin-bottom:6px">⚠️ "sending" badge stuck, post never completes</div>
          <div style="color:var(--muted)">The API call is hanging. Check your internet connection and API credentials. You can manually send any post using the 📤 button. Restart web.py if the scheduler thread appears frozen.</div>
        </div>

        <div style="padding:12px;border:1px solid var(--border2);border-radius:6px">
          <div style="color:var(--orange);font-weight:600;margin-bottom:6px">⚠️ CSV import — rows skipped</div>
          <div style="color:var(--muted)">Required fields: <code>scheduled_date</code>, <code>scheduled_time</code>, <code>post_text</code>. Date must be <code>YYYY-MM-DD</code>, time must be <code>HH:MM</code> (24h). Use the platform-specific template download to ensure correct column names. Open CSVs in a text editor if Excel reformat dates automatically.</div>
        </div>
      </div>
    </div>"""
    return render("about", content)


@app.route("/favicon.ico")
def favicon():
    return "", 204


if __name__ == "__main__":
    import webbrowser
    log("info", "Clockworks Social started on :5050")

    # Start background post scheduler
    sched_thread = threading.Thread(target=_scheduler_loop, daemon=True)
    sched_thread.start()

    threading.Timer(0.8, lambda: webbrowser.open("http://localhost:5050")).start()
    print(f"\n⚙  Clockworks Social — Web GUI")
    print(f"   http://localhost:5050")
    print(f"   Current CT: {ct_now_str()}\n")
    app.run(host="127.0.0.1", port=5050, debug=False)
