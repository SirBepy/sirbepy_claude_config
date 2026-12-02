// Renders a portfolio slide deck (1600x1000 PNGs) from a JSON spec using an isolated Playwright Chromium.
// Usage: node build-deck.mjs <spec.json>
// Env:   PLAYWRIGHT_DIR  folder whose node_modules holds `playwright` (default: first of the known installs)
// Spec:  see SKILL.md. Output: <spec.out>/NN-<slug>.png and <spec.out>/_html/NN.html (kept for debugging).
//
// Layout rules baked in (Joe's feedback on the first decks):
// - Every slide keeps a safe margin (M left/right, BOT bottom): nothing bleeds off an edge or touches the bottom.
// - The header is measured first, then the media is fitted into the space that is left and centred in it,
//   so a one-line and a two-line caption both leave no odd gap.
// - Desktop frames use a normal 16:9 screen, never a super-wide strip.
// - The project name is a faint label top left; there is no page number and no footer band.
// - Stats slides are one block (header, tiles, bullets, chips) centred vertically, so there is no gap under the header.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const specPath = process.argv[2];
if (!specPath) { console.error('usage: node build-deck.mjs <spec.json>'); process.exit(1); }
const spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));
const W = spec.width || 1600, H = spec.height || 1000;
const M = 80, BOT = 64, TOP = 62, GAP = 30, BAR = 38;

const candidates = [
  process.env.PLAYWRIGHT_DIR,
  'C:/Users/tecno/Desktop/Projects/job-hunt/.for_bepy/portfolio-candidates/_tools',
].filter(Boolean);
let chromium;
for (const dir of candidates) {
  try { chromium = createRequire(path.join(dir, 'x.js'))('playwright').chromium; break; } catch {}
}
if (!chromium) { console.error('playwright not found: set PLAYWRIGHT_DIR to a folder with node_modules/playwright'); process.exit(1); }

function findChrome() {
  const base = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright');
  if (!fs.existsSync(base)) return undefined;
  const dirs = fs.readdirSync(base).filter(d => /^chromium-\d+$/.test(d)).sort((a, b) => parseInt(b.split('-')[1]) - parseInt(a.split('-')[1]));
  for (const d of dirs) {
    const exe = path.join(base, d, 'chrome-win64', 'chrome.exe');
    if (fs.existsSync(exe)) return exe;
  }
}

const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const url = p => pathToFileURL(path.resolve(p)).href;
const asObj = x => (typeof x === 'string' ? { src: x } : x);

// PNG width and height straight from the IHDR chunk, so crops can be computed without loading the image.
function pngSize(p) {
  const b = fs.readFileSync(p);
  return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
}
// Width / height of what the slot shows (crop applied), so a row can be sized before it is rendered.
function aspect(x) {
  const o = asObj(x);
  const { w, h } = pngSize(o.src);
  if (!o.crop) return w / h;
  const c = o.crop;
  return c.length > 3 ? (c[2] * w) / (c[3] * h) : w / h;
}

// An image, optionally zoomed into `crop` = [x, y, w, h] in fractions of the original.
// A 3-number crop [x, y, w] takes its height from `targetAr` (width / height of the slot), so the slot is filled exactly.
// The crop is clamped inside the source so a slot taller than the image never shows an empty strip.
function img(p, crop, extraStyle = '', targetAr) {
  if (!crop) return `<img src="${url(p)}" style="${extraStyle}">`;
  const { w, h } = pngSize(p);
  let [cx, cy, cw, ch] = crop;
  if (ch === undefined) ch = (cw * w) / (targetAr * h);
  if (ch > 1) { cw /= ch; ch = 1; }
  cx = Math.min(cx, 1 - cw); cy = Math.min(cy, 1 - ch);
  const ar = (cw * w) / (ch * h);
  return `<div class="crop" style="aspect-ratio:${ar};${extraStyle}"><img src="${url(p)}" style="width:${100 / cw}%;margin-left:${-cx / cw * 100}%;margin-top:${-(cy * h) / (cw * w) * 100}%"></div>`;
}

// Phone frame around a bare screen capture. The frame is 13px padding on each side.
function phone(x, h) {
  const o = asObj(x);
  const sar = aspect(o);
  const w = Math.round((h - 26) * sar + 26);
  return `<div class="phone" style="height:${h}px;width:${w}px"><div class="screen">${img(o.src, o.crop, 'height:100%;width:100%')}</div></div>`;
}
const phoneW = (x, h) => Math.round((h - 26) * aspect(x) + 26);

