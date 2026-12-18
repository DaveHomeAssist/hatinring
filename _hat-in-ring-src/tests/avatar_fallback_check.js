/* Regression check (2026-12-15): a candidate with no portrait must not render
 * src="undefined" / srcset="undefined …", which made the browser request /undefined
 * and log a 404 that Lighthouse flagged under Best Practices.
 *
 * Usage:  node avatar_fallback_check.js <path-to-built-index.html>
 */
const fs = require('fs');
const html = fs.readFileSync(process.argv[2], 'utf8');
const match = html.match(/<script\b[^>]*\bdata-dc-script\b[^>]*>([\s\S]*?)<\/script>/);
if (!match) { console.log('FAIL: dashboard script not found'); process.exit(65); }
class DCLogic { setState(next) { this.state = Object.assign({}, this.state || {}, next || {}); } }
const Component = new Function('DCLogic', match[1] + '\nreturn Component;')(DCLogic);
const app = new Component();
app.props = { partyColors: 'Muted', density: 'Compact', accent: 'Sky blue' };
const vals = app.renderVals();
const bad = /(^|[\s,/])(undefined|null)(\s|$|\.)/;
const lists = [['rows', vals.rows || []], ['dirList', vals.dirList || []]];
let checked = 0;
for (const [name, list] of lists) {
  for (const item of list) {
    for (const key of ['avatar', 'avatarSet']) {
      if (!(key in item)) continue;
      checked++;
      const value = String(item[key]);
      if (!value || bad.test(value)) {
        console.log(`FAIL: ${name} ${item.name || item.id} has ${key}=${value}`);
        process.exit(2);
      }
    }
  }
}
if (!checked) { console.log('FAIL: no avatar fields found to check'); process.exit(3); }
console.log(`PASS: ${checked} avatar fields resolve to real images or the fallback`);
