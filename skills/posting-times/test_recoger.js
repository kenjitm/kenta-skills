// Tests de las funciones puras de recoger.js: node --test <carpeta de la skill>/test_recoger.js
// El autotest de recoger.js solo corre dentro de una pestaña de Instagram; estos corren en cualquier parte.
const test = require('node:test');
const assert = require('node:assert/strict');
const { posted, num, safe, fila, toCsv } = require('./recoger.js');

test('posted: la hora sale del código del reel, en la zona pedida', () => {
  assert.equal(posted('DS9598TgDA5', 0), '2026-01-01 12:00');
  assert.equal(posted('DS9598TgDA5', -5), '2026-01-01 07:00');
  assert.equal(posted('DS9598TgDA5', 1), '2026-01-01 13:00');
});

test('num: formatos de la web en inglés y en español', () => {
  const casos = {
    '23.6K': 23600, '1,039': 1039, '1.5M': 1500000, '79': 79, '0': 0,
    '1,2 M': 1200000, '23.600': 23600, '23,6 mil': 23600, '1,5 mill.': 1500000, '2 millones': 2000000,
  };
  for (const [txt, want] of Object.entries(casos)) assert.equal(num(txt), want, txt);
  for (const txt of ['', 'likes', '1.2.3K x', '—']) assert.equal(num(txt), '', txt);
});

test('safe: un texto que empieza por = + - @ no se ejecuta como fórmula', () => {
  for (const s of ['=HYPERLINK("x")', '+1', '-2+3', '@SUM(A1)']) assert.equal(safe(s), `'${s}`);
  assert.equal(safe('Hola = adiós'), 'Hola = adiós');
});

test('fila: 3 valores son likes / comentarios / vistas; 1 valor, solo vistas', () => {
  assert.deepEqual(fila('DS9598TgDA5', ['1,2 mil', '35', '23,6 mil'], 0), {
    code: 'DS9598TgDA5', posted: '2026-01-01 12:00', views: 23600, likes: 1200, comments: 35, caption: '',
  });
  const una = fila('DS9598TgDA5', ['79'], 0);
  assert.equal(una.views, 79);
  assert.equal(una.likes, '');
  assert.equal(una.comments, '');
});

test('toCsv: ordena por hora y entrecomilla el texto', () => {
  const rows = [
    { code: 'b', posted: '2026-01-02 08:00', views: 2, likes: '', comments: '', caption: 'Dice "hola", y sigue' },
    { code: 'a', posted: '2026-01-01 08:00', views: 1, likes: 3, comments: 4, caption: '=1+1' },
  ];
  assert.equal(toCsv(rows), [
    'code,posted,views,likes,comments,caption',
    `a,2026-01-01 08:00,1,3,4,"'=1+1"`,
    'b,2026-01-02 08:00,2,,,"Dice ""hola"", y sigue"',
  ].join('\n'));
});
