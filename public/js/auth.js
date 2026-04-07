// auth.js
import { auth } from "./firebase-init.js";
import {
  GoogleAuthProvider,
  signInWithPopup,
  getRedirectResult,
  signOut,
  onAuthStateChanged
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";

// Your Google UID (find it in Firebase Console → Authentication → Users)
const ALLOWED_UIDS = ["mGiLYpxQRgSSpAO1hcKXaed6hbH3"];

const provider = new GoogleAuthProvider();

// Use signInWithPopup on all platforms.
// signInWithRedirect was removed — it fails silently on iOS Safari due to ITP
// blocking the cross-origin cookies that Firebase needs to persist auth state
// across the redirect. Popups work reliably on mobile when triggered by a tap.
export function signIn() {
  return signInWithPopup(auth, provider);
}

export function signOutUser() {
  return signOut(auth);
}

export async function onAuth(callback) {
  // Clear any stale redirect session from a previous signInWithRedirect call.
  // Must be awaited before setting up onAuthStateChanged to avoid a race where
  // onAuthStateChanged fires with null before the redirect result is processed.
  try {
    await getRedirectResult(auth);
  } catch (err) {
    console.warn("[auth] Stale redirect result error (safe to ignore):", err.code);
  }

  onAuthStateChanged(auth, async (user) => {
    if (user) {
      if (!ALLOWED_UIDS.includes(user.uid)) {
        console.warn("[auth] Unauthorized UID:", user.uid);
        await signOut(auth);
        callback(null, "unauthorized");
        return;
      }
      callback(user, null);
    } else {
      callback(null, null);
    }
  });
}
