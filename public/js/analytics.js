// analytics.js — engagement panel (dashboard) + full analytics page

import { db } from "./firebase-init.js";
import {
  collection, doc, query, orderBy, limit, getDocs, addDoc, setDoc,
  onSnapshot, serverTimestamp,
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-firestore.js";

// ── Activity log writer (mirrors Python fslog format) ─────────────────────────
const ICONS = { info:"ℹ️", success:"✅", error:"❌", warning:"⚠️", send:"📤", save:"💾" };
async function fslog(level, msg) {
  try {
    await addDoc(collection(db, "social_logs"), {
      ts:    serverTimestamp(),
      level,
      icon:  ICONS[level] || "•",
      msg,
    });
  } catch (e) {
    console.warn("fslog write failed:", e);
  }
}

// ── Helpers ───────────────────────────────────────────────────────────────────
function fmtNum(n) {
  if (n == null || isNaN(n)) return "—";
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + "M";
  if (n >= 1_000)     return (n / 1_000).toFixed(1) + "K";
  return String(n);
}

function fmtDelta(n) {
  if (n == null || isNaN(n) || n === 0) return "";
  const sign  = n > 0 ? "▲" : "▼";
  const color = n > 0 ? "var(--green)" : "var(--red)";
  return `<span style="color:${color};font-size:10px;margin-left:5px;vertical-align:middle">${sign}${fmtNum(Math.abs(n))}</span>`;
}

function engRate(impressions, engagements) {
  if (!impressions || !engagements) return "—";
  return ((engagements / impressions) * 100).toFixed(2) + "%";
}

function tsToDate(ts) {
  if (!ts) return null;
  if (ts.toDate) return ts.toDate();
  return new Date(ts);
}

function fmtTs(ts) {
  const d = tsToDate(ts);
  if (!d) return "—";
  return d.toLocaleString("en-US", {
    month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
    timeZone: "America/Chicago",
  }) + " CT";
}

function escHtml(s) {
  return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}

// ── Firestore reads ───────────────────────────────────────────────────────────
async function getLatestSnapshots() {
  const [fbSnap, xSnap] = await Promise.all([
    getDocs(query(collection(db, "analytics_fb_snapshots"), orderBy("fetched_at", "desc"), limit(2))),
    getDocs(query(collection(db, "analytics_x_snapshots"),  orderBy("fetched_at", "desc"), limit(2))),
  ]);
  const fbDocs = fbSnap.docs.map(d => d.data());
  const xDocs  = xSnap.docs.map(d => d.data());
  return { fb: fbDocs[0]||null, fbPrev: fbDocs[1]||null, x: xDocs[0]||null, xPrev: xDocs[1]||null };
}

async function getSnapshotHistory(platform, n) {
  const col = platform === "fb" ? "analytics_fb_snapshots" : "analytics_x_snapshots";
  const snap = await getDocs(query(collection(db, col), orderBy("fetched_at", "desc"), limit(n)));
  return snap.docs.map(d => d.data()).reverse(); // oldest → newest
}

async function getPostMetrics(platform, n = 15) {
  const col = platform === "fb" ? "analytics_fb_posts" : "analytics_x_tweets";
  const snap = await getDocs(query(collection(db, col), orderBy("impressions", "desc"), limit(n)));
  return snap.docs.map(d => ({ id: d.id, ...d.data() }));
}

// ── Engagement metric tile ────────────────────────────────────────────────────
function metricTile(label, value, color) {
  return `<div style="background:var(--bg3);border:1px solid var(--border);border-radius:6px;padding:9px 11px">
    <div style="font-family:'JetBrains Mono',monospace;font-size:9px;color:var(--dim);text-transform:uppercase;letter-spacing:.07em;margin-bottom:5px">${label}</div>
    <div style="font-family:'JetBrains Mono',monospace;font-size:16px;font-weight:700;color:${color};line-height:1">${value}</div>
  </div>`;
}

// ── Dashboard engagement panel ────────────────────────────────────────────────
let _refreshing = false;

export async function renderEngagementPanel() {
  const el = document.getElementById("engagement-panel");
  if (!el) return;

  el.innerHTML = `<div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--dim);padding:16px 0">Loading engagement data…</div>`;

  try {
    const { fb, fbPrev, x, xPrev } = await getLatestSnapshots();

    const fbDelta = (fb && fbPrev) ? (fb.page_fans - fbPrev.page_fans) : null;
    const xDelta  = (x && xPrev)   ? (x.followers_count - xPrev.followers_count) : null;
    const ts      = fmtTs((fb || x)?.fetched_at);
    const tsLabel = (fb || x) ? `Updated ${ts}` : "awaiting first run";

    el.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px">
        <div class="card-title" style="margin-bottom:0">// Engagement</div>
        <div style="display:flex;align-items:center;gap:10px">
          <span style="font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--dim)">${tsLabel}</span>
          <button id="eng-refresh-btn" class="btn btn-ghost btn-sm">↺ Refresh</button>
        </div>
      </div>
      <div class="two-col-grid" style="gap:14px">
        ${fb ? renderFBCard(fb, fbDelta) : emptyCard("Facebook")}
        ${x  ? renderXCard(x, xDelta)   : emptyCard("X")}
      </div>`;

  } catch (e) {
    el.innerHTML = `<div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--red);padding:12px 0">Engagement data unavailable — analytics may not have run yet.</div>`;
    console.error("Engagement panel:", e);
  }
}

