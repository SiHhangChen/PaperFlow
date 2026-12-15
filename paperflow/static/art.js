/* Inline line icons and an isometric plot, all rendered locally. */
const PFIcons = {
  crop: '<path d="M8 3H4a1 1 0 0 0-1 1v4m13-5h4a1 1 0 0 1 1 1v4M3 16v4a1 1 0 0 0 1 1h4m8 0h4a1 1 0 0 0 1-1v-4M16 9V8H8l4 4-4 4h8v-1"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 4.45 2.6Q12 12.5 12 14M12 17h.01"/>',
  settings:
    '<path d="m9 4 1-2h4l1 2 2 1 2.2-.2 2 3.5L20 10v4l1.2 1.7-2 3.5L17 19l-2 1-1 2h-4l-1-2-2-1-2.2.2-2-3.5L4 14v-4L2.8 8.3l2-3.5L7 5z"/><circle cx="12" cy="12" r="3.5"/>',
  code: '<path d="M8 6 2 12l6 6m8-12 6 6-6 6m-3-15-2 18"/>',
  file: '<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-7-7Zm0 0v7h7M8 13h8m-8 4h6"/>',
  'file-check':
    '<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-7-7Zm0 0v7h7m-12 6 3 3 5-6"/>',
  sigma: '<path d="M19 7V4H5l8 8-8 8h14v-3"/>',
  play: '<circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4z"/>',
  x: '<path d="M6 6l12 12M6 18 18 6"/>',
  clipboard:
    '<path d="M8 4H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-2"/><rect x="8" y="2" width="8" height="5" rx="1"/>',
  arrow: '<path d="M4 12h16m-7-7 7 7-7 7"/>',
  back: '<path d="M20 12H4m7 7-7-7 7-7"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  right: '<path d="m9 6 6 6-6 6"/>',
  left: '<path d="m15 6-6 6 6 6"/>',
  chip: '<rect x="5" y="5" width="14" height="14" rx="3"/><rect x="9" y="9" width="6" height="6" rx="1.2"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
  adjust:
    '<path d="M3 6h5m4 0h9M3 12h10m4 0h4M3 18h4m4 0h10"/><circle cx="10" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="9" cy="18" r="2"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2.5"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/>',
  plus: '<path d="M5 12h14M12 5v14"/>',
  minus: '<path d="M5 12h14"/>',
  search: '<path d="m16 16 5 5"/><circle cx="10.5" cy="10.5" r="7"/>',
  remove:
    '<path d="M3 6h18m-5 0-1-3H9L8 6m-3 0 1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7"/>',
  failure: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 4h.01"/>',
  download: '<path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3M12 3v12m-5-5 5 5 5-5"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M15 6V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h1"/>',
  toc: '<path d="M8 5h13M8 12h13M8 19h13M3 5h.01M3 12h.01M3 19h.01"/>',
  book: '<path d="M12 6Q8 2 2 4v15q6-2 10 2 4-4 10-2V4q-6-2-10 2v15"/>',
  split: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M12 4v16"/>',
  image:
    '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="m3 16 4-4 5 5 4-6 5 6"/><circle cx="9" cy="8" r="1.6"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  edit: '<path d="m4 15 12-12q1-1 2 0l3 3q1 1 0 2L9 20l-6 1ZM14 5l5 5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  cloud: '<path d="M7 19h-1a5 5 0 0 1-1-10 7 7 0 0 1 13.6 1A4 4 0 0 1 19 18h-2M12 21V11m-4 4 4-4 4 4"/>',
  full: '<path d="M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5"/>',
  globe: '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
};
function icon(name, size) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  for (const [attr, value] of Object.entries({
    width: size || 18,
    height: size || 18,
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    'stroke-width': '1.75',
    'stroke-linecap': 'round',
    'stroke-linejoin': 'round',
    'aria-hidden': 'true',
  }))
    svg.setAttribute(attr, value);
  svg.innerHTML = PFIcons[name] || '';
  return svg;
}
function decorate(el = document) {
  for (const i of el.querySelectorAll('[data-icon]')) i.replaceChildren(icon(i.dataset.icon));
}
function fileArt(mode) {
  const text =
    mode === 'latex'
      ? 'T<tspan dy="4" font-size="13">E</tspan><tspan dy="-4">X</tspan>'
      : mode === 'pdf'
        ? 'PDF'
        : '∫ x²';
  return (
    '<svg width="134" height="100" viewBox="0 0 134 100" aria-hidden="true">' +
    '<defs><linearGradient id="page" x1="0" x2=".8" y2="1"><stop stop-color="#fff"/><stop offset="1" stop-color="#f1f6ff"/></linearGradient><linearGradient id="cover" x1=".2" x2=".8" y2="1"><stop stop-color="#b9d0ff"/><stop offset="1" stop-color="#4b80f8"/></linearGradient><linearGradient id="button" y2="1" x2="1"><stop stop-color="#437bfc"/><stop offset="1" stop-color="#2450dc"/></linearGradient></defs>' +
    '<ellipse cx="65" cy="88" rx="48" ry="6" fill="#d5e3ff" opacity=".55"/><g transform="rotate(-16 52 53)"><rect x="29" y="15" width="49" height="64" rx="5" fill="url(#cover)" stroke="#8caff9"/><path d="M36 29h29m-29 8h25m-25 7h28" stroke="white" opacity=".85" stroke-width="2.7" stroke-linecap="round"/></g>' +
    '<g transform="rotate(10 73 45)"><path d="M49 13a5 5 0 0 1 5-5h35l14 14v51a5 5 0 0 1-5 5H54a5 5 0 0 1-5-5Z" fill="url(#page)" stroke="#91b2f4" stroke-width="1.3"/><path d="m89 8 14 14H93a4 4 0 0 1-4-4Z" fill="#d4e3ff" stroke="#91b2f4"/><text x="76" y="43" text-anchor="middle" font-family="Georgia,serif" font-size="18" font-weight="bold" fill="#345ecb">' +
    text +
    '</text><path d="M59 55h32m-32 7h21" stroke="#c3d5fb" stroke-width="3" stroke-linecap="round"/></g>' +
    '<circle cx="95" cy="73" r="16" fill="url(#button)" stroke="#f6f9ff" stroke-width="3"/><path d="M95 79V67m-5 5 5-5 5 5" stroke="white" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" fill="none"/><path d="M114 32v8m-4-4h8M18 55v6m-3-3h6" stroke="#91b5ff" stroke-width="1.5" stroke-linecap="round"/><circle cx="33" cy="12" r="2.3" fill="#b3ccff"/><circle cx="117" cy="58" r="2" fill="#7ba7ff"/></svg>'
  );
}

