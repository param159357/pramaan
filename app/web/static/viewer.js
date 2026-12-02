// PRAMAAN evidence viewer: the source PDF page, the stored bbox boxed on top.
//
// A stored bbox is in the page's unrotated space, origin top-left (PyMuPDF / pdfplumber). PDF.js's
// viewport maps PDF user space (origin bottom-left) through rotation and scale, so the bbox is flipped
// into user space and pushed through the viewport transform.
//
// Heavy drawing sheets (vector linework over an aerial image) take PDF.js ten seconds or more per render.
// So the page is drawn once: the server's cached rendering of the same page appears at once, PDF.js renders
// the page a single time at high resolution in the background and replaces it, and pan / zoom only move
// that one surface — they never re-render.
import * as pdfjsLib from '/static/vendor/pdfjs/pdf.min.mjs?v=6.3.289';
pdfjsLib.GlobalWorkerOptions.workerSrc = '/static/vendor/pdfjs/pdf.worker.min.mjs?v=6.3.289';

const docs = new Map();
const getDoc = url => {
  if (!docs.has(url)) docs.set(url, pdfjsLib.getDocument({ url, disableRange: true }).promise);
  return docs.get(url);
};
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const MAX_PX = 8192;   // longest side of the one PDF.js rendering

async function mount(el) {
  if (el._mounted) return;
  el._mounted = true;
  const surface = el.querySelector('.surface'), hl = el.querySelector('.hlbox');
  const loading = el.querySelector('.loading'), mini = el.querySelector('.minimap');
  const bar = el.closest('.ev-right')?.querySelector('.vbar'), state = bar?.querySelector('[data-state]');
  const pageNo = +el.dataset.page, bbox = el.dataset.bbox ? JSON.parse(el.dataset.bbox) : null;
  let page;
  try {
    page = await (await getDoc(el.dataset.src)).getPage(pageNo);
  } catch (e) {
    loading.textContent = 'Could not open this page: ' + e.message;
    return;
  }
  const base = page.getViewport({ scale: 1 });
  let box = null;
  if (bbox && bbox.length === 4) {
    const v = page.view, [a, b, c, d, e, f] = base.transform;
    const pt = (x, y) => [a * x + c * y + e, b * x + d * y + f];
    const p0 = pt(v[0] + bbox[0], v[3] - bbox[1]), p1 = pt(v[0] + bbox[2], v[3] - bbox[3]);
    box = { x0: Math.min(p0[0], p1[0]), y0: Math.min(p0[1], p1[1]), x1: Math.max(p0[0], p1[0]), y1: Math.max(p0[1], p1[1]) };
    const pad = 3;   // a few points of air so the box frames the text instead of touching it
    Object.assign(hl.style, {
      left: (box.x0 - pad) / base.width * 100 + '%', top: (box.y0 - pad) / base.height * 100 + '%',
      width: (box.x1 - box.x0 + 2 * pad) / base.width * 100 + '%', height: (box.y1 - box.y0 + 2 * pad) / base.height * 100 + '%',
    });
    hl.hidden = false;
  }
  const W = () => el.clientWidth, H = () => el.clientHeight;
  const fitScale = () => Math.min(W() / base.width, H() / base.height) * 0.98;
  const boxScale = () => {
    if (!box) return fitScale();
    const bw = Math.max(box.x1 - box.x0, 3), bh = Math.max(box.y1 - box.y0, 3);
    // the box takes about a fifth of the view: legible, with its row and column around it
    return clamp(Math.min(W() * 0.2 / bw, H() * 0.12 / bh), fitScale(), 7);
  };
  let s = boxScale(), ox = 0, oy = 0;

  function clampOffsets() {
    const pw = base.width * s, ph = base.height * s;
    ox = pw <= W() ? (pw - W()) / 2 : clamp(ox, 0, pw - W());
    oy = ph <= H() ? (ph - H()) / 2 : clamp(oy, 0, ph - H());
  }
  function centreOn(cx, cy) { ox = cx * s - W() / 2; oy = cy * s - H() / 2; clampOffsets(); }
  const centreBox = () => box ? centreOn((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2) : centreOn(base.width / 2, base.height / 2);

  function place(dx = 0, dy = 0) {
    surface.style.width = base.width * s + 'px';
    surface.style.height = base.height * s + 'px';
    surface.style.transform = `translate(${-ox + dx}px, ${-oy + dy}px)`;
    if (mini && mini._m) {
      const m = mini._m, vw = mini.querySelector('.vw');
      vw.style.left = Math.max(0, (ox - dx) / s * m) + 'px';
      vw.style.top = Math.max(0, (oy - dy) / s * m) + 'px';
      vw.style.width = Math.min(base.width * m, W() / s * m) + 'px';
      vw.style.height = Math.min(base.height * m, H() / s * m) + 'px';
    }
    const z = bar?.querySelector('[data-zoom]');
    if (z) z.textContent = Math.round(s * 100) + '%';
    // too small to see at this zoom: ring it
    if (box) hl.classList.toggle('small', Math.max(box.x1 - box.x0, box.y1 - box.y0) * s < 16);
  }

  // 1. at once: the server's rendering of the same page, from its cache
  const img = new Image();
  img.className = 'pageimg';
  img.alt = `page ${pageNo}`;
  img.onload = () => { loading.hidden = true; };
  img.src = el.dataset.png;
  surface.prepend(img);
  centreBox();
  place();
  if (box) hl.classList.add('pulse');
  if (state) state.textContent = 'page image';

  // 2. in the background: PDF.js, once, at the resolution the box needs
  (async () => {
    const r = Math.min(Math.max(boxScale(), 2.5) * (window.devicePixelRatio || 1), MAX_PX / Math.max(base.width, base.height));
    const vp = page.getViewport({ scale: r });
    const canvas = document.createElement('canvas');
    canvas.className = 'pageimg';
    canvas.width = Math.floor(vp.width); canvas.height = Math.floor(vp.height);
    if (state) state.textContent = 'PDF.js rendering…';
    try {
      await page.render({ canvasContext: canvas.getContext('2d'), canvas, viewport: vp }).promise;
    } catch (e) {
      if (state) state.textContent = 'page image (PDF.js: ' + e.message + ')';
      return;
    }
    img.replaceWith(canvas);
    loading.hidden = true;
    if (state) state.textContent = `PDF.js · ${canvas.width}×${canvas.height}`;
  })();

  // minimap: the whole page, with the box marked and the current view outlined
  if (mini) {
    const m = Math.min(190 / base.width, 190 / base.height);
    const mi = mini.querySelector('img');
    mi.width = Math.round(base.width * m); mi.height = Math.round(base.height * m);
    mi.src = el.dataset.thumb;
    mini._m = m;
    const mk = mini.querySelector('.mk');
    if (box) { mk.style.left = ((box.x0 + box.x1) / 2 * m) + 'px'; mk.style.top = ((box.y0 + box.y1) / 2 * m) + 'px'; }
    else mk.hidden = true;
    mini.hidden = false;
    mini.addEventListener('click', ev => {
      const rc = mi.getBoundingClientRect();
      centreOn((ev.clientX - rc.left) / m, (ev.clientY - rc.top) / m); place();
    });
    place();
  }

  function zoom(f, cx = W() / 2, cy = H() / 2) {
    const px = (ox + cx) / s, py = (oy + cy) / s;
    s = clamp(s * f, fitScale() * 0.9, 9);
    ox = px * s - cx; oy = py * s - cy; clampOffsets(); place();
  }
  const actions = {
    in: () => zoom(1.5), out: () => zoom(1 / 1.5),
    fit: () => { s = fitScale(); centreBox(); place(); },
    box: () => { s = boxScale(); centreBox(); place(); hl.classList.remove('pulse'); void hl.offsetWidth; hl.classList.add('pulse'); },
  };
  el._act = a => actions[a] && actions[a]();
  bar?.querySelectorAll('[data-act]').forEach(b => b.addEventListener('click', () => el._act(b.dataset.act)));

  let drag = null;
  el.addEventListener('pointerdown', e => {
    if (e.target.closest('.minimap')) return;
    drag = { x: e.clientX, y: e.clientY }; el.setPointerCapture(e.pointerId); el.classList.add('drag');
  });
  el.addEventListener('pointermove', e => { if (drag) place(e.clientX - drag.x, e.clientY - drag.y); });
  el.addEventListener('pointerup', e => {
    if (!drag) return;
    ox -= e.clientX - drag.x; oy -= e.clientY - drag.y; drag = null; el.classList.remove('drag');
    clampOffsets(); place();
  });
  el.addEventListener('wheel', e => {
    e.preventDefault();
    const rc = el.getBoundingClientRect();
    zoom(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX - rc.left, e.clientY - rc.top);
  }, { passive: false });
  new ResizeObserver(() => { clampOffsets(); place(); }).observe(el);
}

function mountAll(root) { (root || document).querySelectorAll('.pdfview[data-src]').forEach(mount); }
window.PramaanViewer = { mountAll, act: a => document.querySelector('.pdfview')?._act?.(a) };
mountAll();
document.addEventListener('htmx:afterSettle', e => mountAll(e.target));
