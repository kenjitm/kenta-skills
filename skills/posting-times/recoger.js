// Recolector de la skill posting-times. Pegar el archivo ENTERO en javascript_tool con la
// pestaña en https://www.instagram.com/<cuenta>/reels/ (los comentarios no estorban).
//
// Qué lee: la cuadrícula de reels (likes / comentarios / vistas del recuadro de cada reel) y el
// inicio del texto de cada reel (meta og:title de su página). No usa las APIs internas de
// Instagram (/api/v1/...). Ojo: las peticiones a la página de cada reel salen con la sesión que
// esté abierta en el navegador (cookies del mismo sitio), como si la abrieras tú.
//
// Uso:
//   1. Pegar: arranca solo y devuelve 'started' (o un error del autotest).
//   2. window.__fh.status() cada ~20–30 s hasta que empiece por «done» (o por «error»).
//   3. window.__fh.show(): sustituye la página por el CSV en un <pre>; leerlo con get_page_text
//      (javascript_tool corta la salida a ~1.000 caracteres; get_page_text no).
//   window.__fh.stop = true detiene la recogida; show() saca lo que haya.
//   Opciones (editar antes de pegar): TZ = horas respecto a UTC; CAPTIONS = leer el texto de cada reel.
// Tests (fuera del navegador, Node 18+): node --test <carpeta de la skill>/test_recoger.js
(() => {
  const TZ = 0;           // tu hora local respecto a UTC (p. ej. -6 en Ciudad de México, 1 en Madrid en invierno)
  const CAPTIONS = true;  // ~1,2 s por reel; false para ir rápido (sin texto, sin tipos automáticos)
  const A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
  const EPOCH = 1314220021721; // los primeros 41 bits del id de un reel son ms desde esta fecha
  const NUM = /^[\d.,]+\s*(K|M|mil|mill\.?|millones?)?$/i;
  const sleep = ms => new Promise(r => setTimeout(r, ms));

  // Hora local «YYYY-MM-DD HH:MM» de un reel a partir de su código (sin abrirlo).
  const posted = (code, tz = TZ) => {
    let id = 0n;
    for (const ch of code.slice(0, 11)) id = id * 64n + BigInt(A.indexOf(ch));
    return new Date(Number(id >> 23n) + EPOCH + tz * 3600e3).toISOString().slice(0, 16).replace('T', ' ');
  };
  // «23.6K» → 23600, «1,039» → 1039, «1.5M» → 1500000; con la web en español, «23,6 mil» → 23600,
  // «1,2 M» o «1,2 mill.» → 1200000 y «23.600» → 23600. Devuelve '' si no entiende el texto.
  const num = s => {
    const m = s.replace(/\s+/g, '').match(/^([\d.,]+)(K|M|mil|mill\.?|millones?)?$/i);
    if (!m) return '';
    let [, n, suf = ''] = m;
    suf = /^mil$/i.test(suf) ? 'K' : /^mill/i.test(suf) ? 'M' : suf;
    if (suf && /^\d+,\d+$/.test(n)) n = n.replace(',', '.');          // coma decimal con sufijo
    else if (!suf && /^\d{1,3}(\.\d{3})+$/.test(n)) n = n.replace(/\./g, ''); // punto de miles
    else n = n.replace(/,/g, '');                                       // coma de miles
    const v = parseFloat(n) * ({ K: 1e3, M: 1e6 }[suf.toUpperCase()] || 1);
    return Number.isFinite(v) ? Math.round(v) : '';
  };
  // Evita que una hoja de cálculo ejecute un texto que empieza por = + - @ como fórmula.
  const safe = s => (/^[=+\-@]/.test(s) ? `'${s}` : s);
  // Fila de un reel a partir de los números de su recuadro: con 3 valores, likes / comentarios / vistas;
  // con 1, solo vistas.
  const fila = (code, v, tz = TZ) => ({
    code, posted: posted(code, tz), views: num(v[v.length - 1]),
    likes: v.length >= 3 ? num(v[0]) : '', comments: v.length >= 3 ? num(v[1]) : '', caption: '',
  });
  // CSV ordenado por hora; el texto va entre comillas, con las comillas dobladas y a salvo de fórmulas.
  const toCsv = rows => {
    const q = s => `"${safe(String(s)).replace(/"/g, '""')}"`;
    return ['code,posted,views,likes,comments,caption',
      ...[...rows].sort((a, b) => a.posted.localeCompare(b.posted))
        .map(r => [r.code, r.posted, r.views, r.likes, r.comments, q(r.caption)].join(','))].join('\n');
  };

  // Fuera del navegador (tests con node --test): exportar las funciones puras y no tocar nada más.
  if (typeof window === 'undefined') {
    module.exports = { posted, num, safe, fila, toCsv };
    return 'module';
  }
  const fh = (window.__fh = { rows: new Map(), phase: 'grid', done: false, err: null, warn: [] });

  // Autotest con valores conocidos (DS9598TgDA5 = código sintético de 2026-01-01 12:00 UTC).
  const checks = [
    [posted('DS9598TgDA5', 0), '2026-01-01 12:00'], [posted('DS9598TgDA5', -5), '2026-01-01 07:00'],
    [num('23.6K'), 23600], [num('1,039'), 1039], [num('1.5M'), 1500000],
    [num('1,2 M'), 1200000], [num('23.600'), 23600], [num('79'), 79],
    [num('23,6 mil'), 23600], [num('1,5 mill.'), 1500000],
  ];
  const bad = checks.filter(([got, want]) => got !== want);
  if (bad.length) {
    fh.err = 'autotest: ' + JSON.stringify(bad);
    fh.phase = 'error';
    fh.done = true;
    return fh.err;
  }

  const grab = () => {
    for (const a of document.querySelectorAll('a[href*="/reel/"]')) {
      const code = a.getAttribute('href').split('/').filter(Boolean).pop();
      if (fh.rows.has(code)) continue;
      // Solo los span más internos: cada número aparece una vez aunque dos métricas coincidan.
      const v = [...a.querySelectorAll('span')].filter(s => !s.querySelector('span'))
        .map(s => s.innerText.trim()).filter(x => x && NUM.test(x));
      if (!v.length) continue; // el recuadro aún no ha pintado sus números: se lee en la próxima pasada
      if (v.length !== 1 && v.length !== 3) fh.warn.push(`${code}: ${v.length} valores ${JSON.stringify(v)}`);
      fh.rows.set(code, fila(code, v));
    }
  };

  (async () => {
    try {
      window.scrollTo(0, 0);
      await sleep(2500);
      let last = 0, stall = 0;
      // Instagram carga la cuadrícula a trozos y a veces tarda: se para tras ~25 s sin reels nuevos.
      for (let i = 0; i < 600 && stall < 25 && !fh.stop; i++) {
        grab();
        window.scrollBy(0, 800);
        if (stall > 3) window.scrollTo(0, document.body.scrollHeight);
        await sleep(1000);
        if (fh.rows.size === last) stall++; else { stall = 0; last = fh.rows.size; }
      }
      grab();
      if (CAPTIONS) {
        fh.phase = 'captions';
        const user = location.pathname.split('/').filter(Boolean)[0];
        let k = 0, fallos = 0;
        for (const r of fh.rows.values()) {
          if (fh.stop) break;
          fh.progress = `${++k}/${fh.rows.size}`;
          try {
            const res = await fetch(`/${user}/reel/${r.code}/`);
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const d = new DOMParser().parseFromString(await res.text(), 'text/html');
            const t = d.querySelector('meta[property="og:title"]')?.content || '';
            const m = t.match(/on Instagram: "([\s\S]*)/);
            // Sin «on Instagram:» suele ser un muro de login o un límite: mejor vacío que un texto falso.
            r.caption = m ? m[1].replace(/"$/, '').replace(/\s+/g, ' ').trim().slice(0, 140) : '';
            if (!m) fallos++;
          } catch (e) { r.caption = ''; fallos++; }
          if (fallos >= 5 && fallos === k) { fh.warn.push('captions: 5 fallos seguidos al empezar; parado'); break; }
          await sleep(1200);
        }
        if (fallos) fh.warn.push(`captions vacíos: ${fallos}`);
      }
      fh.phase = 'done';
    } catch (e) { fh.err = String(e); fh.phase = 'error'; }
    fh.done = true;
  })();

  fh.status = () => [fh.phase, `rows=${fh.rows.size}`, fh.progress || '', fh.err || '',
    fh.warn.length ? `avisos=${fh.warn.length}: ${fh.warn.slice(0, 3).join(' | ')}` : ''].filter(Boolean).join(' ');
  fh.csv = () => toCsv(fh.rows.values());
  fh.show = () => {
    const pre = document.createElement('pre');
    pre.textContent = fh.csv();
    document.body.innerHTML = '';
    document.body.appendChild(pre);
    return `shown ${fh.rows.size} rows`;
  };
  return 'started';
})();
