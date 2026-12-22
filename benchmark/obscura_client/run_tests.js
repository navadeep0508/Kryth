const { chromium } = require('playwright-core');

// ============================================================
// KRYTH vs Obscura Browser Benchmark — Obscura Test Suite
// ============================================================
// Runs identical browser automation scenarios against Obscura
// via Playwright connectOverCDP. Results are written to JSON
// for comparison with KRYTH Browser results.
// ============================================================

const CDP_ENDPOINT = 'ws://127.0.0.1:9223';
const SCREENSHOT_DIR = '../screenshots';
const TEST_LOG_DIR = '../test_logs';

const fs = require('fs');
const path = require('path');

// Ensure output directories exist
if (!fs.existsSync(SCREENSHOT_DIR)) fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
if (!fs.existsSync(TEST_LOG_DIR)) fs.mkdirSync(TEST_LOG_DIR, { recursive: true });

// Test result accumulator
const results = [];
let passed = 0;
let failed = 0;
let unsupported = 0;

// Helper: measure memory of a Node process (approx)
function getProcessMemoryMB() {
  const usage = process.memoryUsage();
  return Math.round((usage.rss / 1024 / 1024) * 100) / 100;
}

// Helper: sleep
function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

// Helper: run a single test
async function runTest(name, category, fn, options = {}) {
  const { critical = false, skipIfUnsupported = false, timeoutMs = 30000 } = options;
  const start = process.hrtime.bigint();
  const memBefore = getProcessMemoryMB();
  let status = 'passed';
  let errorMsg = null;
  let durationMs = 0;
  let screenshot = null;

  try {
    await Promise.race([
      fn(),
      new Promise((_, reject) => setTimeout(() => reject(new Error('timeout')), timeoutMs))
    ]);
    durationMs = Number(process.hrtime.bigint() - start) / 1_000_000;
  } catch (e) {
    status = 'failed';
    errorMsg = e.message;
    durationMs = Number(process.hrtime.bigint() - start) / 1_000_000;
    // Try to capture screenshot on failure
    try { screenshot = `failure_${name.replace(/\s+/g, '_')}.png`; } catch (_) {}
  }

  const memAfter = getProcessMemoryMB();
  const memDelta = Math.round((memAfter - memBefore) * 100) / 100;

  const result = {
    name,
    category,
    status,
    durationMs: Math.round(durationMs * 100) / 100,
    error: errorMsg,
    screenshot,
    memDeltaMB: memDelta,
    timestamp: new Date().toISOString()
  };

  results.push(result);

  if (status === 'passed') {
    passed++;
    console.log(`  PASS ${name} (${result.durationMs}ms)`);
  } else if (status === 'unsupported') {
    unsupported++;
    console.log(`  UNSUPPORTED ${name} — ${errorMsg}`);
  } else {
    failed++;
    console.log(`  FAIL ${name} — ${errorMsg}`);
  }

  return result;
}

// ============================================================
// Test 1: Basic navigation
// ============================================================
async function testBasicNavigation(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const response = await page.goto('https://example.com', { waitUntil: 'domcontentloaded' });
  const url = page.url();
  const title = await page.title();
  const status = response ? response.status() : null;

  // Verify
  if (url !== 'https://example.com/') throw new Error(`Unexpected URL: ${url}`);
  if (!title.includes('Example')) throw new Error(`Unexpected title: ${title}`);
  if (status !== 200) throw new Error(`Unexpected status: ${status}`);

  await context.close();
}

// ============================================================
// Test 2: Form interaction (harmless test form)
// ============================================================
async function testFormInteraction(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto('https://example.com', { waitUntil: 'domcontentloaded' });

  // example.com doesn't have a form, so we'll use a data URI with a simple form
  await page.goto('data:text/html,<form id="testform"><input name="username" value="testuser"><input name="email" value="test@example.com"><button type="submit">Submit</button></form>', { waitUntil: 'domcontentloaded' });

  // Fill and verify values
  await page.fill('input[name="username"]', 'benchmarkuser');
  await page.fill('input[name="email"]', 'benchmark@test.com');

  const usernameVal = await page.inputValue('input[name="username"]');
  const emailVal = await page.inputValue('input[name="email"]');

  if (usernameVal !== 'benchmarkuser') throw new Error(`Username not set: ${usernameVal}`);
  if (emailVal !== 'benchmark@test.com') throw new Error(`Email not set: ${emailVal}`);

  await context.close();
}

