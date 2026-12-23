const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(async () => {
    const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || '/usr/bin/chromium' });
    try {
        await Promise.all([[1366, 768], [844, 390]].map(async ([width, height]) => {
            const page = await browser.newPage({viewport: {width, height}, hasTouch: width < 900});
            page.setDefaultTimeout(5000);
            page.on('pageerror', err => console.error(err.message));
            await page.goto((process.env.BASE_URL || 'http://127.0.0.1:8888') + '/index.html');
            await page.click('[data-mode="8人身份局"]');
            await page.click('.lobby-options summary');
            await page.check('#freeDraft');
            await page.click('#startGameBtn');
            await page.click('#playSingle');
            await page.click('.hero-card[data-id="liubei"]');
            await page.click('#confirmBtn');
            const seats = page.locator('#opponents .seat-frame');
            await seats.nth(6).waitFor({timeout: 12000});
            assert.equal(await seats.count(), 7);
            assert.equal(await page.evaluate(() => GameUI.cfg.ais.filter(a => !a.apiKey && !a.api_key).length), 7);
            for (const seat of await seats.all()) {
                if (width < 900) await seat.tap();
                else await seat.click();
                await page.waitForSelector("#playerInfoModal[open]");
                await page.keyboard.press("Escape");
            }
            console.log(width, 'seven seats clicked');
            await page.click('#trusteeBtn');
            await page.selectOption('#trusteeSource', 'rules');
            await page.click('#trusteeForm [type=submit]');
            await page.waitForSelector('#endModal[open]', {timeout: 480000});
            const title = await page.textContent('#endTitle');
            assert.match(title, /旗开得胜|惜败一局/);
            console.log(width, title);
            await page.close();
        }));
    } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
