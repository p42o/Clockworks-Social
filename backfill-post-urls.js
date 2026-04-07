/**
 * One-time script: backfill post_url on already-sent posts.
 * Run: node backfill-post-urls.js
 *
 * This sets post_url on sent posts that don't have one,
 * using the known legacy URLs for Clockworks' first posts.
 */

const admin = require("firebase-admin");
const path = require("path");

const serviceAccount = require(path.join(__dirname, "serviceAccountKey.json"));
admin.initializeApp({ credential: admin.credential.cert(serviceAccount) });
const db = admin.firestore();

const LEGACY_URLS = {
  x: "https://x.com/ClockworksMN/status/2033253627691778108",
  facebook: "https://www.facebook.com/share/p/1Du2LAvzNP/"
};

async function backfill() {
  const snap = await db.collection("posts")
    .where("status", "==", "sent")
    .get();

  let updated = 0;
  for (const doc of snap.docs) {
    const data = doc.data();
    if (!data.post_url && LEGACY_URLS[data.platform]) {
      await doc.ref.update({ post_url: LEGACY_URLS[data.platform] });
      console.log(`Updated ${doc.id} (${data.platform}) with legacy URL`);
      updated++;
    }
  }
  console.log(`Done. Updated ${updated} posts.`);
  process.exit(0);
}

backfill().catch(e => { console.error(e); process.exit(1); });
