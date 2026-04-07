#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════╗
║       Clockworks Social — Campaign Tool      ║
║       Facebook + X Automation for 90-Day     ║
╚══════════════════════════════════════════════╝
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests
import schedule
import tweepy
from dotenv import load_dotenv
from rich import box
from rich.columns import Columns
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

# ── Setup ────────────────────────────────────────────────────────────────────

load_dotenv()
BASE_DIR = Path(__file__).parent
SCHEDULE_FILE = BASE_DIR / "posts.json"

custom_theme = Theme(
    {
        "brand": "bold #C4834A",
        "navy": "bold #5B7FBB",
        "success": "bold green",
        "error": "bold red",
        "warning": "bold yellow",
        "muted": "dim white",
        "fb": "bold #1877F2",
        "x": "bold white",
    }
)
console = Console(theme=custom_theme)

# ── Helpers ──────────────────────────────────────────────────────────────────

def banner():
    console.print()
    console.print(Panel.fit(
        "[brand]🕰️  Clockworks Social[/brand]\n"
        "[muted]90-Day Campaign Manager — Facebook + X[/muted]",
        border_style="#C4834A",
        padding=(0, 2),
    ))
    console.print()


def log(emoji: str, msg: str, style: str = "white"):
    ts = datetime.now().strftime("%H:%M:%S")
    console.print(f"[muted]{ts}[/muted]  {emoji}  [{style}]{msg}[/{style}]")


def load_posts() -> list[dict]:
    if not SCHEDULE_FILE.exists():
        return []
    with open(SCHEDULE_FILE) as f:
        return json.load(f)


def save_posts(posts: list[dict]):
    with open(SCHEDULE_FILE, "w") as f:
        json.dump(posts, f, indent=2)
    log("💾", "Schedule saved.", "success")


def next_id(posts: list[dict]) -> int:
    return max((p["id"] for p in posts), default=0) + 1


# ── API Clients ──────────────────────────────────────────────────────────────

def get_x_client() -> Optional[tweepy.Client]:
    keys = ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET", "X_BEARER_TOKEN"]
    missing = [k for k in keys if not os.getenv(k)]
    if missing:
        log("❌", f"Missing X env vars: {', '.join(missing)}", "error")
        return None
    return tweepy.Client(
        consumer_key=os.getenv("X_API_KEY"),
        consumer_secret=os.getenv("X_API_SECRET"),
        access_token=os.getenv("X_ACCESS_TOKEN"),
        access_token_secret=os.getenv("X_ACCESS_TOKEN_SECRET"),
        bearer_token=os.getenv("X_BEARER_TOKEN"),
        wait_on_rate_limit=True,
    )


def get_fb_creds() -> tuple[Optional[str], Optional[str]]:
    token = os.getenv("FB_PAGE_ACCESS_TOKEN")
    page_id = os.getenv("FB_PAGE_ID")
    if not token or not page_id:
        log("❌", "Missing FB_PAGE_ACCESS_TOKEN or FB_PAGE_ID", "error")
        return None, None
    return token, page_id


# ── Post Execution ────────────────────────────────────────────────────────────

def post_to_x(text: str, thread: list[str] = None) -> bool:
    """Post a single tweet or thread to X."""
    client = get_x_client()
    if not client:
        return False
    try:
        if thread:
            log("🐦", f"Posting X thread ({len(thread)} tweets)…", "x")
            prev_id = None
            for i, tweet_text in enumerate(thread, 1):
                kwargs = {"text": tweet_text}
                if prev_id:
                    kwargs["reply_settings"] = "mentionedUsers"
                    kwargs["in_reply_to_tweet_id"] = prev_id
                resp = client.create_tweet(**kwargs)
                prev_id = resp.data["id"]
                log("  ✅", f"Tweet {i}/{len(thread)} posted (id={prev_id})", "success")
                if i < len(thread):
                    time.sleep(1)
        else:
            log("🐦", "Posting to X…", "x")
            resp = client.create_tweet(text=text)
            log("✅", f"X post live! id={resp.data['id']}", "success")
        return True
    except tweepy.TweepyException as e:
        log("❌", f"X error: {e}", "error")
        return False