function renderFBCard(fb, delta) {
  const er = engRate(fb.reach_week, fb.engaged_week);
  return `
    <div style="background:var(--panel);border:1px solid rgba(74,158,255,.25);border-radius:10px;overflow:hidden">
      <div style="background:rgba(74,158,255,.07);padding:12px 16px;border-bottom:1px solid rgba(74,158,255,.15);display:flex;align-items:center;justify-content:space-between">
        <div style="font-family:'JetBrains Mono',monospace;font-size:12px;font-weight:700;color:var(--fb);display:flex;align-items:center;gap:7px">
          <img src="facebook-logo.png" style="width:13px;height:13px;object-fit:contain;vertical-align:middle"> Facebook
        </div>
        <div style="text-align:right">
          <div style="font-family:'JetBrains Mono',monospace;font-size:22px;font-weight:700;color:var(--fb);text-shadow:0 0 12px rgba(74,158,255,.35);line-height:1">
            ${fmtNum(fb.page_fans)}${fmtDelta(delta)}
          </div>
          <div style="font-family:'JetBrains Mono',monospace;font-size:9px;color:var(--muted);margin-top:2px">followers</div>
        </div>
      </div>
      <div style="padding:14px 16px;display:grid;grid-template-columns:1fr 1fr;gap:8px">
        ${metricTile("Weekly Reach",    fmtNum(fb.reach_week),   "var(--cyan)")}
        ${metricTile("Engaged / Wk",    fmtNum(fb.engaged_week), "var(--green)")}
        ${metricTile("New Fans / Wk",   fmtNum(fb.fan_adds_week),"var(--yellow)")}
        ${metricTile("Engagement Rate", er,                      "var(--orange)")}
      </div>
    </div>`;
}

function renderXCard(x, delta) {
  return `
    <div style="background:var(--panel);border:1px solid rgba(231,233,234,.15);border-radius:10px;overflow:hidden">
      <div style="background:rgba(231,233,234,.04);padding:12px 16px;border-bottom:1px solid rgba(231,233,234,.1);display:flex;align-items:center;justify-content:space-between">
        <div style="font-family:'JetBrains Mono',monospace;font-size:12px;font-weight:700;color:var(--x);display:flex;align-items:center;gap:7px">
          <img src="x-logo.png" style="width:11px;height:11px;object-fit:contain;vertical-align:middle;filter:invert(1)"> X
        </div>
        <div style="text-align:right">
          <div style="font-family:'JetBrains Mono',monospace;font-size:22px;font-weight:700;color:var(--x);line-height:1">
            ${fmtNum(x.followers_count)}${fmtDelta(delta)}
          </div>
          <div style="font-family:'JetBrains Mono',monospace;font-size:9px;color:var(--muted);margin-top:2px">followers</div>
        </div>
      </div>
      <div style="padding:14px 16px;display:grid;grid-template-columns:1fr 1fr;gap:8px">
        ${metricTile("Following",     fmtNum(x.following_count), "var(--cyan)")}
        ${metricTile("Total Tweets",  fmtNum(x.tweet_count),     "var(--green)")}
        ${metricTile("Listed",        fmtNum(x.listed_count),    "var(--yellow)")}
        ${metricTile("Handle",        "@" + (x.username || "—"), "var(--muted)")}
      </div>
    </div>`;
}

