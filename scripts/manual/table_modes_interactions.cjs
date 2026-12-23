// Use table_modes_browser_check.py to generate private-safe fixtures and start the local HTTP server.
const { chromium }=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const fx=JSON.parse(fs.readFileSync(process.env.SGS_FIXTURES));
(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE || undefined,args:['--no-sandbox','--disable-dev-shm-usage']});
 async function open(mode,viewport) {
  const fixture=fx[mode], p=await b.newPage({viewport,hasTouch:viewport.width<900});
  const sent=[],errors=[];p.on('pageerror',e=>errors.push(e.message));
  await p.routeWebSocket('**/*',ws=>ws.onMessage(msg=>sent.push(JSON.parse(msg))));
  await p.addInitScript(cfg=>sessionStorage.setItem('gameConfig',JSON.stringify(cfg)),fixture.cfg);
  await p.goto(process.env.BASE_URL + '/game.html',{waitUntil:'domcontentloaded'});
  await p.waitForFunction(()=>window.GameUI && window.gameClient && document.querySelector('.pt-owner'));
  await p.evaluate(state=>{gameClient.connected=true;gameClient.gameId='fixture';gameClient.onStateUpdate(state)},fixture.state);
  return {p,fixture,sent,errors};
 }
 try {
  const {p,fixture,errors}=await open('8人身份局',{width:1366,height:768});
  await p.evaluate(state=>{
   state.phase='play';
   gameClient.onStateUpdate(state);
   gameClient.onYourTurn({hand:state.self_hand,actions:[{type:'end_phase'}],timeout:120});
  },fixture.state);
  for(const [width,height] of [[1366,768],[390,844],[844,390],[360,640],[1366,768]]) {
   await p.setViewportSize({width,height});await p.waitForTimeout(180);
   const geo=await p.evaluate(()=>{
     const r=e=>e.getBoundingClientRect();
     const hud=r(document.querySelector('.hud')), action=r(document.querySelector('#actionBar')), hand=r(document.querySelector('#hand')), arena=r(document.querySelector('#arena'));
     const frames=[...document.querySelectorAll('#opponents .seat-frame')];
     return {frames:frames.map(e=>{const a=r(e); const pt=document.elementFromPoint(a.x+a.width/2,a.y+a.height/2);return {top:a.top,bottom:a.bottom,w:a.width,click:!!pt&&e.contains(pt)}}),hudBottom:hud.bottom,actionTop:action.top,actionBottom:action.bottom,handTop:hand.top,arenaTop:arena.top,arenaBottom:arena.bottom}
   });
   assert.equal(geo.frames.length,7);
   assert.ok(geo.frames.every(row=>row.click && row.top>=geo.hudBottom-1 && row.bottom<=geo.actionTop+1),JSON.stringify(geo));
   assert.ok(geo.actionBottom<=geo.handTop+1,JSON.stringify(geo));
   assert.ok(await p.locator('#endBtn').isEnabled());
   console.log('ACTIVE_ORIENTATION',width,height,Math.round(geo.frames[0].w),geo.actionTop,geo.handTop);
   if(process.env.SGS_SCREENSHOT_DIR) {
       fs.mkdirSync(process.env.SGS_SCREENSHOT_DIR,{recursive:true});
       await p.screenshot({path:require('node:path').join(process.env.SGS_SCREENSHOT_DIR,'active-eight-'+width+'x'+height+'.png')});
   }
  }
  await p.locator('#sideClose').click();await p.waitForTimeout(180);
  assert.ok(await p.evaluate(()=>document.querySelector('#battle').classList.contains('side-collapsed')));
  assert.deepEqual(errors,[]);await p.close();
  const l=await open('斗地主',{width:390,height:844});
  const lp=l.p, heroes=l.fixture.state.players.map(x=>x.hero);
  await lp.evaluate(({state,heroes})=>{
   state.hero_draft={mode:'standard',active:true,stage:'landlord_bid',lord_id:null,pending_ids:[0]};
   gameClient.onStateUpdate(state);
   gameClient.onRequireResponse({kind:'choose_option',request_id:'bid1',player_id:0,timeout:120,selection:{skill_name:'叫地主'},prompt:'抢地主：当前最高分：1。\n你的候选：',bid_heroes:heroes,options:[{label:'不叫'},{label:'叫2分'},{label:'叫3分'}]});
  },{state:l.fixture.state,heroes});
  assert.equal(await lp.locator('.hd-bid-options button').count(),3);
  assert.equal(await lp.locator('.hd-team-grid .hd-team-hero').count(),3);
  await lp.locator('.hd-bid-options button').nth(1).click();
  await lp.locator('#hdOk').click();
  await lp.waitForTimeout(100);
  assert.ok(l.sent.some(x=>x.action?.request_id==='bid1'&&x.action.option_index===1));
  // New stage must invalidate bid selection and expose only the viewer's hero choices.
  await lp.evaluate(({state,heroes})=>{
   state.hero_draft={mode:'standard',active:true,stage:'landlord_heroes',lord_id:1,pending_ids:[0,1,2]};
   gameClient.onStateUpdate(state);
   gameClient.onRequireResponse({kind:'choose_hero',request_id:'hero1',player_id:0,timeout:120,heroes:[heroes[0],heroes[1]],draft:{stage:'landlord_heroes',identity:'farmer',seat:2,hp_bonus:0,teammate_candidates:[heroes[2]]}});
  },{state:l.fixture.state,heroes});
  assert.ok((await lp.locator('.hd-who-txt').innerText()).includes('农民'));
  assert.equal(await lp.locator('.hd-card').count(),2);
  assert.equal(await lp.locator('.hd-team-grid .hd-team-hero').count(),1);
  await lp.locator('.hd-card').nth(1).click();await lp.locator('#hdOk').click();await lp.waitForTimeout(100);
  assert.ok(l.sent.some(x=>x.action?.request_id==='hero1'&&x.action.option_index===1));
  assert.deepEqual(l.errors,[]);
  console.log('LANDLORD_DRAFT_OK');
  await lp.close();
  const t=await open('2v2',{width:844,height:390});
  const tp=t.p,th=t.fixture.state.players.map(x=>x.hero);
  await tp.evaluate(({state,th})=>{
   state.hero_draft={mode:'standard',active:true,stage:'team',lord_id:null,pending_ids:[0,1,2,3]};
   gameClient.onStateUpdate(state);
   gameClient.onRequireResponse({kind:'choose_hero',request_id:'team1',player_id:0,timeout:120,heroes:th.slice(0,3),draft:{stage:'team',identity:'team_a',seat:1,hp_bonus:0,teammate_candidates:[th[3]]}});
  },{state:t.fixture.state,th});
  assert.ok((await tp.locator('.hd-who-txt').innerText()).includes('A队'));
  assert.equal(await tp.locator('.hd-card').count(),3);
  assert.equal(await tp.locator('.hd-team-grid .hd-team-hero').count(),1);
  await tp.locator('.hd-card').nth(2).click();await tp.locator('#hdOk').click();await tp.waitForTimeout(80);
  assert.ok(t.sent.some(x=>x.action?.request_id==='team1'&&x.action.option_index===2));
  assert.deepEqual(t.errors,[]);
  console.log('TEAM_DRAFT_OK');
  await tp.close();
 } finally {await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
