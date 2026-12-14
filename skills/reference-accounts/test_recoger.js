// Tests de las funciones puras de recoger.js: node --test <carpeta de la skill>/test_recoger.js
// El autotest de recoger.js solo corre dentro de una pestaña de Instagram; estos corren en cualquier parte.
const test = require('node:test');
const assert = require('node:assert/strict');
const { mediaId, posted, num, seguidores, safe, fila, toCsv } = require('./recoger.js');

test('mediaId y posted: el código del reel da su id y su hora, en la zona pedida', () => {
  assert.equal(posted('DS9598TgDA5', 0), '2026-01-01 12:00');
  assert.equal(posted('DS9598TgDA5', -5), '2026-01-01 07:00');
  assert.equal(mediaId('AAAAAAAAAAB'), 1n);
  assert.equal(mediaId('AAAAAAAAABA'), 64n);
});

test('num: formatos de la web en inglés y en español', () => {
  const casos = { '14K': 14000, '9.2K': 9200, '1,039': 1039, '1.5M': 1500000, '1,2 M': 1200000,
    '14,5 mil': 14500, '2.434': 2434, '1,5 mill.': 1500000, '79': 79 };
  for (const [txt, want] of Object.entries(casos)) assert.equal(num(txt), want, txt);
  for (const txt of ['', 'seguidores', '—']) assert.equal(num(txt), '', txt);
});

test('seguidores: de la meta description en inglés y en español', () => {
  assert.equal(seguidores('9,213 Followers, 21 Following, 22 Posts - See Instagram photos'), 9213);
  assert.equal(seguidores('14,5 mil seguidores, 89 seguidos, 89 publicaciones'), 14500);
  assert.equal(seguidores('334K Followers, 1 Following'), 334000);
  assert.equal(seguidores('Instagram'), '');
});

test('safe: un texto que empieza por = + - @ no se ejecuta como fórmula', () => {
  for (const s of ['=HYPERLINK("x")', '+1', '-2+3', '@SUM(A1)']) assert.equal(safe(s), `'${s}`);
  assert.equal(safe('Hola = adiós'), 'Hola = adiós');
});

test('fila: lee la ficha del reel y marca pagados y colaboraciones', () => {
  const it = { taken_at: 1767268800, play_count: 1234, like_count: 56, comment_count: 7, video_duration: 30.4,
    is_paid_partnership: false, user: { username: 'otra' }, caption: { text: '  Hola\n\nmundo ' } };
  assert.deepEqual(fila(it, 'cuenta', 9213, 'DS9598TgDA5', 0), {
    cuenta: 'cuenta', seguidores: 9213, code: 'DS9598TgDA5', posted: '2026-01-01 12:00', views: 1234, likes: 56,
    comments: 7, dur: 30, pagado: 0, dueno: 'otra', caption: 'Hola mundo',
  });
  assert.equal(fila({ is_paid_partnership: true }, 'c', '', 'DS9598TgDA5', 0).pagado, 1);
  assert.equal(fila({ sponsor_tags: [{}] }, 'c', '', 'DS9598TgDA5', 0).pagado, 1);
  // sin taken_at, la hora sale del código; sin cifras, celdas vacías
  const vacia = fila({}, 'c', '', 'DS9598TgDA5', 0);
  assert.equal(vacia.posted, '2026-01-01 12:00');
  assert.equal(vacia.views, '');
  assert.equal(vacia.dur, '');
});

test('toCsv: ordena por hora y entrecomilla el texto', () => {
  const base = { cuenta: 'c', seguidores: 1, likes: 1, comments: 0, dur: 10, pagado: 0, dueno: 'c' };
  const csv = toCsv([
    { ...base, code: 'b', posted: '2026-01-02 08:00', views: 2, caption: 'Dice "hola", y sigue' },
    { ...base, code: 'a', posted: '2026-01-01 08:00', views: 1, caption: '=1+1' },
  ]).split('\n');
  assert.equal(csv[0], 'cuenta,seguidores,code,posted,views,likes,comments,dur,pagado,dueno,caption');
  assert.equal(csv[1], `c,1,a,2026-01-01 08:00,1,1,0,10,0,c,"'=1+1"`);
  assert.equal(csv[2], 'c,1,b,2026-01-02 08:00,2,1,0,10,0,c,"Dice ""hola"", y sigue"');
});
