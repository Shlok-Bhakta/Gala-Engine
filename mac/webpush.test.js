const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "webpush.js"), "utf8");

async function runSender(action, sendNotification) {
  const files = new Map([
    ["/fixture/vapid.json", JSON.stringify({ publicKey: "existing-public", privateKey: "private-secret" })],
    ["/fixture/subscriptions.json", JSON.stringify([{ subscription: {
      endpoint: "https://web.push.apple.com/private-endpoint", keys: { auth: "auth-secret", p256dh: "device-key" },
    } }])],
  ]);
  let subject;
  const mockPush = {
    generateVAPIDKeys() { throw new Error("Existing VAPID keys must not rotate"); },
    setVapidDetails(value, publicKey, privateKey) {
      subject = value;
      assert.equal(publicKey, "existing-public");
      assert.equal(privateKey, "private-secret");
    },
    async sendNotification(subscription, payload, options) {
      assert.equal(options.timeout, 10000);
      assert.equal(JSON.parse(payload).title, "Gala alert check");
      return sendNotification(subscription);
    },
  };
  const output = await new Promise((resolve, reject) => {
    vm.runInNewContext(source, {
      require(name) {
        if (name === "node:path") return path;
        if (name === "web-push") return mockPush;
        if (name === "node:fs") return {
          existsSync: (file) => files.has(file),
          readFileSync: (file) => files.get(file),
          writeFileSync(file, data, options) { assert.equal(options.mode, 0o600); files.set(file, data); },
        };
        throw new Error("Unexpected dependency");
      },
      process: { argv: ["node", "webpush.js", action, "/fixture", '{"title":"Gala alert check"}'],
        stdout: { write: resolve }, stderr: { write: reject } },
    });
  });
  return { report: JSON.parse(output), subject, diagnostic: files.get("/fixture/webpush-status.json") };
}

test("Apple sends use a public contact URI without rotating subscription keys", async () => {
  const result = await runSender("send", () => {});
  assert.equal(result.subject, "https://github.com/Shlok-Bhakta/Gala-Engine");
  assert.equal(result.report.sent, 1);
  assert.equal(result.report.failed, 0);
});

test("push rejections keep useful diagnostics without subscription secrets", async () => {
  const result = await runSender("send", () => {
    throw { statusCode: 403, body: '{"reason":"BadJwtToken"}' };
  });
  assert.equal(result.report.failed, 1);
  const diagnostic = JSON.parse(result.diagnostic);
  assert.equal(diagnostic.results[0].statusCode, 403);
  assert.equal(diagnostic.results[0].reason, "BadJwtToken");
  for (const secret of ["private-endpoint", "private-secret", "auth-secret", "device-key"]) {
    assert.equal(result.diagnostic.includes(secret), false);
  }
});

test("expired subscriptions remain identifiable for the worker's cleanup", async () => {
  const result = await runSender("send", () => { throw { statusCode: 410, body: "Gone" }; });
  assert.equal(result.report.results[0].status, "expired");
  assert.equal(result.report.results[0].endpoint, "https://web.push.apple.com/private-endpoint");
});

test("initialization preserves existing keys and sends no notification", async () => {
  const result = await runSender("init", () => { throw new Error("Must not send during init"); });
  assert.equal(result.report.publicKey, "existing-public");
  assert.equal(result.subject, undefined);
  assert.equal(result.diagnostic, undefined);
});
