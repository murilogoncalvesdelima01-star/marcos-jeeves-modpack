const GH = 'murilogoncalvesdelima01-star/marcos-jeeves-modpack';

// ------------------------------------------------------------ splash
const SPLASHES = ['EU QUERO DAR O CUUU', 'eu já vi 9 pintos em toda minha vida', 'Eu estalei o meu pau.',
  'EU QUERO GOZAR EU QUERO GOZAR', 'Paracosmo', 'kuku', 'TheW', 'Homem Invisivel'];
document.getElementById('splash').textContent = SPLASHES[Math.floor(Math.random() * SPLASHES.length)];

// ------------------------------------------------------------ panorama girando (cubo 3D, igual ao menu do jogo)
const scene = document.getElementById('scene');
const cube = document.getElementById('cube');
const HALF = 512;                       // metade da face (as fotos têm 1024)
const FACES = [
  'rotateY(0deg)',                      // 0 frente
  'rotateY(-90deg)',                    // 1 direita
  'rotateY(180deg)',                    // 2 trás
  'rotateY(90deg)',                     // 3 esquerda
  'rotateX(-90deg)',                    // 4 cima
  'rotateX(90deg)',                     // 5 baixo
];
document.querySelectorAll('.face').forEach((el, i) => {
  el.style.transform = `${FACES[i]} translateZ(-${HALF}px) scale(1.002)`;
});

let persp = 600;
function resize() {
  const h = scene.clientHeight, w = scene.clientWidth;
  const fov = 85 * Math.PI / 180;      // mesmo campo de visão do menu
  persp = Math.max(h, w * 0.62) / 2 / Math.tan(fov / 2);
  scene.style.perspective = persp + 'px';
}
addEventListener('resize', resize);
resize();

const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
let yaw = 0, last = performance.now();
function frame(t) {
  yaw += (t - last) * 0.0035 * (still ? 0 : 1);
  last = t;
  cube.style.transform = `translateZ(${persp}px) rotateX(-10deg) rotateY(${yaw}deg)`;
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

// ------------------------------------------------------------ copiar IP
document.getElementById('copy').addEventListener('click', async e => {
  const ip = document.getElementById('ip').textContent;
  try { await navigator.clipboard.writeText(ip); e.target.textContent = 'Copiado!'; }
  catch { e.target.textContent = 'Seleciona e copia'; }
  setTimeout(() => (e.target.textContent = 'Copiar'), 1800);
});

// ------------------------------------------------------------ galeria + lightbox
const lb = document.getElementById('lightbox');
function openLb(src, cap) {
  document.getElementById('lbimg').src = src;
  document.getElementById('lbcap').textContent = cap || '';
  lb.hidden = false;
}
lb.addEventListener('click', () => (lb.hidden = true));
addEventListener('keydown', e => { if (e.key === 'Escape') lb.hidden = true; });
document.querySelectorAll('.gallery.two img').forEach(img =>
  img.addEventListener('click', () => openLb(img.src, img.alt)));

fetch('prints/lista.json').then(r => r.json()).then(list => {
  const g = document.getElementById('gallery');
  for (const p of list) {
    const fig = document.createElement('figure');
    const img = document.createElement('img');
    img.src = p.img; img.alt = p.legenda || 'Print do server'; img.loading = 'lazy';
    img.addEventListener('click', () => openLb(p.img, p.legenda));
    fig.append(img);
    if (p.legenda) { const c = document.createElement('figcaption'); c.textContent = p.legenda; fig.append(c); }
    g.append(fig);
  }
}).catch(() => {});

// ------------------------------------------------------------ lista de mods (lida ao vivo do GitHub)
fetch(`https://raw.githubusercontent.com/${GH}/main/manifest.json`).then(r => r.json()).then(m => {
  document.getElementById('ver').textContent = `Minecraft ${m.minecraft} · Fabric · versão ${m.version} do modpack`;
  const items = m.files.filter(f => ['mod', 'resourcepack', 'shader'].includes(f.kind)
    && !f.path.endsWith('.txt') && !f.library);
  const libs = m.files.filter(f => f.library).length;
  const cfgs = m.files.filter(f => f.kind === 'config').length;
  const list = document.getElementById('modlist');
  const groups = [['mod', 'Mods'], ['resourcepack', 'Resource packs'], ['shader', 'Shader (opcional)']];
  let mods = 0;
  const key = f => (f.title || f.path).replace(/^[^a-z0-9]+/i, '').toLowerCase();
  for (const [kind, label] of groups) {
    const part = items.filter(f => f.kind === kind)
      .sort((a, b) => key(a).localeCompare(key(b)));
    if (!part.length) continue;
    if (kind === 'mod') mods = part.length;
    else {
      const h = document.createElement('h3');
      h.textContent = `${label} (${part.length})`;
      list.append(h);
    }
    for (const f of part) {
      const el = document.createElement(f.page ? 'a' : 'div');
      el.className = 'mod';
      if (f.page) { el.href = f.page; el.target = '_blank'; el.rel = 'noopener'; }
      const img = document.createElement('img');
      img.src = f.icon || 'img/icon.png'; img.alt = ''; img.loading = 'lazy';
      const box = document.createElement('div');
      const t = document.createElement('div'); t.className = 't'; t.textContent = f.title || f.path.split('/').pop();
      const d = document.createElement('div'); d.className = 'd'; d.textContent = (f.desc || '').replace(/\s+/g, ' ');
      box.append(t, d);
      el.append(img, box);
      list.append(el);
    }
  }
  document.getElementById('modcount').textContent = `(${mods})`;
  document.getElementById('modnote').textContent =
    `Mais ${libs} bibliotecas (dependências) e ${cfgs} arquivos de configuração. Clica num mod pra ver a página dele.`;
}).catch(() => {
  document.getElementById('modnote').textContent = 'Não deu pra carregar a lista agora. Tenta recarregar a página.';
});
