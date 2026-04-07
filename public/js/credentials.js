// credentials.js — save/display API credentials, live connection status
import { db } from "./firebase-init.js";
import {
  doc, setDoc, onSnapshot, serverTimestamp
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-firestore.js";

const CRED_DOC     = doc(db, "social_credentials", "config");
const CONN_DOC     = doc(db, "social_status", "connection");
const TEST_REQ_DOC = doc(db, "social_status", "test_request");

// ── Helpers ───────────────────────────────────────────────────────────────────
function setIndicator(id, state, msg) {
  const el = document.getElementById(id);
  if (!el) return;
  const dot = el.querySelector ? el : null;
  el.className = `pc-status ${state}`;
  el.innerHTML = `<div class="dot"></div>${msg}`;
}

function fieldRow(inputId, labelText, isSet) {
  return `
    <div class="pc-field">
      <label>${labelText}
        <span class="${isSet ? "field-set" : "field-unset"}">${isSet ? "● SET" : "○ NOT SET"}</span>
      </label>
      <input type="password" id="${inputId}" placeholder="${isSet ? "••••••••••••" : "Enter value…"}" autocomplete="off">
    </div>`;
}

function connStatus(conn) {
  if (!conn)           return `<div class="pc-status unk"><div class="dot"></div>NOT TESTED</div>`;
  if (conn.ok === true)  return `<div class="pc-status ok"><div class="dot"></div>${conn.msg || "CONNECTED"}</div>`;
  return `<div class="pc-status bad"><div class="dot"></div>${conn.msg || "ERROR"}</div>`;
}

function connMeta(conn) {
  const parts = [];
  if (conn?.last_connected) parts.push(`<span>🟢 Last connected: <strong>${conn.last_connected}</strong></span>`);
  else if (conn?.ts)        parts.push(`<span>Last tested: ${conn.ts}</span>`);
  return parts.length
    ? `<div style="font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--dim);margin-top:8px;line-height:1.6">${parts.join("")}</div>`
    : "";
}

// ── Render ────────────────────────────────────────────────────────────────────
function render(creds, conn) {
  const container = document.getElementById("credentials-container");
  if (!container) return;

  const c  = creds || {};
  const fb = conn?.facebook;
  const x  = conn?.x;

  container.innerHTML = `
    <div class="platform-cards">

      <!-- Facebook -->
      <div class="platform-card fb-card">
        <div class="pc-header fb">
          <div class="pc-title fb"><img src="facebook-logo.png" style="width:14px;height:14px;object-fit:contain;vertical-align:middle;margin-right:6px"> Facebook Page</div>
          <div id="fb-conn-badge">${connStatus(fb)}</div>
        </div>
        <div class="pc-body">
          <div class="pc-warning yellow">
            ⚠ Use a <strong>Page Access Token</strong> — not a User token.
            Generated correctly, it <strong>never expires</strong>. See guide below.
          </div>
          <div class="pc-fields">
            ${fieldRow("inp-fb-token",   "Page Access Token", !!c.fb_page_access_token)}
            ${fieldRow("inp-fb-page-id", "Page ID",           !!c.fb_page_id)}
          </div>
          <div class="pc-actions">
            <button class="btn btn-fb btn-sm" id="save-fb-btn">💾 Save</button>
            <button class="btn btn-ghost btn-sm" id="test-fb-btn">🔌 Test</button>
          </div>
          <div id="fb-save-msg" style="margin-top:10px"></div>
          ${connMeta(fb)}
        </div>
      </div>

      <!-- X -->
      <div class="platform-card x-card">
        <div class="pc-header x">
          <div class="pc-title x"><img src="x-logo.png" style="width:14px;height:14px;object-fit:contain;vertical-align:middle;margin-right:6px;filter:invert(1)"> X</div>
          <div id="x-conn-badge">${connStatus(x)}</div>
        </div>
        <div class="pc-body">
          <div class="pc-warning cyan">
            ℹ Requires X API v2 with Basic or Pro tier for write access.
          </div>
          <div class="pc-fields">
            ${fieldRow("inp-x-key",    "API Key",              !!c.x_api_key)}
            ${fieldRow("inp-x-secret", "API Secret",           !!c.x_api_secret)}
            ${fieldRow("inp-x-token",  "Access Token",         !!c.x_access_token)}
            ${fieldRow("inp-x-tsec",   "Access Token Secret",  !!c.x_access_token_secret)}
            ${fieldRow("inp-x-bearer", "Bearer Token",         !!c.x_bearer_token)}
          </div>
          <div class="pc-actions">
            <button class="btn btn-ghost btn-sm" id="save-x-btn">💾 Save</button>
            <button class="btn btn-ghost btn-sm" id="test-x-btn">🔌 Test</button>
          </div>
          <div id="x-save-msg" style="margin-top:10px"></div>
          ${connMeta(x)}
        </div>
      </div>

    </div>

    <!-- Facebook token guide -->
    <div class="card" style="margin-bottom:16px">
      <div class="card-title">Facebook — Never-Expiring Page Access Token Guide</div>

      <div style="margin-bottom:16px;padding:10px 14px;background:rgba(255,215,0,.06);border:1px solid rgba(255,215,0,.2);border-radius:6px;font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--yellow);line-height:1.7">
        ⚠ Do <strong>not</strong> paste a User token here. You need a <strong>Page Access Token</strong> — generated correctly, it truly never expires. Follow every step below.
      </div>

      <div style="font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:700;color:var(--cyan);letter-spacing:.1em;text-transform:uppercase;margin-bottom:8px">Step 1 — Get a short-lived User token</div>
      <ol style="padding-left:20px;line-height:2;font-size:12px;color:var(--text);margin-bottom:16px">
        <li>Open <a href="https://developers.facebook.com/tools/explorer" target="_blank" style="color:var(--cyan)">Graph API Explorer</a></li>
        <li>Select your App from the top-right dropdown</li>
        <li>Click <strong>Generate Access Token</strong> — a dialog appears asking for permissions</li>
        <li>Grant: <code>pages_manage_posts</code>, <code>pages_read_engagement</code>, <code>pages_show_list</code>, <code>read_insights</code></li>
        <li>Copy the resulting token (short-lived user token, expires in ~1 hour)</li>
      </ol>

      <div style="font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:700;color:var(--cyan);letter-spacing:.1em;text-transform:uppercase;margin-bottom:8px">Step 2 — Extend to a 60-day User token</div>
      <ol style="padding-left:20px;line-height:2;font-size:12px;color:var(--text);margin-bottom:16px">
        <li>Open <a href="https://developers.facebook.com/tools/debug/accesstoken/" target="_blank" style="color:var(--cyan)">Access Token Debugger</a></li>
        <li>Paste the short-lived token → click <strong>Debug</strong></li>
        <li>Scroll to the bottom → click <strong>Extend Access Token</strong></li>
        <li>Copy the new long-lived token shown below the button (60-day user token)</li>
      </ol>

      <div style="font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:700;color:var(--cyan);letter-spacing:.1em;text-transform:uppercase;margin-bottom:8px">Step 3 — Exchange for a never-expiring Page token</div>
      <ol style="padding-left:20px;line-height:2;font-size:12px;color:var(--text);margin-bottom:16px">
        <li>Return to <a href="https://developers.facebook.com/tools/explorer" target="_blank" style="color:var(--cyan)">Graph API Explorer</a></li>
        <li>In the Access Token field, paste your 60-day user token</li>
        <li>In the query field, type <code>/me/accounts</code> and click <strong>Submit</strong></li>
        <li>In the JSON response, find your Page by name</li>
        <li>Copy its <code>access_token</code> value — this is your <strong>Page Access Token</strong></li>
        <li>Paste it into the Page Access Token field above and save</li>
      </ol>

      <div style="font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:700;color:var(--cyan);letter-spacing:.1em;text-transform:uppercase;margin-bottom:8px">Step 4 — Verify it will never expire</div>
      <ol style="padding-left:20px;line-height:2;font-size:12px;color:var(--text);margin-bottom:16px">
        <li>Open <a href="https://developers.facebook.com/tools/debug/accesstoken/" target="_blank" style="color:var(--cyan)">Access Token Debugger</a> again</li>
        <li>Paste the Page Access Token → click <strong>Debug</strong></li>
        <li>Confirm <strong>Type: Page</strong> and <strong>Expires: Never</strong> — if it shows a date, you have the wrong token type, repeat from Step 2</li>
      </ol>

      <div style="padding:12px 16px;background:rgba(0,255,136,.05);border:1px solid rgba(0,255,136,.15);border-radius:6px;margin-bottom:12px">
        <div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--green);margin-bottom:6px">✅ Required permissions</div>
        <div style="font-size:12px;color:var(--text);line-height:2">
          <code>pages_manage_posts</code> — publish posts to your Page<br>
          <code>pages_read_engagement</code> — read follower/engagement data<br>
          <code>pages_show_list</code> — list Pages you manage (needed for /me/accounts)<br>
          <code>read_insights</code> — analytics (reach, impressions, fan adds)
        </div>
      </div>

      <div style="padding:10px 14px;background:rgba(0,212,255,.05);border:1px solid rgba(0,212,255,.15);border-radius:6px;font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--cyan);line-height:1.7">
        ℹ Page Access Tokens only invalidate if you <strong>change your Facebook password</strong> or manually revoke the app's access in your Facebook security settings. Routine token refresh is not needed.
      </div>
    </div>

    <!-- X (Twitter) token guide -->
    <div class="card">
      <div class="card-title">X (Twitter) — API Setup Guide</div>

      <div style="margin-bottom:16px;padding:10px 14px;background:rgba(255,215,0,.06);border:1px solid rgba(255,215,0,.2);border-radius:6px;font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--yellow);line-height:1.7">
        ⚠ X API requires <strong>Basic tier ($100/mo)</strong> or higher for posting. The Free tier is read-only and will reject all tweet creation attempts.
      </div>

      <div style="font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:700;color:var(--cyan);letter-spacing:.1em;text-transform:uppercase;margin-bottom:8px">Step 1 — Create a developer app</div>
      <ol style="padding-left:20px;line-height:2;font-size:12px;color:var(--text);margin-bottom:16px">
        <li>Go to <a href="https://developer.twitter.com/en/portal/dashboard" target="_blank" style="color:var(--cyan)">developer.twitter.com</a> and sign in with your X account</li>
        <li>Create or select a <strong>Project</strong>, then create an <strong>App</strong> inside it</li>
        <li>Under <strong>User authentication settings</strong>, set App permissions to <strong>Read and Write</strong></li>
        <li>Enable <strong>OAuth 1.0a</strong> — this is what Clockworks uses for posting</li>
      </ol>

      <div style="font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:700;color:var(--cyan);letter-spacing:.1em;text-transform:uppercase;margin-bottom:8px">Step 2 — Get your keys</div>
      <ol style="padding-left:20px;line-height:2;font-size:12px;color:var(--text);margin-bottom:16px">
        <li>In your App, open the <strong>Keys and Tokens</strong> tab</li>
        <li>Copy <strong>API Key</strong> and <strong>API Key Secret</strong> (under Consumer Keys)</li>
        <li>Copy <strong>Bearer Token</strong> (used for read operations)</li>
        <li>Under <strong>Access Token and Secret</strong>, click <strong>Generate</strong> — these authenticate as your account</li>
        <li>Copy <strong>Access Token</strong> and <strong>Access Token Secret</strong></li>
        <li>Verify the Access Token shows <strong>Access Level: Read and Write</strong> — if it says Read Only, set permissions to Read+Write first, then regenerate</li>
      </ol>

      <div style="padding:12px 16px;background:rgba(0,255,136,.05);border:1px solid rgba(0,255,136,.15);border-radius:6px;margin-bottom:12px">
        <div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--green);margin-bottom:6px">✅ What each key does</div>
        <div style="font-size:12px;color:var(--text);line-height:2">
          <code>API Key + Secret</code> — identifies your app (Consumer Keys)<br>
          <code>Access Token + Secret</code> — authenticates posting as your account (OAuth 1.0a)<br>
          <code>Bearer Token</code> — authenticates read-only operations (OAuth 2.0)
        </div>
      </div>

      <div style="padding:10px 14px;background:rgba(0,212,255,.05);border:1px solid rgba(0,212,255,.15);border-radius:6px;font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--cyan);line-height:1.7">
        ℹ X Access Tokens do not expire automatically, but will be invalidated if you <strong>revoke app access</strong> in X Settings → Security → Apps and Sessions, or if you regenerate the tokens in the developer portal.
      </div>
    </div>`;

  // ── Save Facebook ──
  document.getElementById("save-fb-btn").addEventListener("click", async () => {
    const token   = document.getElementById("inp-fb-token").value.trim();
    const page_id = document.getElementById("inp-fb-page-id").value.trim();
    const msgEl   = document.getElementById("fb-save-msg");
    const update  = {};
    if (token)   update.fb_page_access_token = token;
    if (page_id) update.fb_page_id = page_id;
    if (!Object.keys(update).length) {
      msgEl.innerHTML = `<div class="alert alert-warning" style="margin:0">Enter at least one value to save.</div>`;
      return;
    }
    const btn = document.getElementById("save-fb-btn");
    btn.disabled = true;
    try {
      await setDoc(CRED_DOC, update, { merge: true });
      msgEl.innerHTML = `<div class="alert alert-success" style="margin:0">✅ Saved. Scheduler will auto-reload within 60s.</div>`;
      document.getElementById("inp-fb-token").value = "";
      document.getElementById("inp-fb-page-id").value = "";
      setTimeout(() => { msgEl.innerHTML = ""; }, 5000);
    } catch (e) {
      msgEl.innerHTML = `<div class="alert alert-error" style="margin:0">Error: ${e.message}</div>`;
    } finally {
      btn.disabled = false;
    }
  });

  // ── Test Facebook ──
  document.getElementById("test-fb-btn").addEventListener("click", async () => {
    const btn   = document.getElementById("test-fb-btn");
    const msgEl = document.getElementById("fb-save-msg");
    btn.disabled = true;
    btn.textContent = "🔌 Testing…";
    msgEl.innerHTML = `<div class="alert alert-info" style="margin:0">Requesting test — scheduler will respond within ~60s…</div>`;
    try {
      await setDoc(TEST_REQ_DOC, { requested: true, platform: "facebook", ts: serverTimestamp() });
      setTimeout(() => {
        if (btn.textContent === "🔌 Testing…") {
          btn.disabled = false;
          btn.textContent = "🔌 Test";
          msgEl.innerHTML = "";
        }
      }, 65_000);
    } catch (e) {
      msgEl.innerHTML = `<div class="alert alert-error" style="margin:0">Error: ${e.message}</div>`;
      btn.disabled = false;
      btn.textContent = "🔌 Test";
    }
  });

  // ── Save X ──
  document.getElementById("save-x-btn").addEventListener("click", async () => {
    const fields = {
      x_api_key:             document.getElementById("inp-x-key").value.trim(),
      x_api_secret:          document.getElementById("inp-x-secret").value.trim(),
      x_access_token:        document.getElementById("inp-x-token").value.trim(),
      x_access_token_secret: document.getElementById("inp-x-tsec").value.trim(),
      x_bearer_token:        document.getElementById("inp-x-bearer").value.trim(),
    };
    const msgEl = document.getElementById("x-save-msg");
    const update = Object.fromEntries(Object.entries(fields).filter(([, v]) => v));
    if (!Object.keys(update).length) {
      msgEl.innerHTML = `<div class="alert alert-warning" style="margin:0">Enter at least one value to save.</div>`;
      return;
    }
    const btn = document.getElementById("save-x-btn");
    btn.disabled = true;
    try {
      await setDoc(CRED_DOC, update, { merge: true });
      msgEl.innerHTML = `<div class="alert alert-success" style="margin:0">✅ Saved. Scheduler will auto-reload within 60s.</div>`;
      ["inp-x-key","inp-x-secret","inp-x-token","inp-x-tsec","inp-x-bearer"].forEach(id => {
        document.getElementById(id).value = "";
      });
      setTimeout(() => { msgEl.innerHTML = ""; }, 5000);
    } catch (e) {
      msgEl.innerHTML = `<div class="alert alert-error" style="margin:0">Error: ${e.message}</div>`;
    } finally {
      btn.disabled = false;
    }
  });

  // ── Test X ──
  document.getElementById("test-x-btn").addEventListener("click", async () => {
    const btn   = document.getElementById("test-x-btn");
    const msgEl = document.getElementById("x-save-msg");
    btn.disabled = true;
    btn.textContent = "🔌 Testing…";
    msgEl.innerHTML = `<div class="alert alert-info" style="margin:0">Requesting test — scheduler will respond within ~60s…</div>`;
    try {
      await setDoc(TEST_REQ_DOC, { requested: true, platform: "x", ts: serverTimestamp() });
      setTimeout(() => {
        if (btn.textContent === "🔌 Testing…") {
          btn.disabled = false;
          btn.textContent = "🔌 Test";
          msgEl.innerHTML = "";
        }
      }, 65_000);
    } catch (e) {
      msgEl.innerHTML = `<div class="alert alert-error" style="margin:0">Error: ${e.message}</div>`;
      btn.disabled = false;
      btn.textContent = "🔌 Test";
    }
  });
}

// ── Update sidebar connection pips ────────────────────────────────────────────
function updatePips(conn) {
  const update = (id, platform) => {
    const el = document.getElementById(id);
    if (!el) return;
    const state = conn?.[platform]?.ok === true  ? "ok"
                : conn?.[platform]?.ok === false ? "bad"
                : "unk";
    el.className = `conn-pip ${state}`;
  };
  update("pip-fb", "facebook");
  update("pip-x",  "x");
}

// ── Init ──────────────────────────────────────────────────────────────────────
export function initCredentials() {
  let cachedCreds = null;
  let cachedConn  = null;

  onSnapshot(CRED_DOC, (snap) => {
    cachedCreds = snap.exists() ? snap.data() : {};
    render(cachedCreds, cachedConn);
  }, err => console.warn("creds listener:", err));

  onSnapshot(CONN_DOC, (snap) => {
    cachedConn = snap.exists() ? snap.data() : null;
    updatePips(cachedConn);
    // Re-render credentials page to update badges and last_connected
    render(cachedCreds, cachedConn);
    // Reset any in-progress test buttons
    ["test-fb-btn","test-x-btn"].forEach(id => {
      const b = document.getElementById(id);
      if (b && b.textContent === "🔌 Testing…") {
        b.disabled = false;
        b.textContent = "🔌 Test";
      }
    });
    ["fb-save-msg","x-save-msg"].forEach(id => {
      const el = document.getElementById(id);
      if (el?.querySelector?.(".alert-info")) el.innerHTML = "";
    });
  }, err => console.warn("conn listener:", err));
}
