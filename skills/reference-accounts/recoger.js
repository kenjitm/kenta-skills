// Recolector de la skill reference-accounts. Pegar el archivo ENTERO en javascript_tool con la
// pestaña en https://www.instagram.com/<cuenta>/reels/ abierta con navigate (carga completa, para
// que la meta description sea la de esa cuenta y no la de la página anterior).
//
// Qué lee: los códigos de los reels de la cuadrícula y, de cada uno, la ficha que usa la propia web
// de Instagram (GET /api/v1/media/<id>/info/): reproducciones, likes, comentarios, duración, fecha,
// texto completo, si es colaboración pagada y de quién es. Solo lectura: no da like, no sigue, no
// comenta. Las peticiones salen con la sesión abierta en el navegador, como si abrieras cada reel,
// una cada ~0,7 s.
//
// Uso:
//   1. Pegar: arranca solo y devuelve 'started' (o un error del autotest).
//   2. window.__ref.status() cada ~15–20 s hasta que empiece por «done» (o por «error»).
//   3. window.__ref.show(): sustituye la página por el CSV en un <pre>; leerlo con get_page_text
//      (javascript_tool corta la salida a ~1.000 caracteres; get_page_text no).
//   window.__ref.stop = true detiene la recogida; show() saca lo que haya.
//   Opciones (editar antes de pegar): N = reels a leer; TZ = horas respecto a UTC.
// Tests (fuera del navegador, Node 18+): node --test <carpeta de la skill>/test_recoger.js
(() => {
  const N = 36;     // los ~36 más recientes que muestra la cuadrícula (los fijados salen primero)
  const TZ = 0;     // tu hora local respecto a UTC (p. ej. -6 en Ciudad de México, 1 en Madrid en invierno)
  const A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
  const EPOCH = 1314220021721; // los primeros 41 bits del id de un reel son ms desde esta fecha
  const H = { headers: { 'X-IG-App-ID': '936619743392459' } }; // el id de app de la web de Instagram
  const SUF = 'K|M|mil|mill\\.?|millones?'; // sufijos de cifras en la web en inglés y en español
  const sleep = ms => new Promise(r => setTimeout(r, ms));

  // Id numérico de un reel a partir de su código (base64 de Instagram).
  const mediaId = code => {
    let n = 0n;
    for (const ch of code.slice(0, 11)) n = n * 64n + BigInt(A.indexOf(ch));
    return n;
  };
  const local = (ms, tz = TZ) => new Date(ms + tz * 3600e3).toISOString().slice(0, 16).replace('T', ' ');
  // Hora local «YYYY-MM-DD HH:MM» de un reel a partir de su código (sin abrirlo).
  const posted = (code, tz = TZ) => local(Number(mediaId(code) >> 23n) + EPOCH, tz);
  // «14K» → 14000, «1,2 M» → 1200000, «14,5 mil» → 14500, «2.434» → 2434; '' si no lo entiende.
  const num = s => {
    const m = String(s).replace(/\s+/g, '').match(new RegExp(`^([\\d.,]+)(${SUF})?$`, 'i'));
    if (!m) return '';
    let [, n, suf = ''] = m;
    suf = /^mil$/i.test(suf) ? 'K' : /^mill/i.test(suf) ? 'M' : suf;
    if (suf && /^\d+,\d+$/.test(n)) n = n.replace(',', '.');                // coma decimal con sufijo
    else if (!suf && /^\d{1,3}(\.\d{3})+$/.test(n)) n = n.replace(/\./g, ''); // punto de miles
    else n = n.replace(/,/g, '');                                            // coma de miles
    const v = parseFloat(n) * ({ K: 1e3, M: 1e6 }[suf.toUpperCase()] || 1);
    return Number.isFinite(v) ? Math.round(v) : '';
  };
  // Seguidores de la meta description del perfil («9,213 Followers, …» o «14,5 mil seguidores, …»).
  const seguidores = desc => {
    const m = String(desc).match(new RegExp(`([\\d.,]+\\s*(?:${SUF})?)\\s*(?:Followers|seguidores)`, 'i'));
    return m ? num(m[1]) : '';
  };
  // Evita que una hoja de cálculo ejecute un texto que empieza por = + - @ como fórmula.
  const safe = s => (/^[=+\-@]/.test(s) ? `'${s}` : s);
  // Una fila del CSV a partir de la ficha de un reel.
  const fila = (it, cuenta, segs, code, tz = TZ) => ({
    cuenta, seguidores: segs, code,
    posted: it.taken_at ? local(it.taken_at * 1000, tz) : posted(code, tz),
    views: it.play_count ?? it.ig_play_count ?? it.view_count ?? '',
    likes: it.like_count ?? '', comments: it.comment_count ?? '',
    dur: it.video_duration ? Math.round(it.video_duration) : '',
    pagado: it.is_paid_partnership || (it.sponsor_tags || []).length ? 1 : 0,
    dueno: it.user?.username || '',
    caption: (it.caption?.text || '').replace(/\s+/g, ' ').trim(),
  });
  const toCsv = rows => {
    const q = s => `"${safe(String(s)).replace(/"/g, '""')}"`;
    return ['cuenta,seguidores,code,posted,views,likes,comments,dur,pagado,dueno,caption',
      ...[...rows].sort((a, b) => a.posted.localeCompare(b.posted)).map(r => [r.cuenta, r.seguidores, r.code,
        r.posted, r.views, r.likes, r.comments, r.dur, r.pagado, r.dueno, q(r.caption)].join(','))].join('\n');
  };

  // Fuera del navegador (tests con node --test): exportar las funciones puras y no tocar nada más.
  if (typeof window === 'undefined') {
    module.exports = { mediaId, posted, num, seguidores, safe, fila, toCsv };
    return 'module';
  }
  const st = (window.__ref = { rows: [], phase: 'grid', done: false, err: null, warn: [], stop: false });

  // Autotest (DS9598TgDA5 = código sintético de 2026-01-01 12:00 UTC).
  const checks = [[posted('DS9598TgDA5', 0), '2026-01-01 12:00'], [posted('DS9598TgDA5', -5), '2026-01-01 07:00'],
    [num('14K'), 14000], [num('1,2 M'), 1200000], [num('14,5 mil'), 14500], [num('9.2K'), 9200],
    [num('2.434'), 2434], [seguidores('9,213 Followers, 21 Following'), 9213]];
  const bad = checks.filter(([got, want]) => got !== want);
  if (bad.length) {
    st.err = 'autotest: ' + JSON.stringify(bad);
    st.phase = 'error';
    st.done = true;
    return st.err;
  }

  const cuenta = location.pathname.split('/').filter(Boolean)[0] || '';
  const desc = document.querySelector('meta[name="description"]')?.content || '';
  st.seguidores = seguidores(desc);
  if (!desc.toLowerCase().includes(cuenta.toLowerCase())) st.warn.push('la meta description no nombra la cuenta: abre la URL con navigate y vuelve a pegar');
  if (st.seguidores === '') st.warn.push('seguidores no leídos');

  (async () => {
    try {
      if (!cuenta || !/\/reels\/?$/.test(location.pathname)) throw new Error('abre https://www.instagram.com/<cuenta>/reels/');
      const codes = [];
      const grab = () => {
        for (const a of document.querySelectorAll('a[href*="/reel/"]')) {
          const c = a.getAttribute('href').split('/').filter(Boolean).pop();
          if (/^[\w-]{11}/.test(c) && !codes.includes(c)) codes.push(c);
        }
      };
      window.scrollTo(0, 0);
      await sleep(2500);
      let stall = 0, last = 0;
      for (let i = 0; i < 200 && codes.length < N && stall < 12 && !st.stop; i++) {
        grab();
        window.scrollTo(0, document.body.scrollHeight);
        await sleep(1200);
        if (codes.length === last) stall++; else { stall = 0; last = codes.length; }
      }
      grab();
      st.phase = 'info';
      let fallos = 0;
      for (const [k, code] of codes.slice(0, N).entries()) {
        if (st.stop) break;
        st.progress = `${k + 1}/${Math.min(N, codes.length)}`;
        try {
          const res = await fetch(`/api/v1/media/${mediaId(code)}/info/`, H);
          const txt = await res.text();
          if (!res.ok || txt.trimStart().startsWith('<')) throw new Error(`HTTP ${res.status}${txt.startsWith('<') ? ' (HTML)' : ''}`);
          st.rows.push(fila(JSON.parse(txt).items[0], cuenta, st.seguidores, code));
        } catch (e) {
          fallos++;
          st.warn.push(`${code}: ${e.message}`);
          if (fallos >= 4 && !st.rows.length) throw new Error('la API no responde (4 fallos al empezar): usa posting-times, que lee la cuadrícula');
        }
        await sleep(700); // ritmo de una persona abriendo reels, no una ráfaga
      }
      if (codes.length < N) st.warn.push(`la cuadrícula solo dio ${codes.length} reels`);
      const ajenos = st.rows.filter(r => r.dueno && r.dueno.toLowerCase() !== cuenta.toLowerCase()).length;
      if (ajenos) st.warn.push(`${ajenos} reels son de otra cuenta (colaboración): columna dueno`);
      st.phase = 'done';
    } catch (e) { st.err = String(e.message || e); st.phase = 'error'; }
    st.done = true;
  })();

  st.status = () => [st.phase, `cuenta=${cuenta}`, `seguidores=${st.seguidores}`, `rows=${st.rows.length}`,
    st.progress || '', st.err || '',
    st.warn.length ? `avisos=${st.warn.length}: ${st.warn.slice(0, 3).join(' | ')}` : ''].filter(Boolean).join(' ');
  st.csv = () => toCsv(st.rows);
  st.show = () => {
    const pre = document.createElement('pre');
    pre.textContent = st.csv();
    document.body.innerHTML = '';
    document.body.appendChild(pre);
    return `shown ${st.rows.length} rows`;
  };
  return 'started';
})();