def post_to_facebook(text: str, link: str = None) -> bool:
    """Post to Facebook page feed. If link provided, posts it as first comment."""
    token, page_id = get_fb_creds()
    if not token:
        return False

    url = f"https://graph.facebook.com/v19.0/{page_id}/feed"
    payload = {"message": text, "access_token": token}
    log("📘", "Posting to Facebook…", "fb")

    try:
        r = requests.post(url, data=payload)
        r.raise_for_status()
        post_id = r.json()["id"]
        log("✅", f"Facebook post live! id={post_id}", "success")

        if link:
            log("🔗", "Adding link as first comment…", "muted")
            comment_url = f"https://graph.facebook.com/v19.0/{post_id}/comments"
            cr = requests.post(comment_url, data={"message": link, "access_token": token})
            cr.raise_for_status()
            log("✅", "Link comment posted.", "success")

        return True
    except requests.HTTPError as e:
        log("❌", f"Facebook error: {e.response.text}", "error")
        return False


def execute_post(post: dict) -> bool:
    platform = post.get("platform", "").lower()
    text = post.get("text", "")
    link = post.get("link")
    thread = post.get("thread")  # list of strings for X threads

    if platform == "x":
        return post_to_x(text, thread=thread)
    elif platform == "facebook":
        return post_to_facebook(text, link=link)
    else:
        log("❓", f"Unknown platform: {platform}", "warning")
        return False


# ── Schedule Views ────────────────────────────────────────────────────────────

def view_schedule(filter_platform: str = None, upcoming_only: bool = False):
    posts = load_posts()
    if not posts:
        console.print("[muted]No posts scheduled yet.[/muted]")
        return

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    table = Table(
        show_header=True,
        header_style="bold #C4834A",
        box=box.ROUNDED,
        border_style="#1C2333",
        expand=True,
    )
    table.add_column("ID", style="muted", width=4)
    table.add_column("Platform", width=10)
    table.add_column("Scheduled", width=17)
    table.add_column("Status", width=9)
    table.add_column("Preview", ratio=1)

    for p in posts:
        pid = str(p["id"])
        platform = p.get("platform", "?")
        scheduled = p.get("scheduled_at", "")
        status = p.get("status", "pending")
        text = p.get("text", "")
        thread = p.get("thread")

        if filter_platform and platform.lower() != filter_platform.lower():
            continue
        if upcoming_only and (status == "sent" or scheduled < now_str):
            continue

        plat_style = "[fb]📘 Facebook[/fb]" if platform.lower() == "facebook" else "[x]🐦 X[/x]"
        if status == "sent":
            status_str = "[success]✅ sent[/success]"
        elif status == "failed":
            status_str = "[error]❌ failed[/error]"
        else:
            status_str = "[warning]⏳ pending[/warning]"

        preview = " / ".join(thread)[:80] if thread else text[:80]
        if len(preview) == 80:
            preview += "…"

        table.add_row(pid, plat_style, scheduled, status_str, preview)

    console.print(table)
    console.print(f"[muted]{len(posts)} total posts in schedule.[/muted]")


# ── Add / Edit Posts ──────────────────────────────────────────────────────────

def add_post():
    console.print(Panel("[brand]➕ Add New Post[/brand]", border_style="#C4834A"))

    platform = Prompt.ask("Platform", choices=["facebook", "x"], default="facebook")
    scheduled_at = Prompt.ask("Scheduled date/time (YYYY-MM-DD HH:MM)", default=datetime.now().strftime("%Y-%m-%d %H:%M"))

    is_thread = False
    if platform == "x":
        is_thread = Confirm.ask("Is this a thread?", default=False)

    link = None
    thread = None
    text = ""

    if is_thread:
        console.print("[muted]Enter tweets one at a time. Empty line to finish.[/muted]")
        thread = []
        i = 1
        while True:
            t = Prompt.ask(f"Tweet {i}")
            if not t:
                break
            thread.append(t)
            i += 1
        text = thread[0] if thread else ""
    else:
        text = Prompt.ask("Post text")
        if platform == "facebook":
            link = Prompt.ask("Link to post as first comment (leave blank if none)", default="")
            link = link.strip() or None

    posts = load_posts()
    post = {
        "id": next_id(posts),
        "platform": platform,
        "scheduled_at": scheduled_at,
        "text": text,
        "status": "pending",
    }
    if thread:
        post["thread"] = thread
    if link:
        post["link"] = link

    posts.append(post)
    save_posts(posts)
    log("✨", f"Post #{post['id']} added for {scheduled_at}.", "success")


