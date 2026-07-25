const fs = require('fs');
const src = fs.readFileSync('/app/frontend/src/pages/me/MeRequests.jsx','utf8');
const match = src.match(/function _stripAnyOfMarker\(text\) \{[\s\S]*?\n\}/);
if (!match) throw new Error('helper not found');
const _stripAnyOfMarker = eval(`(${match[0]})`);
const cases = [
  ['', ''],
  ['Keep gate unlocked', 'Keep gate unlocked'],
  ['Keep gate unlocked\n[Any of: X] Admin will notify the exact collection day.', 'Keep gate unlocked'],
  ['[Any of: X] Admin will notify the exact collection day.', ''],
  ['Line 1\n[Any of: X] Admin will notify the exact collection day.\nLine after', 'Line 1\nLine after'],
];
let failures = [];
for (const [input, expected] of cases) {
  const actual = _stripAnyOfMarker(input);
  const ok = actual === expected;
  console.log(JSON.stringify({input, expected, actual, ok}));
  if (!ok) failures.push({input, expected, actual});
}
if (failures.length) { console.error('FAIL', JSON.stringify(failures)); process.exit(1); }
console.log('PASS helper cases');
