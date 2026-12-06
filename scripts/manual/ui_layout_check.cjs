/* Optional Playwright regression. Start the game server with a disposable data
 * folder, then run: SGS_TEST_ORIGIN=http://127.0.0.1:19777 node this-file.
 * SGS_CHROMIUM_PATH may point at a locally installed Chromium.
 */
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const origin = process.env.SGS_TEST_ORIGIN || 'http://127.0.0.1:8888';
const expectedNavigation = ['index.html','handbook.html','skins.html','history.html','logs.html','settings.html'];
const shots = process.env.SGS_SCREENSHOT_DIR;

async function contextFor(browser, width, height) {
    const context = await browser.newContext({ viewport: {width, height}, locale: 'zh-CN',
        reducedMotion: 'reduce' });
    await context.route('**/*', route => {
        const uri = new URL(route.request().url());
        if (uri.origin !== origin || (uri.pathname === '/api/skins/image' && (uri.searchParams.get('skin_id') || '').startsWith('nn_')))
            return route.abort();
        return route.continue();
    });
    return context;
}
async function picture(page, name) {
    if (shots) {
        await page.evaluate(() => document.fonts.ready);
        await page.screenshot({path: shots + '/' + name, animations: 'disabled', quality: 85});
    }
}
async function fixture() {
    const browser = await chromium.launch({headless:true,
        executablePath:process.env.SGS_CHROMIUM_PATH || undefined,
        args:['--no-sandbox','--disable-dev-shm-usage','--disable-gpu']});
    const errors = [];
    try {
        const desktop = await contextFor(browser, 1440, 920);
        const page = await desktop.newPage();
        page.on('pageerror', error => errors.push(error.message));
        await page.goto(origin + '/', {waitUntil:'networkidle'});
        await page.waitForFunction(() => document.querySelector('#startGameBtn')?.disabled === false);
        const boxes = await page.evaluate(() => {
            const rect = sel => document.querySelector(sel).getBoundingClientRect();
            return {heroHeight:rect('.mode-hall').height, guestsGap:rect('.guests').top - rect('.mode-hall').bottom,
                startBottom:rect('#startGameBtn').bottom, viewport:innerHeight};
        });
        assert.ok(boxes.heroHeight < 420 && boxes.guestsGap < 35 && boxes.startBottom < boxes.viewport, JSON.stringify(boxes));
        await page.locator('#playerName').fill('试玩牌友');
        await picture(page, '01-lobby.jpg');
        console.log('Desktop lobby:', JSON.stringify(boxes));

        await page.locator('.site-nav a[href="skins.html"]').click();
        await page.locator('.sk-hero[data-hero="sunquan"]').click();
        const png = await page.evaluate(() => {
            const c = document.createElement('canvas'); c.width=100; c.height=140;
            const ctx = c.getContext('2d'); ctx.fillStyle='#24538a'; ctx.fillRect(0,0,100,140);
            ctx.fillStyle='#e6b364'; ctx.fillRect(18,24,64,92);
            return c.toDataURL().split(',')[1];
        });
        await page.locator('#skFile').setInputFiles({name:'ui-test.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')});
        await page.waitForFunction(() => document.querySelector('#skPanelStatus').textContent.includes('已导入'));
        const selectedFixture = await page.evaluate(async () => {
            const profile = JSON.parse(localStorage.getItem('profileId'));
            return await (await fetch('/api/skins?profile_id=' + profile)).json();
        });
        await page.route('**/api/skins/import-link', async route => {
            const data = route.request().postDataJSON();
            assert.equal(data.url, 'https://github.com/example/portrait/blob/main/demo.png');
            assert.equal(data.hero_id, 'sunquan');
            await route.fulfill({json:selectedFixture});
        });
        await page.locator('#skLink').fill('https://github.com/example/portrait/blob/main/demo.png');
        await page.locator('#skImportLink').click();
        await page.waitForFunction(() => document.querySelector('#skPanelStatus').textContent.includes('链接已导入'));
        await page.locator('#skClose').click();
        const portrait=page.locator('.sk-hero[data-hero="sunquan"] img');
        const skin=await portrait.getAttribute('src');
        assert.ok(skin.includes('/api/skins/image'));
        await page.locator('.site-nav a[href="logs.html"]').click();
        assert.equal(await page.locator('.site-nav a[aria-current="page"]').getAttribute('href'), 'logs.html');
        await page.locator('.site-nav a[href="skins.html"]').click();
        await page.waitForFunction(url => document.querySelector('.sk-hero[data-hero="sunquan"] img')?.getAttribute('src')===url, skin);
        assert.deepEqual(await page.locator('.site-nav a').evaluateAll(a=>a.map(x=>x.getAttribute('href'))), expectedNavigation);
        console.log('Uploaded skin selection survives gallery → logs → gallery');

        await page.locator('.site-nav a[href="settings.html"]').click();
        assert.ok(await page.locator('#settingsTitle').isVisible());
        assert.equal(await page.locator('.settings-advanced').getAttribute('open'), null);
        await page.locator('#openGlobalSettings').click();
        await page.locator('#gsTheme').selectOption('light');
        await page.locator('#gsSave').click();
        await page.waitForFunction(() => document.documentElement.dataset.theme === 'light');
        await page.locator('#openGlobalSettings').click();
        const light = await page.locator('.gs-card').evaluate(el=>getComputedStyle(el).backgroundColor);
        assert.equal(light,'rgb(236, 224, 194)');
        await page.locator('#gsTheme').selectOption('dark');
        await page.locator('#gsSave').click();
        await page.locator('#wbTitle').fill('浏览器测试');
        await page.locator('#wbContent').fill('设置页交互测试');
        await page.locator('#wbAddBtn').click();
        await page.reload({waitUntil:'networkidle'});
        assert.match(await page.locator('#worldbookList').innerText(), /设置页交互测试/);
        await page.locator('#worldbookList [data-del]').click();
        assert.equal(await page.locator('#worldbookList [data-del]').count(),0);
        await picture(page,'03-settings.jpg');
        console.log('Settings opens, follows theme and preserves worldbook edits');

        await page.locator('.site-nav a[href="index.html"]').click();
        await page.locator('#playerName').fill('试玩牌友');
        await page.locator('#idCardChoices [data-identity="主公"]').click();
        await page.locator('.lobby-options summary').click();
        await page.locator('#chatEnabled').uncheck();
        await page.locator('#freeDraft').check();
        await page.locator('#startGameBtn').click();
        await page.locator('#heroGrid [data-id="sunquan"]').click();
        await page.locator('#confirmBtn').click();
        await page.waitForFunction(s => document.querySelector('#myHero img')?.getAttribute('src')===s &&
            document.querySelectorAll('#opponents .seat').length === 4 &&
            document.querySelectorAll('#log .log-line').length >= 2, skin);
        assert.equal(await page.locator('#tabLog').getAttribute('aria-selected'), 'true');
        assert.equal(await page.locator('#chatToggle').getAttribute('aria-expanded'), 'true');
        await page.locator('#tabChat').click();
        await page.locator('#tabLog').click();
        assert.equal(await page.locator('#myHero img').getAttribute('src'),skin);
        const deskWidth = await page.locator('#field').evaluate(node=>node.getBoundingClientRect().width);
        await page.locator('#sideClose').click();
        assert.equal(await page.locator('#sidePanel').isVisible(),false);
        const expanded = await page.locator('#field').evaluate(node=>node.getBoundingClientRect().width);
        assert.ok(expanded>deskWidth+240);
        await page.locator('#logToggle').click();
        assert.equal(await page.locator('#tabLog').getAttribute('aria-selected'),'true');
        assert.equal(await page.locator('#myHero img').getAttribute('src'),skin);

        await page.setViewportSize({width:412,height:900});
        await page.waitForFunction(()=>document.querySelector('#chatToggle').getAttribute('aria-expanded')==='false');
        await page.locator('#logToggle').click();
        await page.waitForFunction(()=>document.querySelector('#sidePanel').classList.contains('open'));
        await page.locator('#sideClose').click();
        await page.waitForFunction(()=>document.querySelector('#sidePanel').inert);
        console.log('Battle log is default with chat off; desktop collapse reclaims width; mobile drawer closes');
        assert.deepEqual(errors, []);

        const mobile = await contextFor(browser, 360, 820);
        const phone = await mobile.newPage();
        for (const name of expectedNavigation) {
            await phone.goto(origin + '/' + name, {waitUntil:'domcontentloaded'});
            assert.deepEqual(await phone.locator('.site-nav a').evaluateAll(a=>a.map(x=>x.getAttribute('href'))), expectedNavigation);
            assert.ok(await phone.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1), name);
        }
        console.log('All six top-level routes fit at 360px without horizontal scrolling');

        const batch = await desktop.newPage();
        const calls = [];
        const entries = [1,2,3].map(i=>({skin_id:'nn_'+i, bytes:10000, cached:i===3}));
        await batch.route('**/api/skins/catalog', route => route.fulfill({
            json:{success:true,heroes:{sunquan:entries}}
        }));
        await batch.route('**/api/skins/image?**', route => {
            const id=new URL(route.request().url()).searchParams.get('skin_id');
            if (!id?.startsWith('nn_')) return route.continue();
            calls.push(id);
            return id==='nn_1'
                ? route.fulfill({contentType:'image/png',body:Buffer.from(png,'base64')})
                : route.fulfill({status:502,json:{message:'fixture offline'}});
        });
        await batch.goto(origin+'/skins.html', {waitUntil:'networkidle'});
        await batch.locator('#skDownloadAll').click();
        await batch.waitForSelector('#skDownloadDialog[open]');
        assert.match(await batch.locator('#skDownloadWarning').innerText(), /网络环境不允许下载/);
        assert.deepEqual(calls,[]);
        await batch.locator('#skDownloadDialog [value="download"]').click();
        await batch.waitForFunction(() => document.querySelector('#skDownloadStatus').textContent.includes('下载结束'));
        assert.match(await batch.locator('#skDownloadStatus').innerText(), /已有缓存 1 张，本次下载 1 张，失败 1 张，剩余 0 张/);
        assert.deepEqual(calls.sort(), ['nn_1','nn_2']);
        console.log('Bulk download confirms first, skips cached images, reports a partial failure; no external network used');


        if (shots) {
            const clean=await contextFor(browser,1440,920);
            const screenshot=await clean.newPage();
            await screenshot.goto(origin+'/', {waitUntil:'networkidle'});
            await screenshot.locator('#playerName').fill('试玩牌友');
            await screenshot.locator('#idCardChoices [data-identity="主公"]').click();
            await screenshot.locator('.lobby-options summary').click();
            await screenshot.locator('#chatEnabled').uncheck();
            await screenshot.locator('#freeDraft').check();
            await screenshot.locator('#startGameBtn').click();
            await screenshot.locator('#heroGrid [data-id="sunquan"]').click();
            await screenshot.locator('#confirmBtn').click();
            await screenshot.waitForFunction(()=>document.querySelectorAll('#opponents .seat').length===4 &&
                document.querySelectorAll('#log .log-line').length>=2 &&
                /手牌\s*[1-9]/.test(document.querySelector('#handCount').textContent));
            await picture(screenshot,'02-table.jpg');
        }
    } finally {
        await Promise.race([browser.close(), new Promise(resolve => setTimeout(resolve, 2000))]);
    }
}
fixture().then(()=>process.exit(0),error=>{console.error(error); process.exit(1);});
