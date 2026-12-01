// Renders a portfolio slide deck (1600x1000 PNGs) from a JSON spec using an isolated Playwright Chromium.
// Usage: node build-deck.mjs <spec.json>
// Env:   PLAYWRIGHT_DIR  folder whose node_modules holds `playwright` (default: first of the known installs)
// Spec:  see SKILL.md. Output: <spec.out>/NN-<slug>.png and <spec.out>/_html/NN.html (kept for debugging).
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const specPath = process.argv[2];
if (!specPath) { console.error('usage: node build-deck.mjs <spec.json>'); process.exit(1); }
const spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));
const W = spec.width || 1600, H = spec.height || 1000;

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

// PNG width and height straight from the IHDR chunk, so crops can be computed without loading the image.
function pngSize(p) {
  const b = fs.readFileSync(p);
  return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
}

// An image, optionally zoomed into `crop` = [x, y, w, h] in fractions of the original.
// A 3-number crop [x, y, w] takes its height from `targetAr` (width / height of the slot), so the slot is filled exactly.
function img(p, crop, extraStyle = '', targetAr) {
  if (!crop) return `<img src="${url(p)}" style="${extraStyle}">`;
  const { w, h } = pngSize(p);
  const cx = crop[0], cy = crop[1], cw = crop[2];
  const ch = crop.length > 3 ? crop[3] : (cw * w) / (targetAr * h);
  const ar = (cw * w) / (ch * h);
  return `<div class="crop" style="aspect-ratio:${ar};${extraStyle}"><img src="${url(p)}" style="width:${100 / cw}%;margin-left:${-cx / cw * 100}%;margin-top:${-(cy * h) / (cw * w) * 100}%"></div>`;
}

const asObj = x => (typeof x === 'string' ? { src: x } : x);

function phone(x, h) {
  const o = asObj(x);
  return `<div class="phone" style="height:${h}px"><div class="screen">${img(o.src, o.crop, `height:100%`)}</div></div>`;
}
function browser(x, w, visH = 620) {
  const o = asObj(x);
  return `<div class="browser" style="width:${w}px"><div class="bar"><i></i><i></i><i></i></div>${img(o.src, o.crop, 'width:100%', w / visH)}</div>`;
}
function art(x, h) {
  const o = asObj(x);
  return `<div class="art" style="height:${h}px">${img(o.src, o.crop, 'height:100%')}</div>`;
}

function text(s, opts = {}) {
  const points = (s.points || []).map(p => `<li>${esc(p)}</li>`).join('');
  return `<div class="text" style="${opts.style || ''}">
    ${s.kicker ? `<div class="kicker">${esc(s.kicker)}</div>` : ''}
    <h2>${esc(s.caption)}</h2>
    ${s.sub ? `<p class="sub">${esc(s.sub)}</p>` : ''}
    ${points ? `<ul>${points}</ul>` : ''}
  </div>`;
}

