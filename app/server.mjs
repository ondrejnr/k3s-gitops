import { createServer } from 'node:http';
import { hostname } from 'node:os';
import { pathToFileURL } from 'node:url';

const escapeHtml = value => String(value).replace(/[&<>"']/g, character => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[character]);

export function createApp({ version = '1.0.0', revision = 'local' } = {}) {
  const release = { version, revision, hostname: hostname() };
  return createServer((request, response) => {
    response.setHeader('Cache-Control', 'no-store');
    response.setHeader('X-Content-Type-Options', 'nosniff');
    if (!['GET', 'HEAD'].includes(request.method)) {
      response.writeHead(405, { Allow: 'GET, HEAD' });
      response.end();
      return;
    }
    const path = new URL(request.url, 'http://localhost').pathname;
    let content;
    let contentType = 'application/json; charset=utf-8';
    let status = 200;
    if (path === '/healthz') {
      content = JSON.stringify({ status: 'ok' });
    } else if (path === '/version.json' || path === '/demo/version.json') {
      content = JSON.stringify(release);
    } else if (['/', '/demo', '/demo/'].includes(path)) {
      contentType = 'text/html; charset=utf-8';
      content = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>K3s Release</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&display=swap">
<style>
:root{font-family:'IBM Plex Sans',Verdana,sans-serif;color:#202927;background:#f3f6f4;letter-spacing:0}
*{box-sizing:border-box}body{margin:0;border-top:6px solid #218052}
main{max-width:840px;margin:0 auto;padding:48px 24px}
header{display:flex;align-items:center;gap:14px;border-bottom:1px solid #ccd6d0;padding-bottom:24px}
header img{width:40px;height:40px}header strong{font-size:24px;font-weight:600}
.status{margin-left:auto;color:#17603d;font-size:14px;white-space:nowrap}
h1{font-size:32px;font-weight:500;margin:40px 0 8px;overflow-wrap:anywhere}
.release{color:#17603d;font-size:48px;margin:0 0 32px;overflow-wrap:anywhere}
dl{margin:0}dl div{display:grid;grid-template-columns:130px minmax(0,1fr);gap:16px;padding:18px 0;border-top:1px solid #ccd6d0}
dt{color:#55655c}dd{margin:0;overflow-wrap:anywhere}code{font-size:14px}
footer{margin-top:36px;display:flex;gap:24px;flex-wrap:wrap}a{color:#22628c;text-underline-offset:4px}
@media(max-width:480px){main{padding:28px 20px}header strong{font-size:20px}dl div{grid-template-columns:1fr;gap:6px}.release{font-size:40px}}
</style></head><body><main>
<header><img src="https://upload.wikimedia.org/wikipedia/commons/3/39/Kubernetes_logo_without_workmark.svg" alt="Kubernetes"><strong>K3s Release</strong><span class="status">Healthy</span></header>
<h1>Demo application</h1><p class="release">v${escapeHtml(version)}</p>
<dl><div><dt>Commit</dt><dd><code>${escapeHtml(revision)}</code></dd></div>
<div><dt>Pod</dt><dd><code>${escapeHtml(release.hostname)}</code></dd></div>
<div><dt>Delivery</dt><dd>GitHub Actions &rarr; GitHub Container Registry &rarr; Flux CD</dd></div></dl>
<footer><a href="/demo/version.json">Release JSON</a><a href="/healthz">Health</a></footer>
</main></body></html>`;
    } else {
      status = 404;
      content = JSON.stringify({ error: 'Not found' });
    }
    response.writeHead(status, { 'Content-Type': contentType });
    response.end(request.method === 'HEAD' ? undefined : content);
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const server = createApp({
    version: process.env.APP_VERSION || '1.0.0',
    revision: process.env.VCS_REF || 'local',
  });
  server.listen(8080, '0.0.0.0');
  const shutdown = () => server.close(() => process.exit(0));
  process.on('SIGTERM', shutdown);
  process.on('SIGINT', shutdown);
}