function drawSurface() {
  const canvas = document.getElementById('surface');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  ctx.setTransform(2, 0, 0, 2, 0, 0);
  ctx.clearRect(0, 0, 580, 165);
  const plot = (u, v) => {
    const h = Math.exp(-2.6 * (u * u + v * v));
    return [305 + 169 * u - 113 * v, 109 + 19 * u + 22 * v - 90 * h];
  };
  const line = (a, b, color, width = 0.7) => {
    ctx.beginPath();
    ctx.moveTo(...a);
    ctx.lineTo(...b);
    ctx.lineWidth = width;
    ctx.strokeStyle = color;
    ctx.stroke();
  };
  const blue = '#3268e9';
  ctx.save();
  for (let k = -10; k <= 10; k++) {
    let u = k / 5;
    line(
      plot(-1.7, u).map((n, i) => (i ? n + 1 : n)),
      plot(1.7, u).map((n, i) => (i ? n + 1 : n)),
      '#c0d3fc',
      0.55,
    );
    line(plot(u, -1.7), plot(u, 1.7), '#c0d3fc', 0.55);
  }
  ctx.setLineDash([3.5, 3.5]);
  line([305, 8], [305, 149], '#789bf5', 0.75);
  line([72, 82], [542, 136], '#789bf5', 0.85);
  line([490, 73], [126, 144], '#789bf5', 0.85);
  ctx.restore();
  const mesh = (axis) => {
    for (let k = -21; k <= 21; k++) {
      const c = k / 18;
      ctx.beginPath();
      for (let i = -80; i <= 80; i++) {
        const p = axis ? plot(c, i / 60) : plot(i / 60, c);
        if (i === -80) ctx.moveTo(...p);
        else ctx.lineTo(...p);
      }
      ctx.lineWidth = k === 0 ? 1.35 : 0.78;
      ctx.strokeStyle = 'rgba(49,104,236,' + (0.12 + 0.58 * Math.exp(-c * c * 1.55)) + ')';
      ctx.stroke();
    }
  };
  mesh(1);
  mesh(0);
  ctx.globalCompositeOperation = 'destination-in';
  const grad = ctx.createRadialGradient(310, 77, 75, 310, 77, 245);
  grad.addColorStop(0, 'black');
  grad.addColorStop(0.56, '#0009');
  grad.addColorStop(1, 'transparent');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 580, 165);
  ctx.globalCompositeOperation = 'source-over';
  ctx.setLineDash([2.5, 3]);
  line([305, 19], [391, 19], '#688dfe', 0.75);
  ctx.setLineDash([]);
  for (const [x, y, r] of [
    [305, 19, 3],
    [166, 115, 2.3],
    [456, 123, 2.5],
  ]) {
    ctx.fillStyle = '#bed5ff77';
    ctx.beginPath();
    ctx.arc(x, y, r * 2.2, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = blue;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.fillStyle = '#547bca';
  ctx.font = 'italic 15px Georgia,serif';
  ctx.fillText('f (x, y)', 398, 23);
}
drawSurface();
