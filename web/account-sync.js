/** Notify other open pages on this origin that the account may have changed. */
const channelName = 'foliorill-account';
const storageKey = 'foliorill-account-notice';
const operations = new Set(['login','register','logout','recover','password','account','recovery-code']);
const listeners = new Set();
const seen = new Set();
let channel;
function dispatch(operation) {
  if (operations.has(operation)) for (const listener of listeners) listener(operation);
}
function receive(value, notify = true) {
  if (!value || typeof value !== 'object' || !operations.has(value.operation) ||
      typeof value.notice !== 'string' || !value.notice.length || value.notice.length > 128 || seen.has(value.notice)) return;
  seen.add(value.notice);
  if (seen.size > 32) seen.delete(seen.values().next().value);
  if (notify) dispatch(value.operation);
}
function readStored(raw, notify = true) {
  try { receive(JSON.parse(raw), notify); } catch {}
}
function checkStored(notify = true) {
  try { readStored(localStorage.getItem(storageKey), notify); } catch {}
}
// A page opens in its current server session; earlier notices are not new changes.
checkStored(false);
try {
  if (typeof BroadcastChannel === 'function') {
    channel = new BroadcastChannel(channelName);
    channel.addEventListener('message', ({data}) => {
      if (typeof data === 'string') dispatch(data); // Earlier releases send the operation alone.
      else receive(data);
    });
  }
} catch {}
// A write immediately followed by removal can be coalesced into no storage
// event. Only the last operation and a random notice ID are retained.
window.addEventListener('storage', (event) => {
  if (event.key === storageKey && event.newValue) readStored(event.newValue);
});
const resume = () => { if (!document.hidden) checkStored(); };
window.addEventListener('focus', resume);
window.addEventListener('pageshow', resume);
document.addEventListener('visibilitychange', resume);
export function onAccountChange(handler) {
  listeners.add(handler);
  return () => listeners.delete(handler);
}
export function announceAccountChange(operation) {
  if (!operations.has(operation)) return;
  const value = {operation, notice: Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2)};
  receive(value, false);
  // Pages in the same browser may have different channel capabilities.
  let stored = false;
  try { localStorage.setItem(storageKey, JSON.stringify(value)); stored = true; } catch {}
  try { channel?.postMessage(stored ? value : operation); } catch {}
}