def edit_post():
    view_schedule()
    post_id = IntPrompt.ask("Enter post ID to edit")
    posts = load_posts()
    match = next((p for p in posts if p["id"] == post_id), None)
    if not match:
        log("❌", f"Post #{post_id} not found.", "error")
        return

    console.print(Panel(f"[brand]✏️  Editing Post #{post_id}[/brand]", border_style="#C4834A"))
    console.print(f"[muted]Current text:[/muted] {match.get('text','')}")
    console.print(f"[muted]Current scheduled_at:[/muted] {match.get('scheduled_at','')}")

    new_text = Prompt.ask("New text (Enter to keep)", default=match.get("text", ""))
    new_time = Prompt.ask("New scheduled_at (Enter to keep)", default=match.get("scheduled_at", ""))
    new_link = Prompt.ask("New link (Enter to keep, 'none' to clear)", default=match.get("link") or "")

    match["text"] = new_text
    match["scheduled_at"] = new_time
    match["link"] = new_link.strip() if new_link.lower() != "none" else None

    if match.get("thread"):
        if Confirm.ask("Edit thread tweets?", default=False):
            console.print("[muted]Enter tweets one at a time. Empty line to finish.[/muted]")
            thread = []
            i = 1
            while True:
                default_val = match["thread"][i - 1] if i - 1 < len(match["thread"]) else ""
                t = Prompt.ask(f"Tweet {i}", default=default_val)
                if not t:
                    break
                thread.append(t)
                i += 1
            match["thread"] = thread
            match["text"] = thread[0] if thread else match["text"]

    save_posts(posts)
    log("✅", f"Post #{post_id} updated.", "success")


def delete_post():
    view_schedule()
    post_id = IntPrompt.ask("Enter post ID to delete")
    posts = load_posts()
    original_len = len(posts)
    posts = [p for p in posts if p["id"] != post_id]
    if len(posts) == original_len:
        log("❌", f"Post #{post_id} not found.", "error")
        return
    if Confirm.ask(f"Really delete post #{post_id}?", default=False):
        save_posts(posts)
        log("🗑️", f"Post #{post_id} deleted.", "warning")


# ── Post Now ──────────────────────────────────────────────────────────────────

