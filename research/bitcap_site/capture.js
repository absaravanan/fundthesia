// Capture BIT Capital "bitviz" dashboard widgets at 2x.
const { chromium } = require('playwright');
const OUT = process.argv[2];
const EXE = '/Users/abs/Library/Caches/ms-playwright/chromium-1243/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing';
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch({ executablePath: EXE });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  await page.goto('https://bitcap.com/en/investmentansatz', { waitUntil: 'networkidle', timeout: 60000 });
  // Decline non-essential cookies
  const deny = page.locator('#CybotCookiebotDialogBodyButtonDecline');
  if (await deny.count()) { await deny.click().catch(() => {}); }
  await sleep(1000);
  // Hide sticky nav + cookie widget so they don't overlap crops
  await page.addStyleTag({ content: '.nav_component, .fonds_sticky_nav, #CookiebotWidget { visibility:hidden !important; }' });

  // Scroll entire page slowly to trigger lazy/scroll-triggered init
  const h = await page.evaluate(() => document.body.scrollHeight);
  for (let y = 0; y < h; y += 400) { await page.mouse.wheel(0, 400); await sleep(120); }

  const shot = async (sel, name, wait = 2500) => {
    const el = page.locator(`${sel} >> visible=true`).first();
    await el.scrollIntoViewIfNeeded();
    await sleep(wait);
    await el.screenshot({ path: `${OUT}/${name}.png` });
    console.log('saved', name);
  };
  const embed = s => `.w-embed:has(${s})`;

  // 1. Human x AI platform diagram
  await shot(embed('.bvae-vp'), '01_human_x_ai_platform');

  // 2. KPI forecasts – each company tab
  const kpiTabs = page.locator(".bvkp-tab >> visible=true");
  for (let i = 0; i < await kpiTabs.count(); i++) {
    await kpiTabs.nth(i).click();
    await shot(embed('.bvkp-vp'), `02_kpi_forecast_company_${'abc'[i]}`, 3000);
  }

  // 3. AI agent – each mode tab, wait for the scripted run to finish
  const agTabs = page.locator(".bvaa-tab >> visible=true");
  for (let i = 0; i < await agTabs.count(); i++) {
    await agTabs.nth(i).click();
    const label = (await agTabs.nth(i).innerText()).trim().toLowerCase().replace(/\W+/g, '_');
    await shot(embed('.bvaa-vp'), `03_ai_agent_${label}`, 12000);
  }

  // 4. Data machine – Data / Models / Outputs tabs
  const dmTabs = page.locator(".bv-tab >> visible=true");
  const dmNames = ['data_input', 'models_process', 'outputs_delivery'];
  for (let i = 0; i < await dmTabs.count(); i++) {
    await dmTabs.nth(i).click();
    await shot(embed('.bv-canvas'), `04_data_machine_${dmNames[i] || i}`, 3000);
  }

  // 5. Risk management cards
  await shot('.u-grid:has(.hover_card_component)', '05_risk_management_cards', 2000);

  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
