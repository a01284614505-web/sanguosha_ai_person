// Use table_modes_browser_check.py to generate private-safe fixtures and start the local HTTP server.
const { chromium } = require('playwright');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const fixtures = JSON.parse(fs.readFileSync(process.env.SGS_FIXTURES,'utf8'));
(async () => {
 const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE || undefined, args:['--no-sandbox','--disable-dev-shm-usage']});
 try {
  for (const [mode, fixture] of Object.entries(fixtures)) {
   for (const [width,height] of [[1366,768],[390,844],[360,640],[844,390]]) {
    const page = await browser.newPage({viewport:{width,height},hasTouch:width<900});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.routeWebSocket('**/*', ws=>{ws.onMessage(()=>{});});
    await page.addInitScript(cfg=>sessionStorage.setItem('gameConfig',JSON.stringify(cfg)),fixture.cfg);
    await page.goto(process.env.BASE_URL + '/game.html',{waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>window.GameUI && window.gameClient && document.querySelector('.pt-owner'));
    await page.evaluate(state=>gameClient.onStateUpdate(state),fixture.state);
    await page.waitForTimeout(100);
    const geo = await page.evaluate(()=> {
     const R = e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,b:r.bottom,r:r.right}};
     const seats=[...document.querySelectorAll('#opponents .seat-frame')].map(e=>{
      const rc=R(e);const pt=document.elementFromPoint(rc.x+rc.w/2,rc.y+rc.h/2);
      return {rc,click:!!pt && e.contains(pt),parent:e.closest('.seat').dataset.seat};
     });
     return {hud:R(document.querySelector('.hud')), field:R(document.querySelector('#field')), my:R(document.querySelector('#myArea')),
      arena:R(document.querySelector('#arena')), action:R(document.querySelector('#actionBar')),seats,
      fullWidth:document.documentElement.scrollWidth,innerWidth};
    });
    assert.equal(geo.seats.length,fixture.state.players.length-1);
    assert.ok(geo.fullWidth<=geo.innerWidth+1,JSON.stringify(geo));
    for(const seat of geo.seats) {
     assert.ok(seat.click, mode+' '+width+' geometry '+JSON.stringify(geo));
     assert.ok(seat.rc.y>=geo.hud.b-1,mode+' '+width+' HUD overlap '+JSON.stringify(geo));
     assert.ok(seat.rc.b<=geo.my.y+1,mode+' '+width+' hand overlap '+JSON.stringify(geo));
    }
    const overlap = (a,b)=>Math.min(a.r,b.r)-Math.max(a.x,b.x)>2 && Math.min(a.b,b.b)-Math.max(a.y,b.y)>2;
    for(let i=0;i<geo.seats.length;i++) for(let j=i+1;j<geo.seats.length;j++) assert.ok(!overlap(geo.seats[i].rc,geo.seats[j].rc));
    const seats=page.locator('#opponents .seat-frame');
    for(const seat of await seats.all()) {
     await seat.click();
     await page.waitForSelector('#playerInfoModal[open]',{timeout:3000});
     await page.keyboard.press('Escape');
    }
    if(mode==='2v2') {
     const partner=fixture.state.teammate_hand.player_id;
     await page.locator('#opponents .seat[data-id="'+partner+'"] .seat-frame').click();
     assert.equal(await page.locator('#teammateHandSection .card').count(),fixture.state.teammate_hand.cards.length);
     await page.evaluate(st=>gameClient.onStateUpdate(st),fixture.spectator);
     assert.equal(await page.locator('#teammateHandSection .card').count(),0);
     await page.keyboard.press('Escape');
     await page.evaluate(st=>gameClient.onStateUpdate(st),fixture.state);
    }
    if(mode==='斗地主') assert.ok(await page.locator('#myHero .scene-skill').count()>0);
    assert.deepEqual(errors,[]);
    console.log('GEOMETRY', mode, width,height,geo.seats.map(s=>Math.round(s.rc.w)+'x'+Math.round(s.rc.h)).join(','),'HUD',Math.round(geo.hud.b),'arena',Math.round(geo.arena.y)+'-'+Math.round(geo.arena.b),'field',Math.round(geo.field.h));
    if(mode==='8人身份局' && process.env.SGS_SCREENSHOT_DIR) {
        fs.mkdirSync(process.env.SGS_SCREENSHOT_DIR,{recursive:true});
        await page.screenshot({path:require('node:path').join(process.env.SGS_SCREENSHOT_DIR,'eight-'+width+'x'+height+'.png')});
    }
    await page.close();
   }
  }
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