def post_now():
    view_schedule()
    post_id = IntPrompt.ask("Enter post ID to send now")
    posts = load_posts()
    match = next((p for p in posts if p["id"] == post_id), None)
    if not match:
        log("❌", f"Post #{post_id} not found.", "error")
        return

    console.print(Panel(
        f"[brand]Platform:[/brand] {match['platform']}\n"
        f"[brand]Text:[/brand] {match.get('text','')[:200]}",
        title="📤 Post Preview",
        border_style="#C4834A",
    ))

    if Confirm.ask("Send this post now?", default=False):
        ok = execute_post(match)
        match["status"] = "sent" if ok else "failed"
        match["sent_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save_posts(posts)


# ── Test Connections ──────────────────────────────────────────────────────────

def test_connections():
    console.print(Panel("[brand]🔌 Testing API Connections[/brand]", border_style="#C4834A"))

    # Test X
    log("🐦", "Testing X connection…", "x")
    client = get_x_client()
    if client:
        try:
            me = client.get_me()
            log("✅", f"X connected as @{me.data.username}", "success")
        except Exception as e:
            log("❌", f"X auth failed: {e}", "error")
    else:
        log("⚠️", "X credentials not configured.", "warning")

    # Test Facebook
    log("📘", "Testing Facebook connection…", "fb")
    token, page_id = get_fb_creds()
    if token:
        try:
            r = requests.get(
                f"https://graph.facebook.com/v19.0/{page_id}",
                params={"fields": "name,fan_count", "access_token": token},
            )
            r.raise_for_status()
            data = r.json()
            fans = data.get("fan_count", "?")
            log("✅", f"Facebook connected: {data.get('name')} ({fans} followers)", "success")
        except Exception as e:
            log("❌", f"Facebook auth failed: {e}", "error")
    else:
        log("⚠️", "Facebook credentials not configured.", "warning")


# ── Auto-Scheduler ────────────────────────────────────────────────────────────

def run_scheduler():
    console.print(Panel(
        "[brand]🗓️  Auto-Scheduler Running[/brand]\n"
        "[muted]Checks every minute. Press Ctrl+C to stop.[/muted]",
        border_style="#C4834A",
    ))

    def check_and_post():
        posts = load_posts()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        due = [p for p in posts if p.get("status") == "pending" and p.get("scheduled_at", "") <= now_str]
        if due:
            log("⏰", f"{len(due)} post(s) due now.", "brand")
        for post in due:
            log("📤", f"Firing post #{post['id']} ({post['platform']})…", "brand")
            ok = execute_post(post)
            post["status"] = "sent" if ok else "failed"
            post["sent_at"] = now_str
        if due:
            save_posts(posts)

    schedule.every(1).minutes.do(check_and_post)
    check_and_post()  # run immediately on start

    try:
        while True:
            schedule.run_pending()
            time.sleep(10)
    except KeyboardInterrupt:
        log("🛑", "Scheduler stopped.", "warning")


# ── Import from Calendar Markdown ─────────────────────────────────────────────

def import_from_markdown():
    """
    Import posts from the calendar markdown files (month1/2/3).
    Looks for lines like:
      - Facebook: [time] text
      - X: [time] text
    Simplified — user can refine.
    """
    console.print(Panel(
        "[brand]📥 Import from Calendar Markdown[/brand]\n"
        "[muted]Point to a calendar-month*.md file to bulk-import posts.[/muted]",
        border_style="#C4834A",
    ))
    file_path = Prompt.ask("Path to markdown file", default="../docs/calendar-month1.md")
    path = Path(file_path) if os.path.isabs(file_path) else BASE_DIR / file_path

    if not path.exists():
        log("❌", f"File not found: {path}", "error")
        return

    console.print(f"[muted]Parsing {path.name}…[/muted]")
    posts = load_posts()
    added = 0

    with open(path) as f:
        content = f.read()

    import re
    # Match day headers like "### Day 1 — Tuesday, April 1"
    day_blocks = re.split(r"(?=### Day \d+)", content)

    for block in day_blocks:
        day_match = re.search(r"### Day (\d+) — \w+, (\w+ \d+)", block)
        if not day_match:
            continue
        day_num = day_match.group(1)
        date_str = day_match.group(2)  # e.g. "April 1"
        # Parse date — assume 2026
        try:
            date = datetime.strptime(f"{date_str} 2026", "%B %d %Y")
        except ValueError:
            continue

        # Extract Facebook posts
        fb_sections = re.findall(
            r"\*\*Facebook.*?(?:9:00 AM|11:00 AM|10:00 AM).*?\*\*(.*?)(?=\*\*X \(Twitter\)|---|\Z)",
            block, re.DOTALL
        )
        for section in fb_sections:
            # Grab first substantial paragraph as text
            lines = [l.strip() for l in section.strip().splitlines() if l.strip() and not l.startswith("#")]
            text_lines = [l for l in lines if not l.startswith("🔗") and not l.startswith("💬") and not l.startswith(">")]
            text = " ".join(text_lines[:6])
            if not text:
                continue

            time_match = re.search(r"(9:00 AM|11:00 AM|10:00 AM)", block)
            post_time = "09:00" if time_match and "9:00" in time_match.group() else "11:00" if time_match and "11:00" in time_match.group() else "10:00"
            scheduled_at = date.strftime(f"%Y-%m-%d {post_time}")

            posts.append({
                "id": next_id(posts),
                "platform": "facebook",
                "scheduled_at": scheduled_at,
                "text": text[:500],
                "status": "pending",
            })
            added += 1

        # Extract X posts
        x_sections = re.findall(
            r"\*\*X \(Twitter\).*?8:30 AM.*?\*\*(.*?)(?=---|\*\*Facebook|\Z)",
            block, re.DOTALL
        )
        for section in x_sections:
            lines = [l.strip() for l in section.strip().splitlines() if l.strip() and not l.startswith("#")]
            text_lines = [l for l in lines if not l.startswith("🔗") and not l.startswith("💬")]
            text = " ".join(text_lines[:3])
            if not text:
                continue

            scheduled_at = date.strftime("%Y-%m-%d 08:30")
            posts.append({
                "id": next_id(posts),
                "platform": "x",
                "scheduled_at": scheduled_at,
                "text": text[:280],
                "status": "pending",
            })
            added += 1

    save_posts(posts)
    log("✅", f"Imported {added} posts from {path.name}.", "success")
    log("💡", "Review and clean up with 'Edit a post' before posting.", "warning")


# ── Credentials Setup ─────────────────────────────────────────────────────────

CRED_GUIDE = {
    "facebook": {
        "emoji": "📘",
        "title": "Facebook Page API",
        "vars": ["FB_PAGE_ACCESS_TOKEN", "FB_PAGE_ID"],
        "steps": [
            ("1", "Go to", "https://developers.facebook.com/apps"),
            ("2", "Click [brand]Create App[/brand] → choose [brand]Business[/brand] type"),
            ("3", "Add the [brand]Pages API[/brand] product to your app"),
            ("4", "Go to [brand]Tools → Graph API Explorer[/brand]"),
            ("5", "Select your app, then click [brand]Generate Access Token[/brand]"),
            ("6", "Set permissions: [brand]pages_manage_posts[/brand], [brand]pages_read_engagement[/brand]"),
            ("7", "Copy the token — this is your [brand]FB_PAGE_ACCESS_TOKEN[/brand]"),
            ("8", "Your [brand]FB_PAGE_ID[/brand]: go to your Facebook Page → About → scroll to the bottom for Page ID"),
            ("⚠️ ", "Page tokens expire. For permanent use, generate a [brand]long-lived token[/brand] via the token debugger tool.", None),
        ],
    },
    "x": {
        "emoji": "🐦",
        "title": "X (Twitter) API v2",
        "vars": ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET", "X_BEARER_TOKEN"],
        "steps": [
            ("1", "Go to", "https://developer.twitter.com/en/portal/dashboard"),
            ("2", "Click [brand]+ Create Project[/brand], then create an App inside it"),
            ("3", "Under your App → [brand]Settings[/brand] → set [brand]App permissions[/brand] to [brand]Read and Write[/brand]"),
            ("4", "Go to [brand]Keys and Tokens[/brand] tab"),
            ("5", "[brand]API Key and Secret[/brand] → these are X_API_KEY and X_API_SECRET"),
            ("6", "Click [brand]Generate[/brand] under Access Token and Secret → X_ACCESS_TOKEN and X_ACCESS_TOKEN_SECRET"),
            ("7", "[brand]Bearer Token[/brand] is also on this page → X_BEARER_TOKEN"),
            ("⚠️ ", "Free tier (Basic) allows ~1,500 tweets/month. More than enough for this campaign.", None),
        ],
    },
}


def setup_credentials():
    console.print()
    console.print(Panel(
        "[brand]🔐 Credentials Setup[/brand]\n"
        "[muted]This wizard explains where to get your API keys,\n"
        "then saves them directly to your .env file.[/muted]",
        border_style="#C4834A",
        padding=(0, 2),
    ))

    env_path = BASE_DIR / ".env"

    def read_env() -> dict:
        vals = {}
        if env_path.exists():
            with open(env_path) as f:
                for line in f:
                    line = line.strip()
                    if "=" in line and not line.startswith("#"):
                        k, _, v = line.partition("=")
                        vals[k.strip()] = v.strip()
        return vals

    def write_env(vals: dict):
        lines = []
        # Preserve comments from .env.example
        example = BASE_DIR / ".env.example"
        if example.exists():
            with open(example) as f:
                for line in f:
                    stripped = line.strip()
                    if stripped.startswith("#") or not stripped:
                        lines.append(line.rstrip())
                    else:
                        k = stripped.split("=")[0]
                        lines.append(f"{k}={vals.get(k, '')}")
        else:
            for k, v in vals.items():
                lines.append(f"{k}={v}")
        with open(env_path, "w") as f:
            f.write("\n".join(lines) + "\n")

    # Choose platform
    choice = Prompt.ask(
        "\nWhich platform do you want to set up?",
        choices=["facebook", "x", "both"],
        default="both",
    )
    platforms = ["facebook", "x"] if choice == "both" else [choice]
    env_vals = read_env()

    for platform in platforms:
        guide = CRED_GUIDE[platform]
        console.print()
        console.print(Panel(
            f"[brand]{guide['emoji']} {guide['title']}[/brand]",
            border_style="#1C2333",
        ))

        # Show step-by-step instructions
        table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
        table.add_column("Step", style="brand", width=4)
        table.add_column("Instruction")
        for step, label, url in guide["steps"]:
            if url:
                table.add_row(step, f"{label}\n  [underline cyan]{url}[/underline cyan]")
            else:
                table.add_row(step, label)
        console.print(table)

        if not Confirm.ask(f"\nReady to enter your {guide['title']} credentials?", default=True):
            continue

        for var in guide["vars"]:
            current = env_vals.get(var, "")
            masked = f"{'*' * (len(current) - 4)}{current[-4:]}" if len(current) > 8 else ("(set)" if current else "(not set)")
            new_val = Prompt.ask(
                f"  [brand]{var}[/brand] [muted][current: {masked}][/muted]\n  Enter value (Enter to keep)",
                default=current,
                password=True,
            )
            if new_val:
                env_vals[var] = new_val

    write_env(env_vals)
    log("💾", ".env file updated.", "success")
    load_dotenv(override=True)  # reload immediately

    # Auto-test after saving
    if Confirm.ask("\nTest connections now?", default=True):
        test_connections()


# ── Stats ─────────────────────────────────────────────────────────────────────

def show_stats():
    posts = load_posts()
    if not posts:
        console.print("[muted]No posts yet.[/muted]")
        return

    fb = [p for p in posts if p.get("platform") == "facebook"]
    x  = [p for p in posts if p.get("platform") == "x"]
    sent = [p for p in posts if p.get("status") == "sent"]
    pending = [p for p in posts if p.get("status") == "pending"]
    failed = [p for p in posts if p.get("status") == "failed"]

    grid = Table.grid(padding=(0, 4))
    grid.add_column()
    grid.add_column()

    def stat_panel(title, value, color):
        return Panel(f"[{color}]{value}[/{color}]", title=title, border_style=color, width=18)

    console.print(Columns([
        stat_panel("📘 Facebook", len(fb), "#1877F2"),
        stat_panel("🐦 X Posts", len(x), "white"),
        stat_panel("✅ Sent", len(sent), "green"),
        stat_panel("⏳ Pending", len(pending), "yellow"),
        stat_panel("❌ Failed", len(failed), "red"),
    ]))


# ── Main Menu ─────────────────────────────────────────────────────────────────

MENU_ITEMS = [
    ("1", "📅  View full schedule",         "view_schedule"),
    ("2", "📋  View upcoming only",          "upcoming"),
    ("3", "📊  Campaign stats",              "stats"),
    ("─", None, None),
    ("4", "➕  Add a post",                 "add"),
    ("5", "✏️   Edit a post",               "edit"),
    ("6", "🗑️   Delete a post",             "delete"),
    ("─", None, None),
    ("7", "📤  Post now (manual send)",      "post_now"),
    ("8", "🗓️   Run auto-scheduler",         "scheduler"),
    ("─", None, None),
    ("9", "📥  Import from calendar .md",   "import"),
    ("10", "🔌  Test API connections",       "test"),
    ("11", "🔐  Setup / update credentials", "creds"),
    ("─", None, None),
    ("q", "👋  Quit",                       "quit"),
]


def print_menu():
    console.print()
    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    table.add_column("Key", style="brand", width=4)
    table.add_column("Action")
    for key, label, _ in MENU_ITEMS:
        if key == "─":
            table.add_row("", "[muted]──────────────────────────────[/muted]")
        else:
            table.add_row(key, label)
    console.print(table)


def main():
    banner()
    show_stats()

    while True:
        print_menu()
        choice = Prompt.ask("[brand]>[/brand]").strip().lower()

        if choice == "1":
            view_schedule()
        elif choice == "2":
            view_schedule(upcoming_only=True)
        elif choice == "3":
            show_stats()
        elif choice == "4":
            add_post()
        elif choice == "5":
            edit_post()
        elif choice == "6":
            delete_post()
        elif choice == "7":
            post_now()
        elif choice == "8":
            run_scheduler()
        elif choice == "9":
            import_from_markdown()
        elif choice == "10":
            test_connections()
        elif choice == "11":
            setup_credentials()
        elif choice == "q":
            console.print("\n[brand]👋  See you next time. Keep building.[/brand]\n")
            sys.exit(0)
        else:
            log("❓", "Unknown option. Try again.", "warning")


if __name__ == "__main__":
    main()