// Browser frame whose content area is `cw` x `cw / ar` (default 16:9), top bar on top.
function browser(x, cw, ar = 16 / 9) {
  const o = asObj(x);
  const ch = Math.round(cw / ar);
  return `<div class="browser" style="width:${cw}px"><div class="bar"><i></i><i></i><i></i></div><div style="height:${ch}px;overflow:hidden">${img(o.src, o.crop || [0, 0, 1], 'width:100%', ar)}</div></div>`;
}
function art(x, h) {
  const o = asObj(x);
  return `<div class="art" style="height:${h}px">${img(o.src, o.crop, 'height:100%')}</div>`;
}
const artW = (x, h) => Math.round(h * aspect(x));

function header(s, wide) {
  const points = (s.points || []).map(p => `<li>${esc(p)}</li>`).join('');
  return `<div class="kicker">${esc(s.kicker || '')}</div>
    <h2${wide ? ' style="max-width:1300px"' : ''}>${esc(s.caption)}</h2>
    ${s.sub ? `<p class="sub">${esc(s.sub)}</p>` : ''}
    ${points ? `<ul>${points}</ul>` : ''}`;
}
// A row of same-height items centred in a box; shrinks the height so the row fits the slide width.
function row(items, widthAt, htmlAt, h, box, gap, idxH) {
  const total = hh => items.reduce((a, it, i) => a + widthAt(it, idxH ? idxH(i, hh) : hh), 0) + gap * (items.length - 1);
  while (total(h) > W - 2 * M && h > 200) h -= 6;
  const top = box.top + (box.h - h) / 2;
  return `<div class="abs" style="left:0;right:0;top:${top}px;height:${h}px;display:flex;justify-content:center;align-items:center;gap:${gap}px">${items.map((it, i) => htmlAt(it, idxH ? idxH(i, h) : h)).join('')}</div>`;
}

// Text block (measured width, set as s._tw) and media side by side, the pair centred on the slide.
const SIDE_GAP = 90;
function sideGroup(s, textHtml, mediaHtml) {
  return `<div class="abs" style="left:0;right:0;top:0;bottom:0;display:flex;align-items:center;justify-content:center;gap:${SIDE_GAP}px;flex-direction:${s.flip ? 'row-reverse' : 'row'}">
    <div style="width:${s._tw || 600}px;flex:none">${textHtml}</div><div style="flex:none">${mediaHtml}</div></div>`;
}

// Each layout gets `b` = { top, h }: the free area under the measured header.
const layouts = {
  title(s) {
    const phones = (s.phones || []).map(asObj);
    let media = '';
    if (phones.length) {
      const hs = i => (phones.length > 1 && i === Math.floor(phones.length / 2) ? 700 : 620);
      media = phones.map((p, i) => `<div style="${i ? 'margin-left:-40px;' : ''}z-index:${hs(i) > 650 ? 2 : 1}">${phone(p, hs(i))}</div>`).join('');
    } else if (s.desktop) media = browser(s.desktop, 720);
    else if (s.arts) {
      let ah = Math.min(s.artHeight || 700, 760);
      while (s.arts.reduce((a, x) => a + artW(x, ah), 0) + 24 * (s.arts.length - 1) > 700 && ah > 300) ah -= 6;
      media = s.arts.map((a, i) => `<div style="margin-left:${i ? 24 : 0}px">${art(a, ah)}</div>`).join('');
    }
    return `<div class="title-text">
      ${s.kicker ? `<div class="kicker">${esc(s.kicker)}</div>` : ''}
      <h1>${esc(s.title)}</h1>
      <p class="tag">${esc(s.tagline)}</p>
      <div class="chips">${(s.chips || []).map(c => `<span>${esc(c)}</span>`).join('')}</div>
    </div><div class="media">${media}</div>`;
  },
  // Text and media form one group, centred on the slide with a fixed gap, so the picture sits next to its text.
  phone(s) {
    const p1 = asObj(s.phone), p2 = s.phone2 && asObj(s.phone2);
    const h1 = p2 ? 760 : 820, h2 = 660;
    const media = `<div style="display:flex;align-items:flex-end;height:${p2 ? 820 : h1}px">${phone(p1, h1)}${p2 ? `<div style="margin-left:-70px">${phone(p2, h2)}</div>` : ''}</div>`;
    return sideGroup(s, header(s), media);
  },
  phones(s, b) {
    const n = s.phones.length;
    const ph = Math.min(s.phoneHeight || 760, b.h);
    const idx = (i, h) => (n === 3 && i !== 1 ? h - 70 : h);
    return row(s.phones, phoneW, (p, h) => phone(p, h), ph, b, n > 2 ? 44 : 64, idx);
  },
  desktop(s, b) {
    const ar = s.ar || 16 / 9;
    let ch = b.h - BAR;
    let cw = Math.min(Math.round(ch * ar), s.width || 1440);
    ch = Math.round(cw / ar);
    const top = b.top + (b.h - ch - BAR) / 2;
    return `<div class="abs" style="left:${(W - cw) / 2}px;top:${top}px">${browser(s.desktop, cw, ar)}</div>`;
  },
  combo(s, b) {
    const ar = 16 / 9;
    const ph = Math.min(s.phoneHeight || 600, b.h);
    const pw = phoneW(s.phone, ph);
    const pTop = b.top + b.h - ph;
    const bl = M + pw - 60;
    let ch = Math.min((W - M - bl) / ar, b.h - BAR - 56);
    const cw = Math.round(ch * ar);
    return `<div class="abs" style="left:${W - M - cw}px;top:${b.top}px">${browser(s.desktop, cw, ar)}</div>
    <div class="abs" style="left:${M}px;top:${pTop}px;z-index:3">${phone(s.phone, ph)}</div>`;
  },
  arts(s, b) {
    const n = s.arts.length;
    const ah = Math.min(s.artHeight || 760, b.h);
    return row(s.arts, artW, (a, h) => art(a, h), ah, b, 36);
  },
  art(s) {
    const ah = Math.min(s.artHeight || 800, 820);
    return sideGroup(s, header(s), art(s.art, ah));
  },
  // Text beside a narrow, tall app window (e.g. a usage panel), never a stretched wide frame.
  window(s) {
    const o = asObj(s.desktop);
    const ar = aspect(o);
    const ch = 820 - BAR;
    const cw = Math.round(ch * ar);
    return sideGroup(s, header(s), browser(o, cw, ar));
  },
  // One centred block: header, tiles, optional bullet list, chips.
  stats(s) {
    const tiles = (s.tiles || []).map(t => `<div class="tile"><b>${esc(t.big)}</b><span>${esc(t.label)}</span></div>`).join('');
    const bullets = (s.bullets || []).map(p => `<li>${esc(p)}</li>`).join('');
    return `<div class="abs" style="left:${M}px;right:${M}px;top:50%;transform:translateY(-50%)">
      ${header({ kicker: s.kicker, caption: s.caption }, true)}
      ${tiles ? `<div class="tiles">${tiles}</div>` : ''}
      ${bullets ? `<ul class="two">${bullets}</ul>` : ''}
      ${(s.chips || []).length ? `<div class="chips big">${s.chips.map(c => `<span>${esc(c)}</span>`).join('')}</div>` : ''}
    </div>`;
  },
};
// Layouts that place their own text block instead of the shared top header.
const selfHeader = new Set(['title', 'phone', 'art', 'stats', 'window']);