function emptyCard(name) {
  const isFb    = name === "Facebook";
  const border  = isFb ? "rgba(74,158,255,.25)"  : "rgba(231,233,234,.15)";
  const headerBg = isFb ? "rgba(74,158,255,.07)" : "rgba(231,233,234,.04)";
  const color    = isFb ? "var(--fb)"            : "var(--x)";
  const logo = isFb
    ? `<img src="facebook-logo.png" style="width:13px;height:13px;object-fit:contain;vertical-align:middle"> Facebook`
    : `<img src="x-logo.png" style="width:11px;height:11px;object-fit:contain;vertical-align:middle;filter:invert(1)"> X`;
  const tiles = isFb
    ? [["Weekly Reach","—","var(--cyan)"],["Engaged / Wk","—","var(--green)"],["New Fans / Wk","—","var(--yellow)"],["Engagement Rate","—","var(--orange)"]]
    : [["Following","—","var(--cyan)"],["Total Tweets","—","var(--green)"],["Listed","—","var(--yellow)"],["Handle","—","var(--muted)"]];
  return `
    <div style="background:var(--panel);border:1px solid ${border};border-radius:10px;overflow:hidden;opacity:.55">
      <div style="background:${headerBg};padding:12px 16px;border-bottom:1px solid ${border};display:flex;align-items:center;justify-content:space-between">
        <div style="font-family:'JetBrains Mono',monospace;font-size:12px;font-weight:700;color:${color};display:flex;align-items:center;gap:7px">${logo}</div>
        <div style="text-align:right">
          <div style="font-family:'JetBrains Mono',monospace;font-size:22px;font-weight:700;color:${color};line-height:1">—</div>
          <div style="font-family:'JetBrains Mono',monospace;font-size:9px;color:var(--muted);margin-top:2px">followers</div>
        </div>
      </div>
      <div style="padding:14px 16px;display:grid;grid-template-columns:1fr 1fr;gap:8px">
        ${tiles.map(([l, v, c]) => metricTile(l, v, c)).join("")}
      </div>
      <div style="padding:6px 16px 10px;font-family:'JetBrains Mono',monospace;font-size:9px;color:var(--dim)">awaiting first scheduler analytics run</div>
    </div>`;
}

// ── Analytics page ────────────────────────────────────────────────────────────
let _analyticsRange  = 24; // hours — 24 or 168 (7d)
let _analyticsInited = false;

export async function renderAnalyticsPage() {
  const el = document.getElementById("analytics-container");
  if (!el) return;

  el.innerHTML = `
    <div style="display:flex;align-items:center;gap:10px;margin-bottom:20px">
      <div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--dim)">Range:</div>
      <button class="filter-btn ${_analyticsRange===24?'active':''}" id="ana-range-24">24 hours</button>
      <button class="filter-btn ${_analyticsRange===168?'active':''}" id="ana-range-7d">7 days</button>
      <button id="ana-refresh" class="btn btn-ghost btn-sm" style="margin-left:auto">↺ Refresh</button>
    </div>
    <div id="ana-body"><div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--dim);padding:20px 0">Loading…</div></div>`;

  document.getElementById("ana-range-24")?.addEventListener("click", () => { _analyticsRange = 24;  renderAnalyticsPage(); });
  document.getElementById("ana-range-7d")?.addEventListener("click", () => { _analyticsRange = 168; renderAnalyticsPage(); });
  document.getElementById("ana-refresh")?.addEventListener("click", renderAnalyticsPage);

  await buildAnalyticsBody();
}

async function buildAnalyticsBody() {
  const el = document.getElementById("ana-body");
  if (!el) return;

  try {
    const n = _analyticsRange;
    const [fbHistory, xHistory, fbPosts, xTweets] = await Promise.all([
      getSnapshotHistory("fb", n),
      getSnapshotHistory("x",  n),
      getPostMetrics("fb", 15),
      getPostMetrics("x",  15),
    ]);

    el.innerHTML = `
      <div class="two-col-grid" style="gap:16px;margin-bottom:20px">
        <div class="card"><div class="card-title">// Follower Growth</div><canvas id="chart-followers" height="160"></canvas></div>
        <div class="card"><div class="card-title">// Weekly Reach — Facebook</div><canvas id="chart-reach" height="160"></canvas></div>
      </div>
      <div class="card" style="margin-bottom:16px"><div class="card-title">// X Follower Trend</div><canvas id="chart-x-followers" height="120"></canvas></div>
      <div class="card" style="margin-bottom:16px">
        <div class="card-title">// Top Facebook Posts</div>
        ${postTable(fbPosts, "fb")}
      </div>
      <div class="card">
        <div class="card-title">// Top X / Tweets</div>
        ${postTable(xTweets, "x")}
      </div>`;

    // Give DOM a tick before drawing charts
    requestAnimationFrame(() => {
      drawFollowerChart(fbHistory, xHistory);
      drawReachChart(fbHistory);
      drawXFollowerChart(xHistory);
    });

  } catch (e) {
    el.innerHTML = `<div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--red);padding:12px">Failed to load analytics: ${escHtml(String(e))}</div>`;
    console.error("Analytics page:", e);
  }
}

