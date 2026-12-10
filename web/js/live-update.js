import { showReleaseNotice } from './release-notice.js';

let version;
let edited = false;
let prompt;
for (const event of ['input', 'change']) {
  document.addEventListener(event, () => { edited = true; }, true);
}

function offerReload() {
  if (prompt) return;
  prompt = document.createElement('aside');
  prompt.className = 'reload-notice';
  prompt.setAttribute('role', 'status');
  const button = document.createElement('button');
  button.textContent = '刷新页面';
  button.onclick = () => location.reload();
  prompt.append('页面有更新，请先保存正在编辑的内容。', button);
  document.body.append(prompt);
}

function apply(next) {
  if (version && next.style !== version.style) {
    for (const link of document.querySelectorAll('link[rel="stylesheet"]')) {
      const url = new URL(link.href);
      url.searchParams.set('v', next.style);
      link.href = url.href;
    }
  }
  if (version && next.page !== version.page) {
    if (edited || document.querySelector('dialog[open], iframe.workspace-canvas')) offerReload();
    else { location.reload(); return; }
  }
  version = next;
  showNotice();
}

let showing = false;
async function showNotice() {
  if (!version || showing) return;
  showing = true;
  try { await showReleaseNotice(version.version); }
  catch (err) { console.warn('更新日志读取失败', err); }
  finally { showing = false; }
}
document.addEventListener('visibilitychange', showNotice);
document.addEventListener('close', showNotice, true);

let socket, retry, delay = 500;
function connect() {
  if (socket) return;
  const url = new URL('/api/updates', location.href);
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const current = socket = new WebSocket(url);
  current.onmessage = ({data}) => {
    if (socket !== current) return;
    const {type, payload} = JSON.parse(data);
    if (!['snapshot', 'update'].includes(type) || !payload?.version || !payload.style || !payload.page) return;
    delay = 500;
    apply(payload);
  };
  current.onclose = () => {
    if (socket !== current) return;
    socket = null;
    retry = setTimeout(connect, delay);
    delay = Math.min(delay * 2, 15000);
  };
}
window.addEventListener('pagehide', () => {
  clearTimeout(retry);
  const current = socket;
  socket = null;
  current?.close();
});
window.addEventListener('pageshow', connect);
connect();
