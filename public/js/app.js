// app.js — bootstrap, nav routing, auth wiring
import { onAuth, signIn, signOutUser } from "./auth.js";
import { initPosts } from "./posts.js";
import { initCredentials } from "./credentials.js";
import { initLogs } from "./logs.js";
import { initImport } from "./csv.js";
import { initFeed } from "./feed.js";
import { initSettings } from "./settings.js";
import { initAnalytics, renderAnalyticsPage } from "./analytics.js";

const authGate   = document.getElementById("auth-gate");
const appEl      = document.getElementById("app");
const signInBtn  = document.getElementById("sign-in-btn");
const authErr    = document.getElementById("auth-err");
const signOutBtn = document.getElementById("sign-out-btn");

// ── Auth ──────────────────────────────────────────────────────────────────────
signInBtn.addEventListener("click", () => {
  signInBtn.disabled = true;
  signInBtn.textContent = "Signing in…";
  authErr.style.display = "none";
  signIn().catch((e) => {
    signInBtn.disabled = false;
    signInBtn.textContent = "Sign in with Google";
    authErr.style.display = "block";
    if (e.code === "auth/popup-blocked") {
      authErr.textContent = "Popup was blocked — please allow popups for this site and try again.";
    } else if (e.code === "auth/popup-closed-by-user") {
      authErr.textContent = "Sign-in cancelled.";
    } else if (e.code === "auth/unauthorized-domain") {
      authErr.textContent = "This domain is not authorized. Add it in Firebase Console → Authentication → Settings → Authorized domains.";
    } else {
      authErr.textContent = e.message || "Sign-in failed. Check console for details.";
    }
    console.error("Sign-in error:", e);
  });
});

signOutBtn.addEventListener("click", () => signOutUser());

onAuth((user, err) => {
  if (user) {
    authGate.classList.add("hidden");
    appEl.classList.remove("hidden");
    bootApp();
  } else if (err === "unauthorized") {
    authErr.style.display = "block";
    authErr.textContent = "Access denied. Check browser console for your UID and add it to ALLOWED_UIDS in auth.js.";
    signInBtn.disabled = false;
    signInBtn.textContent = "Sign in with Google";
  } else {
    authGate.classList.remove("hidden");
    appEl.classList.add("hidden");
    signInBtn.disabled = false;
    signInBtn.textContent = "Sign in with Google";
  }
});

// ── Navigation ────────────────────────────────────────────────────────────────
function showPage(name) {
  document.querySelectorAll(".page-section").forEach(s => s.classList.remove("active"));
  document.querySelectorAll("nav a[data-page]").forEach(a => a.classList.remove("active"));
  const section = document.getElementById(`page-${name}`);
  if (section) section.classList.add("active");
  const navLink = document.querySelector(`nav a[data-page="${name}"]`);
  if (navLink) navLink.classList.add("active");
}

document.querySelectorAll("nav a[data-page]").forEach(a => {
  a.addEventListener("click", () => {
    showPage(a.dataset.page);
    if (a.dataset.page === "analytics") renderAnalyticsPage();
  });
});

// ── Boot ──────────────────────────────────────────────────────────────────────
let booted = false;
function bootApp() {
  if (booted) return;
  booted = true;
  initFeed().catch(e => console.warn("Feed init error:", e));
  initPosts();
  initCredentials();
  initLogs();
  initImport();
  initSettings();
  initAnalytics().catch(e => console.warn("Analytics init error:", e));
}