// ── Charts ────────────────────────────────────────────────────────────────────
const CHART_DEFAULTS = {
  responsive: true,
  maintainAspectRatio: true,
  animation: { duration: 400 },
  plugins: {
    legend: { labels: { color: "#6e8094", font: { family: "'JetBrains Mono', monospace", size: 11 } } },
    tooltip: { backgroundColor: "#131a22", borderColor: "#1e2d3d", borderWidth: 1,
                titleColor: "#c9d1d9", bodyColor: "#6e8094",
                titleFont: { family: "'JetBrains Mono', monospace", size: 11 },
                bodyFont:  { family: "'JetBrains Mono', monospace", size: 11 } },
  },
  scales: {
    x: { ticks: { color: "#3d5166", font: { family: "'JetBrains Mono', monospace", size: 10 }, maxTicksLimit: 8 },
         grid: { color: "rgba(30,45,61,.6)" } },
    y: { ticks: { color: "#3d5166", font: { family: "'JetBrains Mono', monospace", size: 10 } },
         grid: { color: "rgba(30,45,61,.6)" } },
  },
};

function snapshotLabels(snaps) {
  return snaps.map(s => {
    const d = tsToDate(s.fetched_at);
    if (!d) return "";
    return d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", timeZone: "America/Chicago" });
  });
}

let _charts = {};

function destroyChart(id) {
  if (_charts[id]) { _charts[id].destroy(); delete _charts[id]; }
}

function drawFollowerChart(fb, x) {
  const canvas = document.getElementById("chart-followers");
  if (!canvas || !window.Chart) return;
  destroyChart("followers");

  // Align by position (both start hourly, may have different lengths)
  const len    = Math.max(fb.length, x.length);
  const labels = (fb.length >= x.length ? fb : x).map(s => {
    const d = tsToDate(s.fetched_at);
    return d ? d.toLocaleString("en-US", { month:"short",day:"numeric",hour:"numeric",timeZone:"America/Chicago" }) : "";
  });

  _charts["followers"] = new window.Chart(canvas, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "FB Followers",
          data: fb.map(s => s.page_fans || 0),
          borderColor: "#4a9eff", backgroundColor: "rgba(74,158,255,.08)",
          tension: 0.3, pointRadius: 2, borderWidth: 2, fill: true,
        },
        {
          label: "X Followers",
          data: x.map(s => s.followers_count || 0),
          borderColor: "#e7e9ea", backgroundColor: "rgba(231,233,234,.04)",
          tension: 0.3, pointRadius: 2, borderWidth: 2, fill: true,
        },
      ],
    },
    options: { ...CHART_DEFAULTS },
  });
}

function drawReachChart(fb) {
  const canvas = document.getElementById("chart-reach");
  if (!canvas || !window.Chart) return;
  destroyChart("reach");

  const labels = snapshotLabels(fb);
  _charts["reach"] = new window.Chart(canvas, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "Weekly Reach",
          data: fb.map(s => s.reach_week || 0),
          borderColor: "#00d4ff", backgroundColor: "rgba(0,212,255,.08)",
          tension: 0.3, pointRadius: 2, borderWidth: 2, fill: true,
        },
        {
          label: "Weekly Engaged",
          data: fb.map(s => s.engaged_week || 0),
          borderColor: "#00ff88", backgroundColor: "rgba(0,255,136,.06)",
          tension: 0.3, pointRadius: 2, borderWidth: 2, fill: true,
        },
      ],
    },
    options: { ...CHART_DEFAULTS },
  });
}

function drawXFollowerChart(x) {
  const canvas = document.getElementById("chart-x-followers");
  if (!canvas || !window.Chart) return;
  destroyChart("x-followers");

  const labels = snapshotLabels(x);
  _charts["x-followers"] = new window.Chart(canvas, {
    type: "line",
    data: {
      labels,
      datasets: [{
        label: "X Followers",
        data: x.map(s => s.followers_count || 0),
        borderColor: "#e7e9ea", backgroundColor: "rgba(231,233,234,.05)",
        tension: 0.3, pointRadius: 2, borderWidth: 2, fill: true,
      }],
    },
    options: { ...CHART_DEFAULTS },
  });
}