const layouts = {
  title(s) {
    const phones = (s.phones || []).map(asObj);
    let media = '';
    if (phones.length) {
      media = `<div class="stackrow">${phones.map((p, i) => {
        const mid = phones.length > 1 && i === Math.floor(phones.length / 2);
        return `<div style="margin-top:${mid ? 0 : 90}px;${i ? 'margin-left:-40px;' : ''}z-index:${mid ? 2 : 1}">${phone(p, mid ? 700 : 620)}</div>`;
      }).join('')}</div>`;
    } else if (s.desktop) media = `<div class="abs" style="right:-120px;top:150px">${browser(s.desktop, 980)}</div>`;
    else if (s.arts) media = `<div class="stackrow">${s.arts.map((a, i) => `<div style="margin-left:${i ? 24 : 0}px">${art(a, s.artHeight || 620)}</div>`).join('')}</div>`;
    return `<div class="title-text">
      ${s.kicker ? `<div class="kicker">${esc(s.kicker)}</div>` : ''}
      <h1>${esc(s.title)}</h1>
      <p class="tag">${esc(s.tagline)}</p>
      <div class="chips">${(s.chips || []).map(c => `<span>${esc(c)}</span>`).join('')}</div>
    </div><div class="media">${media}</div>`;
  },
  phone(s) {
    const flip = s.flip ? 'flip' : '';
    const extra = s.phone2 ? `<div style="margin-left:-90px;margin-top:70px;z-index:0">${phone(s.phone2, 700)}</div>` : '';
    return `<div class="row ${flip}">${text(s, { style: 'flex:1' })}<div class="stackrow bleed" style="flex:1;justify-content:center">${phone(s.phone, s.phone2 ? 800 : 880)}${extra}</div></div>`;
  },
  phones(s) {
    const n = s.phones.length;
    return `<div class="topcap">${text(s)}</div>
    <div class="stackrow bleed-bottom" style="gap:${n > 2 ? 36 : 60}px">${s.phones.map((p, i) => `<div style="margin-top:${n === 3 && i === 1 ? 0 : (n === 3 ? 50 : 0)}px">${phone(p, s.phoneHeight || (n > 2 ? 720 : 740))}</div>`).join('')}</div>`;
  },
  desktop(s) {
    return `<div class="topcap left">${text(s)}</div>
    <div class="abs" style="left:50%;transform:translateX(-50%);top:${s.top || 330}px">${browser(s.desktop, s.width || 1408, s.visH || 580)}</div>`;
  },
  combo(s) {
    return `<div class="topcap left">${text(s)}</div>
    <div class="abs" style="right:80px;top:${s.top || 330}px">${browser(s.desktop, s.width || 1180, s.visH || 580)}</div>
    <div class="abs" style="left:70px;top:520px;z-index:3">${phone(s.phone, s.phoneHeight || 600)}</div>`;
  },
  arts(s) {
    const n = s.arts.length;
    return `<div class="topcap">${text(s)}</div>
    <div class="stackrow bleed-bottom" style="gap:36px">${s.arts.map((a, i) => `<div style="margin-top:${n === 3 && i !== 1 ? 40 : 0}px">${art(a, s.artHeight || 700)}</div>`).join('')}</div>`;
  },
  art(s) {
    return `<div class="row ${s.flip ? 'flip' : ''}">${text(s, { style: 'flex:1' })}<div class="stackrow bleed" style="flex:1.1;justify-content:center">${art(s.art, s.artHeight || 760)}</div></div>`;
  },
  full(s) {
    return `<div class="fullimg">${img(s.image, s.crop, 'width:100%;height:100%;object-fit:cover')}</div><div class="fullcap">${text(s)}</div>`;
  },
  stats(s) {
    return `<div class="topcap left">${text(s)}</div>
    <div class="tiles">${s.tiles.map(t => `<div class="tile"><b>${esc(t.big)}</b><span>${esc(t.label)}</span></div>`).join('')}</div>
    <div class="chips big">${(s.chips || []).map(c => `<span>${esc(c)}</span>`).join('')}</div>`;
  },
};

