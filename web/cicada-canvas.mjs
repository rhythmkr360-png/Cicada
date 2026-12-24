/** Local Canvas 2D host for the explicitly enabled Cicada Wasm browser ABI.
 * The JavaScript side only supplies platform operations, never animation math.
 * Draw calls return i64 status (0n success, -1n invalid arguments).
 */
const ok = 0n, invalid = -1n;
const finite = (...xs) => xs.every(Number.isFinite);
const limit = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
function rgba(red, green, blue, alpha) {
  if (!finite(red, green, blue, alpha)) return null;
  return `rgba(${limit(red,0,255)}, ${limit(green,0,255)}, ${limit(blue,0,255)}, ${limit(alpha,0,1)})`;
}

export function canvasImports(ctx, dimensions, log = console.log) {
  return {
    'cicada.host': {
      print_i: value => log(value.toString()),
      print_d: value => log(value),
      print_b: value => log(Boolean(value)),
    },
    'cicada.browser': {
      clear(red,green,blue,alpha) {
        const color = rgba(red,green,blue,alpha);
        if (color === null) return invalid;
        const { width, height } = dimensions();
        ctx.clearRect(0,0,width,height);
        ctx.fillStyle = color;
        ctx.fillRect(0,0,width,height);
        return ok;
      },
      circle(x,y,radius,red,green,blue,alpha) {
        const color = rgba(red,green,blue,alpha);
        if (color === null || !finite(x,y,radius) || radius < 0) return invalid;
        ctx.beginPath(); ctx.arc(x,y,radius,0,Math.PI*2);
        ctx.fillStyle = color; ctx.fill(); return ok;
      },
      rect(x,y,width,height,red,green,blue,alpha) {
        const color = rgba(red,green,blue,alpha);
        if (color === null || !finite(x,y,width,height) || width < 0 || height < 0) return invalid;
        ctx.fillStyle = color; ctx.fillRect(x,y,width,height); return ok;
      },
      line(x1,y1,x2,y2,width,red,green,blue,alpha) {
        const color = rgba(red,green,blue,alpha);
        if (color === null || !finite(x1,y1,x2,y2,width) || width <= 0) return invalid;
        ctx.beginPath(); ctx.moveTo(x1,y1); ctx.lineTo(x2,y2);
        ctx.lineWidth = width; ctx.strokeStyle = color; ctx.stroke(); return ok;
      },
      sin: Math.sin, cos: Math.cos, atan2: Math.atan2,
    },
  };
}

/** Frame contract: (t:d,dt:d,w:d,h:d,px:d,py:d,down:b)i.
 * Time is elapsed animation seconds, dt clamped for long frame gaps,
 * geometry in CSS pixels. The initial pointer is at the canvas centre.
 * The caller may supply local bytes/Module instead of a URL.
 */
