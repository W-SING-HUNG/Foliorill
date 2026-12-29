// Short-lived presentation effects only; the document always owns its final state.
const ease = 'cubic-bezier(.2,.8,.2,1)';
const active = new Map();
const curves = new Map();
const preference = typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce)') : null;
const supportsLinear = globalThis.CSS?.supports?.('animation-timing-function', 'linear(0, 1)') === true;
let library = null;
// Loading a presentation dependency must never block the application's controls.
export const motionReady = import('./vendor/motion-15.0.3.js')
  .then(value => { library = value; return true; }, () => false);

export function reduced() { return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches; }
function canAnimate(node) {
  return node?.isConnected && typeof node.animate === 'function' && !reduced() && !document.hidden;
}
function bounded(value, fallback, low, high) {
  return Number.isFinite(value) ? Math.min(high, Math.max(low, value)) : fallback;
}
function springTiming(duration, input) {
  const fallback = { duration, easing: ease };
  if (!library || !supportsLinear) return fallback;
  const options = { keyframes: [0, 1], duration, bounce: .12 };
  const configuration = input && typeof input === 'object' ? input : {};
  const limits = {
    bounce: [-.7, .45], visualDuration: [.1, 1.4],
    stiffness: [40, 800], damping: [5, 100], mass: [.3, 4], velocity: [-1, 1],
  };
  for (const [name, [minimum, maximum]] of Object.entries(limits)) {
    if (Number.isFinite(configuration[name])) options[name] = bounded(configuration[name], options[name], minimum, maximum);
  }
  const key = JSON.stringify(options);
  if (curves.has(key)) return curves.get(key);
  let timing = fallback;
  try {
    const generated = library.spring(options).toString();
    const parts = generated.match(/^(\d+(?:\.\d+)?)ms (linear\(.+\))$/);
    if (parts && Number(parts[1]) > 0 && CSS.supports('animation-timing-function', parts[2])) {
      timing = { duration: Math.min(1600, Number(parts[1])), easing: parts[2] };
    }
  } catch {
    // Older engines or unsupported easing options retain the ordinary, short curve.
  }
  if (curves.size >= 48) curves.delete(curves.keys().next().value);
  curves.set(key, timing);
  return timing;
}

export function cancel(node) {
  const previous = active.get(node);
  if (!previous) return;
  active.delete(node);
  previous.cancel();
}
export function cancelAll() {
  for (const node of [...active.keys()]) cancel(node);
}
export function cancelWithin(root) {
  if (!root) return;
  for (const node of [...active.keys()]) {
    if (root === node || root.contains?.(node) || !node.isConnected) cancel(node);
  }
}
function finish(node, animation) {
  if (active.get(node) === animation) active.delete(node);
}
export function play(node, frames, options = {}) {
  cancel(node);
  if (!canAnimate(node) || !Array.isArray(frames) || frames.length < 2) return null;
  const duration = bounded(options.duration, 340, 0, 1600);
  if (duration === 0) return null;
  const delay = bounded(options.delay, 0, 0, 400);
  const timing = options.easing === 'spring'
    ? springTiming(duration, options.spring)
    : { duration, easing: typeof options.easing === 'string' ? options.easing : ease };
  let animation;
  // Backwards fill makes staged entries coherent; no forwards fill or style commits.
  try {
    animation = node.animate(frames, { ...timing, delay, fill: 'backwards' });
  } catch {
    try { animation = node.animate(frames, { duration, easing: ease, delay, fill: 'backwards' }); }
    catch { return null; }
  }
  active.set(node, animation);
  animation.finished.then(
    () => finish(node, animation),
    () => finish(node, animation)
  );
  return animation;
}
export function enter(node, { distance = 12, duration = 340, delay = 0, scale = 1, spring = false } = {}) {
  return play(node, [
    { opacity: .68, transform: `translateY(${distance}px) scale(${scale})` },
    { opacity: 1, transform: 'translateY(0) scale(1)' }
  ], { duration, delay, easing: spring ? 'spring' : ease, spring });
}
export function stagger(interval, { startDelay = 0, from = 'first' } = {}) {
  const step = bounded(interval, 0, 0, 400);
  const start = bounded(startDelay, 0, 0, 400);
  return (index, total) => {
    if (library) return Math.min(400, library.stagger(step, { startDelay: start, from })(index, total));
    const center = from === 'center' ? (total - 1) / 2 : from === 'last' ? total - 1 :
      Number.isFinite(from) ? from : 0;
    return Math.min(400, start + step * Math.abs(center - index));
  };
}
const stopForPreference = event => { if (event.matches) cancelAll(); };
if (preference?.addEventListener) preference.addEventListener('change', stopForPreference);
else preference?.addListener?.(stopForPreference);
document.addEventListener('visibilitychange', () => { if (document.hidden) cancelAll(); });
window.addEventListener('pagehide', cancelAll);