function css(t) {
  return `
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{width:${W}px;height:${H}px;overflow:hidden}
  body{background:${t.bg};color:${t.ink};font-family:${t.font};position:relative}
  .glow{position:absolute;inset:0;background:radial-gradient(900px 700px at 85% 15%,${t.glow},transparent 70%),radial-gradient(700px 600px at 5% 100%,${t.glow2 || t.glow},transparent 70%)}
  .slide{position:absolute;inset:0;padding:84px 96px}
  .kicker{font-size:22px;letter-spacing:.18em;text-transform:uppercase;color:${t.accent};font-weight:700;margin-bottom:22px}
  h1{font-family:${t.display};font-size:112px;line-height:.98;letter-spacing:-.03em;font-weight:${t.h1w || 800}}
  h2{font-family:${t.display};font-size:68px;line-height:1.04;letter-spacing:-.02em;font-weight:${t.h1w || 800};max-width:760px}
  .sub{font-size:30px;line-height:1.35;color:${t.muted};margin-top:22px;max-width:700px}
  ul{list-style:none;margin-top:30px}
  li{font-size:30px;color:${t.ink};padding:10px 0 10px 40px;position:relative;opacity:.92}
  li:before{content:"";position:absolute;left:0;top:23px;width:16px;height:16px;border-radius:50%;background:${t.accent}}
  .tag{font-size:40px;line-height:1.28;color:${t.muted};margin-top:30px;max-width:680px}
  .chips{display:flex;flex-wrap:wrap;gap:12px;margin-top:44px;max-width:700px}
  .chips span{font-size:23px;padding:10px 22px;border-radius:999px;border:2px solid ${t.line};color:${t.ink};background:${t.chip}}
  .chips.big{margin-top:60px;max-width:1300px}
  .chips.big span{font-size:30px;padding:14px 30px}
  .title-text{position:absolute;left:96px;top:0;bottom:0;width:760px;display:flex;flex-direction:column;justify-content:center}
  .media{position:absolute;right:0;top:0;bottom:0;width:760px}
  .media .stackrow{position:absolute;left:0;right:80px;top:140px;justify-content:center}
  .stackrow{display:flex;align-items:flex-start}
  .abs{position:absolute}
  .row{display:flex;align-items:center;height:100%;gap:40px}
  .row.flip{flex-direction:row-reverse}
  .row .bleed{align-self:flex-end;margin-bottom:-110px}
  .topcap{position:relative;text-align:center;display:flex;justify-content:center}
  .topcap.left{text-align:left;justify-content:flex-start}
  .topcap h2{max-width:1100px}
  .topcap:not(.left) .text{display:flex;flex-direction:column;align-items:center}
  .topcap .sub{max-width:900px}
  .bleed-bottom{position:absolute;left:0;right:0;bottom:-90px;justify-content:center;align-items:flex-start}
  .phone{background:${t.frame};border-radius:64px;padding:13px;box-shadow:0 0 0 2px ${t.frameEdge},0 40px 90px rgba(0,0,0,.45),0 10px 24px rgba(0,0,0,.3);position:relative;display:inline-block}
  .phone .screen{height:100%;border-radius:52px;overflow:hidden;background:#000;position:relative}
  .phone .screen:after{content:"";position:absolute;top:12px;left:50%;transform:translateX(-50%);width:26%;height:3.2%;background:#050505;border-radius:99px}
  .phone img,.phone .crop{display:block}
  .phone .crop{height:100%}
  .crop{overflow:hidden;position:relative}
  .crop img{display:block;position:relative}
  .browser{background:${t.frame};border-radius:22px;overflow:hidden;box-shadow:0 0 0 2px ${t.frameEdge},0 50px 100px rgba(0,0,0,.45)}
  .browser .bar{height:38px;display:flex;align-items:center;gap:9px;padding:0 18px;background:${t.bar}}
  .browser .bar i{width:13px;height:13px;border-radius:50%;background:${t.dots}}
  .browser img{display:block}
  .art{border-radius:34px;overflow:hidden;box-shadow:0 0 0 2px ${t.frameEdge},0 40px 90px rgba(0,0,0,.4);display:inline-block}
  .art img,.art .crop{height:100%;display:block}
  .fullimg{position:absolute;inset:0}
  .fullcap{position:absolute;left:0;right:0;bottom:0;padding:70px 96px 64px;background:linear-gradient(transparent,${t.scrim} 55%)}
  .fullcap h2{max-width:1200px}
  .tiles{position:absolute;left:96px;right:96px;top:400px;display:flex;gap:28px}
  .tile{flex:1;border-radius:28px;padding:44px 40px;background:${t.chip};border:2px solid ${t.line}}
  .tile b{display:block;font-family:${t.display};font-size:84px;letter-spacing:-.03em;color:${t.accent};line-height:1}
  .tile span{display:block;font-size:28px;color:${t.muted};margin-top:18px;line-height:1.3}
  .chips.big{position:absolute;left:96px;right:96px;top:700px}
  .foot{position:absolute;left:96px;bottom:34px;font-size:20px;letter-spacing:.14em;text-transform:uppercase;color:${t.muted};opacity:.75;z-index:9}
  .num{position:absolute;right:96px;bottom:34px;font-size:20px;color:${t.muted};opacity:.75;z-index:9}
  ${t.extraCss || ''}`;
}

const outDir = path.resolve(spec.out);
fs.mkdirSync(path.join(outDir, '_html'), { recursive: true });
const browserInst = await chromium.launch({ executablePath: findChrome(), headless: true });
const ctx = await browserInst.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, locale: 'en-US' });
const page = await ctx.newPage();

const total = spec.slides.length;
for (let i = 0; i < total; i++) {
  const s = spec.slides[i];
  if (!layouts[s.type]) throw new Error(`unknown slide type ${s.type}`);
  const nn = String(i + 1).padStart(2, '0');
  const body = layouts[s.type](s);
  const hideFoot = s.type === 'full';
  const html = `<!doctype html><meta charset="utf-8"><style>${css(spec.theme)}</style>
  <body><div class="glow"></div><div class="slide">${body}</div>
  ${hideFoot ? '' : `<div class="foot">${esc(spec.name)}</div><div class="num">${i + 1} / ${total}</div>`}</body>`;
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