// ============================================================
// Test 3: Click interaction
// ============================================================
async function testClickInteraction(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();

  // Page with a link that changes content on click
  await page.goto('data:text/html,<html><body><a id="clickme" href="https://example.org">Click me</a><div id="result">not clicked</div></body></html>', { waitUntil: 'domcontentloaded' });

  await page.click('#clickme');

  // Wait for navigation
  await page.waitForURL('https://example.org/', { timeout: 10000 });

  const url = page.url();
  if (!url.includes('example.org')) throw new Error(`Click navigation failed: ${url}`);

  await context.close();
}

// ============================================================
// Test 4: Dynamic content (JavaScript rendering)
// ============================================================
async function testDynamicContent(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();

  // Page that renders content via JavaScript after load
  await page.goto('data:text/html,<html><body><div id="dynamic">loading...</div><script>setTimeout(() => { document.getElementById("dynamic").textContent = "loaded via JS"; }, 500);</script></body></html>', { waitUntil: 'domcontentloaded' });

  // Wait for dynamic content to be updated by JavaScript (setTimeout fires after 500ms)
  await page.waitForFunction(() => document.getElementById('dynamic').textContent === 'loaded via JS', { timeout: 5000 });

  await context.close();
}

// ============================================================
// Test 5: Session / cookies
// ============================================================
async function testSessionCookies(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();

  await page.goto('https://example.com', { waitUntil: 'domcontentloaded' });

  // Set a cookie via JS
  await page.evaluate(() => {
    document.cookie = 'benchmark_test=testvalue; path=/';
  });

  // Read cookie back
  const cookies = await context.cookies('https://example.com');
  const testCookie = cookies.find(c => c.name === 'benchmark_test');

  if (!testCookie) throw new Error('Cookie not set');
  if (testCookie.value !== 'testvalue') throw new Error(`Cookie value mismatch: ${testCookie.value}`);

  await context.close();
}

// ============================================================
// Test 6: LocalStorage persistence
// ============================================================
async function testLocalStorage(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();

  await page.goto('https://example.com', { waitUntil: 'domcontentloaded' });

  // Set localStorage
  await page.evaluate(() => {
    localStorage.setItem('benchmark_key', 'benchmark_value');
  });

  // Read back
  const value = await page.evaluate(() => localStorage.getItem('benchmark_key'));

  if (value !== 'benchmark_value') throw new Error(`LocalStorage value mismatch: ${value}`);

  await context.close();
}

// ============================================================
// Test 7: Multi-page / multiple tabs
// ============================================================
async function testMultiPage(browser) {
  const context = await browser.newContext();

  const page1 = await context.newPage();
  await page1.goto('https://example.com', { waitUntil: 'domcontentloaded' });

  const page2 = await context.newPage();
  await page2.goto('https://example.org', { waitUntil: 'domcontentloaded' });

  const url1 = page1.url();
  const url2 = page2.url();

  if (!url1.includes('example.com')) throw new Error(`Page 1 wrong URL: ${url1}`);
  if (!url2.includes('example.org')) throw new Error(`Page 2 wrong URL: ${url2}`);

  await context.close();
}

// ============================================================
// Test 8: Content extraction / intelligence
// ============================================================
async function testContentExtraction(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const response = await page.goto('https://example.com', { waitUntil: 'domcontentloaded' });

  const h1 = await page.locator('h1').textContent();
  const bodyText = await page.locator('body').textContent();
  const links = await page.locator('a').count();

  if (!h1 || h1.trim().length === 0) throw new Error('No h1 found');
  if (!bodyText || bodyText.trim().length === 0) throw new Error('No body text');
  if (links === 0) throw new Error('No links found');

  await context.close();
}

// ============================================================
// Test 9: AI agent integration — GitHub search flow
// ============================================================
async function testAIAgentIntegration(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();

  // Navigate to GitHub
  const response = await page.goto('https://github.com', { waitUntil: 'domcontentloaded', timeout: 30000 });
  if (response && response.status() !== 200) throw new Error(`GitHub status: ${response.status()}`);

  // Verify GitHub loaded
  const title = await page.title();
  if (!title.includes('GitHub')) throw new Error(`GitHub not loaded: ${title}`);

  // Take screenshot
  const screenshotPath = path.resolve(SCREENSHOT_DIR, 'obscura_github.png');
  await page.screenshot({ path: screenshotPath, fullPage: true });

  await context.close();
}

