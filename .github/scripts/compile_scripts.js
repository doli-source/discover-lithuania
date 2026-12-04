// Downloads the site's own scripts from the live site and checks that each one
// compiles, the same way the browser does. A syntax error in app.jsx or
// screens.jsx leaves visitors with a blank page and no error anywhere else,
// so this is the check that catches it.
//
// Input: jsx_urls.txt (written by site_health.py). Needs @babel/standalone,
// the same version the site loads from unpkg.
const fs = require('fs');
const vm = require('vm');
const Babel = require('@babel/standalone');

const UA = 'Mozilla/5.0 (compatible; LithuaniaDiscoveryHealthCheck/1.0; +https://lithuaniadiscovery.com/)';
const urls = fs.readFileSync('jsx_urls.txt', 'utf8').split('\n').map(s => s.trim()).filter(Boolean);
const problems = [];

(async () => {
  for (const url of urls) {
    let code;
    try {
      const res = await fetch(url, { headers: { 'user-agent': UA } });
      if (!res.ok) { problems.push([url, `HTTP ${res.status}`]); continue; }
      code = await res.text();
    } catch (e) {
      problems.push([url, String(e.message || e)]);
      continue;
    }
    const path = new URL(url).pathname;
    try {
      if (path.endsWith('.jsx')) {
        // Same options as supabase-data.js uses in the browser.
        Babel.transform(code, { presets: ['react'], plugins: ['transform-block-scoping'], filename: path });
      } else {
        new vm.Script(code, { filename: path });
      }
      console.log(`ok   ${path}`);
    } catch (e) {
      const first = String(e.message || e).split('\n')[0];
      problems.push([url, `לא מתקמפל: ${first}`]);
    }
  }

  const lines = ['<div dir="rtl">', ''];
  if (problems.length) {
    lines.push(`### ❌ ${problems.length} סקריפטים של האתר לא נטענים או לא מתקמפלים (המבקרים יראו דף ריק)`, '');
    lines.push('| קובץ | בעיה |', '|---|---|');
    for (const [u, d] of problems) {
      lines.push(`| ${u} | ${d.replace(/\|/g, '/')} |`);
      console.log(`::error title=Site script::${u}: ${d}`);
    }
  } else {
    lines.push(`### ✅ כל ${urls.length} הסקריפטים של האתר מתקמפלים`);
  }
  lines.push('', '</div>');
  if (process.env.GITHUB_STEP_SUMMARY) {
    fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, lines.join('\n') + '\n');
  }
  console.log(lines.join('\n'));
  process.exit(problems.length ? 1 : 0);
})();
