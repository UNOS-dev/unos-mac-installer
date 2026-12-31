// SPDX-License-Identifier: MIT
import assert from "node:assert";
import worker from "../unos/web/worker.mjs";
const files = { "mac-setup/index.html": "page", "mac-setup/unos-mac.sh": "script", "mac-setup/installer-0.2.0.tar.gz": "package", "mac-setup/secret": "no", "store.json": "no" };
const env = { FILES: { get: async (k) => files[k] === undefined ? null : { body: files[k], size: files[k].length, httpEtag: '"x"' } } };
const ask = async (path, accept = "*/*", method = "GET", scheme = "https") => {
  const r = await worker.fetch(new Request(`${scheme}://unos.dev${path}`, { method, headers: { Accept: accept } }), env);
  return [r.status, await r.text(), r];
};
for (const p of ["/mac", "/mac/", "/mac-setup/", "/mac-setup/unos-mac.sh"]) assert.deepEqual((await ask(p)).slice(0, 2), [200, "script"], p);
assert.equal((await ask("/mac", "text/html,*/*"))[1], "page");
assert.equal((await ask("/mac-setup/installer-0.2.0.tar.gz"))[1], "package");
for (const p of ["/mac-setup/secret", "/mac-setup/../store.json", "/machine", "/mac-setup/installer-9.tar.gz", "/mac-setup/%2e%2e/store.json"]) assert.equal((await ask(p))[0], 404, p);
assert.equal((await ask("/mac", "*/*", "POST"))[0], 405);
assert.equal((await ask("/mac", "*/*", "GET", "http"))[0], 308);
assert.equal((await ask("/mac", "*/*", "HEAD"))[1], "");
console.log("web ok");