function css(t) {
  return `
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{width:${W}px;height:${H}px;overflow:hidden}
  body{background:${t.bg};color:${t.ink};font-family:${t.font};position:relative}
  .glow{position:absolute;inset:0;background:radial-gradient(900px 700px at 85% 15%,${t.glow},transparent 70%),radial-gradient(700px 600px at 5% 100%,${t.glow2 || t.glow},transparent 70%)}
  .brand{position:absolute;left:${M}px;top:24px;font-size:18px;letter-spacing:.2em;text-transform:uppercase;color:${t.muted};opacity:.55;font-weight:600;z-index:9}
  .hdr{position:absolute;left:${M}px;top:${TOP}px;width:1200px}
  .kicker{font-size:22px;letter-spacing:.18em;text-transform:uppercase;color:${t.accent};font-weight:700;margin-bottom:18px}
  h1{font-family:${t.display};font-size:112px;line-height:.98;letter-spacing:-.03em;font-weight:${t.h1w || 800}}
  h2{font-family:${t.display};font-size:60px;line-height:1.05;letter-spacing:-.02em;font-weight:${t.h1w || 800};max-width:1100px}
  .sub{font-size:30px;line-height:1.35;color:${t.muted};margin-top:22px;max-width:700px}
  ul{list-style:none;margin-top:30px}
  li{font-size:30px;color:${t.ink};padding:10px 0 10px 40px;position:relative;opacity:.92}
  li:before{content:"";position:absolute;left:0;top:23px;width:16px;height:16px;border-radius:50%;background:${t.accent}}
  ul.two{columns:2;column-gap:60px;margin-top:40px}
  ul.two li{break-inside:avoid;font-size:27px;line-height:1.3}
  ul.two li:before{top:21px}
  .tag{font-size:40px;line-height:1.28;color:${t.muted};margin-top:30px;max-width:680px}
  .chips{display:flex;flex-wrap:wrap;gap:12px;margin-top:44px;max-width:700px}
  .chips span{font-size:23px;padding:10px 22px;border-radius:999px;border:2px solid ${t.line};color:${t.ink};background:${t.chip}}
  .chips.big{margin-top:40px;max-width:1440px}
  .chips.big span{font-size:28px;padding:12px 28px}
  .title-text{position:absolute;left:${M + 16}px;top:0;bottom:0;width:760px;display:flex;flex-direction:column;justify-content:center}
  .media{position:absolute;right:${M}px;top:0;bottom:0;width:700px;display:flex;align-items:center;justify-content:center}
  .abs{position:absolute}
  .phone{background:${t.frame};border-radius:64px;padding:13px;box-shadow:0 0 0 2px ${t.frameEdge},0 40px 90px rgba(0,0,0,.45),0 10px 24px rgba(0,0,0,.3);position:relative;display:block;flex:none}
  .phone .screen{height:100%;border-radius:52px;overflow:hidden;background:#000;position:relative}
  .phone .screen:after{content:"";position:absolute;top:12px;left:50%;transform:translateX(-50%);width:26%;height:3.2%;background:#050505;border-radius:99px}
  .phone img,.phone .crop{display:block}
  .phone .crop{height:100%}
  .crop{overflow:hidden;position:relative}
  .crop img{display:block;position:relative}
  .browser{background:${t.frame};border-radius:22px;overflow:hidden;box-shadow:0 0 0 2px ${t.frameEdge},0 40px 90px rgba(0,0,0,.45)}
  .browser .bar{height:${BAR}px;display:flex;align-items:center;gap:9px;padding:0 18px;background:${t.bar}}
  .browser .bar i{width:13px;height:13px;border-radius:50%;background:${t.dots}}
  .browser img{display:block}
  .art{border-radius:34px;overflow:hidden;box-shadow:0 0 0 2px ${t.frameEdge},0 40px 90px rgba(0,0,0,.4);display:block;flex:none}
  .art img,.art .crop{height:100%;display:block}
  .art .crop img{height:auto}
  .tiles{display:flex;gap:28px;margin-top:52px}
  .tile{flex:1;border-radius:28px;padding:40px 38px;background:${t.chip};border:2px solid ${t.line}}
  .tile b{display:block;font-family:${t.display};font-size:80px;letter-spacing:-.03em;color:${t.accent};line-height:1}
  .tile span{display:block;font-size:27px;color:${t.muted};margin-top:16px;line-height:1.3}
  ${t.extraCss || ''}`;
}

