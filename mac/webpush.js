#!/usr/bin/env node
"use strict";

const fs = require("node:fs");
const path = require("node:path");
const webpush = require("web-push");

async function main() {
  const [action, root, rawPayload] = process.argv.slice(2);
  if (!root || !["init", "send"].includes(action)) {
    throw new Error("Usage: webpush.js init|send <Gala root> [JSON payload]");
  }
  const keyPath = path.join(root, "vapid.json");
  if (!fs.existsSync(keyPath)) {
    const keys = webpush.generateVAPIDKeys();
    fs.writeFileSync(keyPath, JSON.stringify(keys) + "\n", { mode: 0o600, flag: "wx" });
  }
  const keys = JSON.parse(fs.readFileSync(keyPath, "utf8"));
  if (action === "init") {
    process.stdout.write(JSON.stringify({ publicKey: keys.publicKey }) + "\n");
    return;
  }
  // Apple rejects localhost VAPID subjects with 403 BadJwtToken.
  webpush.setVapidDetails("https://github.com/Shlok-Bhakta/Gala-Engine", keys.publicKey, keys.privateKey);
  const listPath = path.join(root, "subscriptions.json");
  const entries = fs.existsSync(listPath) ? JSON.parse(fs.readFileSync(listPath, "utf8")) : [];
  const payload = JSON.stringify(JSON.parse(rawPayload));
  const results = await Promise.allSettled(entries.map(async (entry) => {
    try {
      await webpush.sendNotification(entry.subscription, payload, { TTL: 3600, timeout: 10000 });
      return { endpoint: entry.subscription.endpoint, status: "sent" };
    } catch (error) {
      let reason = "PushServiceError";
      try { reason = JSON.parse(error.body).reason || reason; } catch {}
      return {
        endpoint: entry.subscription.endpoint,
        status: [404, 410].includes(error.statusCode) ? "expired" : "failed",
        statusCode: error.statusCode || null,
        reason,
      };
    }
  }));
  const values = results.map((item) => item.status === "fulfilled" ? item.value
    : { status: "failed", reason: "InvalidSubscription" });
  const report = { sent: values.filter((item) => item.status === "sent").length,
    failed: values.filter((item) => item.status === "failed").length,
    registered: entries.length, results: values };
  // Keep rejection reasons without storing subscription URLs or auth secrets in logs.
  fs.writeFileSync(path.join(root, "webpush-status.json"), JSON.stringify({
    at: Date.now() / 1000, ...report,
    results: values.map(({ status, statusCode, reason }) => ({ status, statusCode, reason })),
  }) + "\n", { mode: 0o600 });
  process.stdout.write(JSON.stringify(report) + "\n");
}

main().catch((error) => { process.stderr.write(String(error) + "\n"); process.exitCode = 1; });