// ── Post performance table ────────────────────────────────────────────────────
function postTable(posts, platform) {
  if (!posts.length) {
    return `<div class="no-posts">No post data yet — will populate after first hourly analytics run.</div>`;
  }

  const isFb = platform === "fb";
  const rows = posts.map(p => {
    const preview   = escHtml((p.message || p.text || "").slice(0, 80)) + ((p.message||p.text||"").length > 80 ? "…" : "");
    const engCount  = isFb ? ((p.likes||0) + (p.comments||0) + (p.shares||0)) : ((p.likes||0) + (p.retweets||0) + (p.replies||0));
    const er        = engRate(p.impressions, engCount);
    const dateStr   = p.created_time || p.created_at || "";
    const dateFmt   = dateStr ? new Date(dateStr).toLocaleDateString("en-US", { month:"short", day:"numeric", year:"numeric" }) : "—";

    const cols = isFb
      ? `<td>${fmtNum(p.likes)}</td><td>${fmtNum(p.comments)}</td><td>${fmtNum(p.shares)}</td>`
      : `<td>${fmtNum(p.likes)}</td><td>${fmtNum(p.retweets)}</td><td>${fmtNum(p.replies)}</td>`;

    return `<tr>
      <td class="preview">${preview}</td>
      <td style="color:var(--muted);font-size:11px;white-space:nowrap">${dateFmt}</td>
      ${cols}
      <td style="color:var(--cyan)">${fmtNum(p.impressions)}</td>
      <td style="color:var(--green)">${fmtNum(p.reach || 0)}</td>
      <td style="color:var(--orange)">${er}</td>
    </tr>`;
  }).join("");

  const engHeader = isFb
    ? `<th>Likes</th><th>Comments</th><th>Shares</th>`
    : `<th>Likes</th><th>RTs</th><th>Replies</th>`;

  return `<div class="table-wrap"><table>
    <thead><tr>
      <th>Post</th><th>Date</th>${engHeader}<th>Impressions</th><th>Reach</th><th>Eng Rate</th>
    </tr></thead>
    <tbody>${rows}</tbody>
  </table></div>`;
}

// ── Init ──────────────────────────────────────────────────────────────────────
export async function initAnalytics() {
  await renderEngagementPanel();

  // Delegated listener on a stable ancestor — survives innerHTML replacements
  document.addEventListener("click", async (e) => {
    if (e.target.id !== "eng-refresh-btn") return;
    if (_refreshing) return;
    _refreshing = true;

    const btn = document.getElementById("eng-refresh-btn");
    if (btn) { btn.textContent = "↺ Fetching…"; btn.disabled = true; }

    await fslog("info", "📊 Manual analytics refresh requested — waiting for scheduler");

    // Capture latest snapshot timestamp before triggering, so we know when NEW data arrives
    let latestTs = null;
    try {
      const pre = await getDocs(query(collection(db, "analytics_fb_snapshots"), orderBy("fetched_at", "desc"), limit(1)));
      if (!pre.empty) latestTs = pre.docs[0].data().fetched_at;
    } catch (_) {}

    // Write trigger to Firestore — scheduler picks it up within 60s
    try {
      await setDoc(doc(db, "social_status", "analytics_refresh"), { requested: true, ts: serverTimestamp() });
    } catch (err) {
      console.error("Could not write refresh trigger:", err);
      await fslog("error", "📊 Could not write refresh trigger to Firestore");
      _refreshing = false;
      return;
    }

    // Watch for a snapshot newer than what we had — timeout after 90s
    let unsubscribe;
    const timeout = setTimeout(async () => {
      unsubscribe?.();
      await fslog("warning", "📊 Analytics refresh timed out — scheduler may not be running");
      _refreshing = false;
      await renderEngagementPanel();
    }, 90_000);

    unsubscribe = onSnapshot(
      query(collection(db, "analytics_fb_snapshots"), orderBy("fetched_at", "desc"), limit(1)),
      async (snap) => {
        if (snap.empty) return;
        const newTs = snap.docs[0].data().fetched_at;
        // Ignore the initial fire if it's the same timestamp we already had
        if (latestTs && newTs?.isEqual?.(latestTs)) return;

        clearTimeout(timeout);
        unsubscribe();
        await renderEngagementPanel();
        await fslog("success", "📊 Engagement data refreshed successfully");
        _refreshing = false;
      }
    );
  });

  // Auto-refresh read every hour (scheduler writes fresh data independently)
  setInterval(renderEngagementPanel, 60 * 60 * 1000);
}
