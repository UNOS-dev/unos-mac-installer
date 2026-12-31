// SPDX-License-Identifier: MIT
// Serves unos.dev/mac and unos.dev/mac-setup/ from the storage bucket.
// Runs only on those two routes. The rest of unos.dev is a separate program.
const FOLDER = "mac-setup/";
// UNOS itself comes from a private bucket and needs the code in a header.
const UNOS = /^\/mac-setup\/unos\/([a-z0-9]{2,8}\.json|[0-9a-f]{64})$/;
const FILE = /^(installer|unos-source)-[A-Za-z0-9._-]+\.tar\.gz$/;

async function allowed(given, code) {
  if (!given || !code) return false;
  const hash = async (text) => new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
  const [a, b] = await Promise.all([hash(given), hash(code)]);
  return a.reduce((sum, byte, i) => sum | (byte ^ b[i]), 0) === 0;
}

async function unos(request, env, name) {
  const plain = (text, status) => new Response(text, { status, headers: { "Cache-Control": "no-store" } });
  const { success } = await env.TRIES.limit({ key: request.headers.get("CF-Connecting-IP") || "none" });
  if (!success) return plain("Too many tries. Wait a minute.\n", 429);
  if (!await allowed(request.headers.get("X-UNOS-Code"), env.CODE)) return plain("Wrong code\n", 401);
  const file = await env.PRIVATE.get(name);
  if (!file) return plain("Not found\n", 404);
  return new Response(request.method === "HEAD" ? null : file.body, { headers: {
    "Content-Type": "application/octet-stream", "Content-Length": String(file.size), "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff", "Strict-Transport-Security": "max-age=31536000",
  } });
}

export default {
  async fetch(request, env) {
    if (!["GET", "HEAD"].includes(request.method)) return new Response("Not allowed\n", { status: 405, headers: { Allow: "GET, HEAD" } });
    const url = new URL(request.url);
    if (url.protocol === "http:") {
      url.protocol = "https:";
      return Response.redirect(url.href, 308);
    }
    const wanted = url.pathname.match(UNOS);
    if (wanted) return unos(request, env, wanted[1]);
    const path = url.pathname.replace(/\/$/, "");
    let name, type, cache = "no-cache";
    if (path === "/mac" || path === "/mac-setup") {
      const page = (request.headers.get("Accept") || "").includes("text/html");
      [name, type] = page ? ["index.html", "text/html; charset=utf-8"] : ["unos-mac.sh", "text/plain; charset=utf-8"];
    } else if (path === "/mac-setup/unos-mac.sh") {
      [name, type] = ["unos-mac.sh", "text/plain; charset=utf-8"];
    } else if (path.startsWith("/mac-setup/") && FILE.test(path.slice(11))) {
      // Release files never change under the same name.
      [name, type, cache] = [path.slice(11), "application/gzip", "public, max-age=31536000, immutable"];
    }
    const file = name && await env.FILES.get(FOLDER + name);
    if (!file) return new Response("Not found\n", { status: 404 });
    return new Response(request.method === "HEAD" ? null : file.body, { headers: {
      "Content-Type": type, "Content-Length": String(file.size), "Cache-Control": cache, "ETag": file.httpEtag, "Vary": "Accept",
      "X-Content-Type-Options": "nosniff", "Strict-Transport-Security": "max-age=31536000",
    } });
  },
};