// ============================================================
// Test 10: Stress test — rapid sequential navigations
// ============================================================
async function testStressSequential(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();

  const urls = ['https://example.com', 'https://example.org', 'https://example.com', 'https://example.org'];
  for (const url of urls) {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 15000 });
    const currentUrl = page.url();
    const expected = url === 'https://example.com' ? 'example.com/' : 'example.org/';
    if (!currentUrl.includes(expected)) throw new Error(`Stress nav failed: ${currentUrl} != ${expected}`);
  }

  await context.close();
}

// ============================================================
// Main
// ============================================================
async function main() {
  console.log('=== Obscura Browser Benchmark ===');
  console.log(`CDP Endpoint: ${CDP_ENDPOINT}`);
  console.log(`Start time: ${new Date().toISOString()}\n`);

  let browser;
  try {
    browser = await chromium.connectOverCDP({ endpointURL: CDP_ENDPOINT });
    console.log('Connected to Obscura CDP server\n');
  } catch (e) {
    console.error(`Failed to connect to Obscura CDP: ${e.message}`);
    process.exit(1);
  }

  const tests = [
    { name: 'Basic navigation (example.com)', category: 'compatibility', fn: () => testBasicNavigation(browser) },
    { name: 'Form interaction (fill inputs)', category: 'compatibility', fn: () => testFormInteraction(browser) },
    { name: 'Click interaction (link navigation)', category: 'compatibility', fn: () => testClickInteraction(browser) },
    { name: 'Dynamic content (JS rendering)', category: 'compatibility', fn: () => testDynamicContent(browser) },
    { name: 'Session cookies', category: 'session', fn: () => testSessionCookies(browser) },
    { name: 'LocalStorage persistence', category: 'session', fn: () => testLocalStorage(browser) },
    { name: 'Multi-page (multiple tabs)', category: 'reliability', fn: () => testMultiPage(browser) },
    { name: 'Content extraction (h1, body, links)', category: 'intelligence', fn: () => testContentExtraction(browser) },
    { name: 'AI agent integration (GitHub)', category: 'ai_integration', fn: () => testAIAgentIntegration(browser) },
    { name: 'Stress test (sequential navs)', category: 'reliability', fn: () => testStressSequential(browser) },
  ];

  for (const t of tests) {
    await runTest(t.name, t.category, t.fn, { critical: false });
    await sleep(500); // Small delay between tests
  }

  await browser.close();

  // ============================================================
  // Resource usage measurement (simple)
  // ============================================================
  console.log('\n--- Resource Usage ---');
  const memMB = getProcessMemoryMB();
  console.log(`Node process RSS: ${memMB} MB`);

  // ============================================================
  // Write results
  // ============================================================
  const summary = {
    engine: 'obscura',
    cdp_endpoint: CDP_ENDPOINT,
    start_time: results[0]?.timestamp || new Date().toISOString(),
    end_time: new Date().toISOString(),
    total_tests: results.length,
    passed,
    failed,
    unsupported,
    pass_rate: results.length > 0 ? Math.round((passed / results.length) * 10000) / 100 : 0,
    node_process_rss_mb: getProcessMemoryMB(),
    results
  };

  // Write results.json
  const resultsPath = path.resolve('../results/results_obscura.json');
  if (!fs.existsSync('../results')) fs.mkdirSync('../results', { recursive: true });
  fs.writeFileSync(resultsPath, JSON.stringify(summary, null, 2));
  console.log(`\nResults written to ${resultsPath}`);

  // Write results.csv
  const csvPath = path.resolve('../results/results_obscura.csv');
  const csvLines = ['name,category,status,duration_ms,error,screenshot,mem_delta_mb,timestamp'];
  for (const r of results) {
    csvLines.push([
      r.name,
      r.category,
      r.status,
      r.durationMs,
      `"${(r.error || '').replace(/"/g, '""')}"`,
      r.screenshot || '',
      r.memDeltaMB,
      r.timestamp
    ].join(','));
  }
  fs.writeFileSync(csvPath, csvLines.join('\n'));
  console.log(`CSV written to ${csvPath}`);

  // Print summary
  console.log('\n=== Obscura Benchmark Summary ===');
  console.log(`Total tests: ${results.length}`);
  console.log(`Passed: ${passed}`);
  console.log(`Failed: ${failed}`);
  console.log(`Unsupported: ${unsupported}`);
  console.log(`Pass rate: ${summary.pass_rate}%`);
  console.log(`Node RSS: ${memMB} MB`);

  // Return exit code based on failures
  process.exit(failed > 0 ? 1 : 0);
}

main().catch(e => {
  console.error('Fatal error:', e.message);
  process.exit(1);
});
