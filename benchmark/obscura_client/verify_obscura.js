const { chromium } = require('playwright-core');

async function main() {
  const browser = await chromium.connectOverCDP({ endpointURL: 'ws://127.0.0.1:9223' });
  const context = await browser.newContext();
  const page = await context.newPage();

  const response = await page.goto('https://example.com', { waitUntil: 'load' });
  console.log('URL:', page.url());
  console.log('Title:', await page.title());
  console.log('Status:', response.status());

  const bodyText = await page.evaluate(() => document.body.innerText);
  console.log('Body text (first 500):', JSON.stringify(bodyText.slice(0, 500)));

  const h1 = await page.evaluate(() => document.querySelector('h1')?.textContent);
  console.log('H1:', JSON.stringify(h1));

  await browser.close();
  console.log('DONE');
}

main().catch((e) => {
  console.error('ERROR:', e.message);
  process.exit(1);
});