const outDir = path.resolve(spec.out);
fs.mkdirSync(path.join(outDir, '_html'), { recursive: true });
const browserInst = await chromium.launch({ executablePath: findChrome(), headless: true });
const ctx = await browserInst.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, locale: 'en-US' });
const page = await ctx.newPage();

const total = spec.slides.length;
let curTheme = spec.theme;
const wrap = inner => `<!doctype html><meta charset="utf-8"><style>${css(curTheme)}</style><body><div class="glow"></div>${inner}</body>`;
for (let i = 0; i < total; i++) {
  const s = spec.slides[i];
  if (!layouts[s.type]) throw new Error(`unknown slide type ${s.type}`);
  const nn = String(i + 1).padStart(2, '0');
  curTheme = { ...spec.theme, ...(s.theme || {}) };
  if (['phone', 'art', 'window'].includes(s.type)) {
    // Natural width of the header text (longest line), capped at 640, so the gap to the media is the same on every slide.
    await page.setContent(wrap(`<div class="hdr" style="width:640px">${header(s)}</div>`));
    await page.evaluate(() => document.fonts.ready);
    s._tw = Math.ceil(await page.evaluate(() => {
      let w = 0;
      document.querySelectorAll('.hdr > *, .hdr li').forEach(el => { const r = document.createRange(); r.selectNodeContents(el); for (const q of r.getClientRects()) w = Math.max(w, q.width + (el.tagName === 'LI' ? 40 : 0)); });
      return w;
    })) + 4;
  }
  let inner;
  if (selfHeader.has(s.type)) inner = layouts[s.type](s);
  else {
    // Measure the header first, then fit the media into what is left below it.
    await page.setContent(wrap(`<div class="hdr">${header(s)}</div>`));
    await page.evaluate(() => document.fonts.ready);
    const hh = await page.evaluate(() => document.querySelector('.hdr').getBoundingClientRect().height);
    const top = TOP + hh + GAP;
    inner = `<div class="hdr">${header(s)}</div>${layouts[s.type](s, { top, h: H - BOT - top })}`;
  }
  const brand = s.type === 'title' ? '' : `<div class="brand">${esc(spec.name)}</div>`;
  const html = wrap(`${inner}${brand}`);
  const htmlPath = path.join(outDir, '_html', `${nn}.html`);
  fs.writeFileSync(htmlPath, html);
  await page.goto(pathToFileURL(htmlPath).href, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
  const file = path.join(outDir, `${nn}-${s.slug || s.type}.png`);
  await page.screenshot({ path: file });
  const kb = Math.round(fs.statSync(file).size / 1024);
  console.log(`${path.basename(file)} ${kb} KB${kb > 1900 ? '  OVER 2 MB LIMIT, run check-sizes.py' : ''}`);
}
await browserInst.close();
