const { chromium } = require('playwright-core');

async function main() {
  const browser = await chromium.connectOverCDP({ endpointURL: 'ws://127.0.0.1:9223' });
  const context = await browser.newContext();
  const page = await context.newPage();

  // Test 1: Does Obscura execute setTimeout?
  console.log('=== Test 1: setTimeout execution ===');
  await page.goto('data:text/html,<div id="t">initial</div><script>setTimeout(()=>{document.getElementById("t").textContent="changed";},1000);</script>', { waitUntil: 'domcontentloaded' });
  console.log('Immediately:', await page.evaluate(() => document.getElementById('t').textContent));
  await page.waitForTimeout(1500);
  console.log('After 1.5s:', await page.evaluate(() => document.getElementById('t').textContent));

  // Test 2: Does Obscura parse h1 from example.com?
  console.log('\n=== Test 2: h1 selector on example.com ===');
  await page.goto('https://example.com', { waitUntil: 'domcontentloaded' });
  const h1Count = await page.locator('h1').count();
  console.log('h1 count:', h1Count);
  const h1Text = await page.evaluate(() => {
    const el = document.querySelector('h1');
    return el ? el.textContent : 'null element';
  });
  console.log('h1 via evaluate:', h1Text);
  const allElements = await page.evaluate(() => {
    const els = document.querySelectorAll('*');
    return Array.from(els).map(e => e.tagName).filter((v,i,a)=>a.indexOf(v)===i);
  });
  console.log('All tag names:', allElements);

  // Test 3: Does Obscura execute click and navigation?
  console.log('\n=== Test 3: Click and navigation ===');
  await page.goto('data:text/html,<a id="link" href="https://example.org">Link</a>', { waitUntil: 'domcontentloaded' });
  await page.click('#link');
  try {
    await page.waitForURL('https://example.org/', { timeout: 5000 });
    console.log('Navigated to:', page.url());
  } catch (e) {
    console.log('Navigation failed:', e.message);
    console.log('Current URL:', page.url());
  }

  await context.close();
  await browser.close();
  console.log('\nDone');
}

main().catch(e => { console.error('Error:', e.message); process.exit(1); });