export async function mountCanvas(canvas, source, {
  frame = 'frame', autoStart = true, maxDelta = 0.05,
  log = console.log, onError = error => console.error(error),
} = {}) {
  if (!finite(maxDelta) || maxDelta <= 0) throw new RangeError('maxDelta must be positive');
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('Canvas 2D not available');
  let width = 1, height = 1, px = .5, py = .5, down = false;
  let touched = false, pointerId = null;
  let alive = true, playing = false, request = 0, last = null, elapsed = 0;
  const dimension = () => ({width,height});
  function resize() {
    const box = canvas.getBoundingClientRect();
    width = Math.max(1, box.width); height = Math.max(1, box.height);
    const dpr = limit(globalThis.devicePixelRatio || 1, 1, 3);
    const w = Math.max(1, Math.round(width*dpr)), h = Math.max(1, Math.round(height*dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w; canvas.height = h;
    }
    ctx.setTransform(canvas.width/width,0,0,canvas.height/height,0,0);
    px = touched ? limit(px,0,width) : width/2;
    py = touched ? limit(py,0,height) : height/2;
    return dimension();
  }
  const imports = canvasImports(ctx,dimension,log);
  let code = source;
  if (typeof source === 'string' || source instanceof URL) {
    const url = new URL(source, document.baseURI);
    if (url.origin !== globalThis.location.origin) throw new Error('Wasm URL must be same-origin; pass bytes for another source');
    const response = await fetch(url, {redirect:'error'});
    if (!response.ok) throw new Error(`Wasm load failed: ${response.status}`);
    code = await response.arrayBuffer();
  }
  const result = await WebAssembly.instantiate(code,imports);
  const instance = result instanceof WebAssembly.Instance ? result : result.instance;
  const step = instance.exports[frame];
  if (typeof step !== 'function') throw new Error(`Missing Wasm frame export: ${frame}`);
  if (step.length !== 7) throw new Error('Frame export must have seven scalar parameters');
  function render(time = elapsed, dt = 0) {
    if (!alive) throw new Error('Canvas animation has been destroyed');
    if (!finite(time,dt) || dt < 0) throw new RangeError('Invalid frame time');
    return step(time,dt,width,height,px,py,down ? 1 : 0);
  }
  function handle(event) {
    if (!alive || !playing) return;
    request = 0;
    const dt = last === null ? 0 : limit((event-last)/1000,0,maxDelta);
    last = event; elapsed += dt;
    try { render(elapsed,dt); }
    catch (error) { stop(); onError(error); return; }
    if (playing && alive) request = requestAnimationFrame(handle);
  }
  function start() {
    if (!alive) throw new Error('Canvas animation has been destroyed');
    if (playing) return;
    playing = true; last = null; request = requestAnimationFrame(handle);
  }
  function stop() {
    playing = false; last = null;
    if (request) cancelAnimationFrame(request);
    request = 0;
  }
  function locate(event) {
    const box = canvas.getBoundingClientRect();
    touched = true;
    px = limit(event.clientX-box.left,0,width);
    py = limit(event.clientY-box.top,0,height);
  }
  function pointerDown(event) {
    if (pointerId !== null && pointerId !== event.pointerId) return;
    locate(event); down = true; pointerId = event.pointerId;
    try { canvas.setPointerCapture?.(event.pointerId); } catch { /* synthetic event */ }
  }
  function pointerMove(event) {
    if (pointerId === null || pointerId === event.pointerId) locate(event);
  }
  function pointerUp(event) {
    if (pointerId !== event.pointerId) return;
    locate(event); down = false; pointerId = null;
  }
  function pointerCancel(event) {
    if (pointerId !== event.pointerId) return;
    down = false; pointerId = null;
  }
  const listeners = [
    ['pointerdown',pointerDown], ['pointermove',pointerMove],
    ['pointerup',pointerUp], ['pointercancel',pointerCancel],
    ['lostpointercapture',pointerCancel],
  ];
  for (const [event,fn] of listeners) canvas.addEventListener(event,fn);
  const redraw = () => {
    if (!alive) return;
    resize();
    if (!playing) {
      try { render(); } catch (error) { onError(error); }
    }
  };
  const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(redraw) : null;
  observer?.observe(canvas);
  globalThis.addEventListener('resize',redraw);
  function destroy() {
    if (!alive) return;
    stop(); alive = false; observer?.disconnect();
    globalThis.removeEventListener('resize',redraw);
    for (const [event,fn] of listeners) canvas.removeEventListener(event,fn);
    if (pointerId !== null) {
      try { canvas.releasePointerCapture?.(pointerId); } catch {}
    }
    pointerId = null; down = false;
  }
  resize();
  try { render(); }
  catch (error) { destroy(); throw error; }
  if (autoStart) start();
  return {
    instance, start, stop, resize, render, destroy,
    get running() { return playing; },
    get time() { return elapsed; },
    get size() { return dimension(); },
    get pointer() { return {x:px,y:py,down}; },
  };
}
