/**
 * 真实浏览器验收脚本（Playwright + Chromium，只做真实点击/输入）。
 *
 * 原则：不注入假 WS 消息，不伪造合法操作，不直接改游戏内部状态；每项检查要么 pass，
 * 要么 skipped 并写明原因，失败则记为 fail（退出码 1）。不得为了通过而删检查项。
 *
 * 分组（按此顺序执行，可用 BC_GROUPS 只跑其中几组）：
 *   lobby    大厅：档案 ID、旧战绩提示、服务端档案字段、身份卡（卡面 + 四枚身份印）
 *   history  历史页
 *   game     对局：开局、回合倒计时与技能选取/取消、座位点击、托管、战报页签与决策轨迹
 *   chat     席间聊天：切席间页签、发一句话、断言只出现一次且为真人样式
 *   cheat    作弊局认知笔记：非作弊局没有 "›"；勾选作弊模式开局后 AI 座位出现 "›"，点开有笔记区块（规则 AI 显示"无笔记"）
 *   level    热闹程度（T3a）：大厅可选三档（默认正常）；选"热闹"开局后对局页状态为 lively；对局设置弹窗里改成"安静"，
 *            发 update_settings 后界面（再次打开弹窗）显示新档位，对局状态同步为 quiet
 *   draft    正式选将面板（默认流程）与自由选将开关
 *   skins    皮肤画廊：27 名武将网格、无红字报错、点武将开面板、点候选设为"使用中"（候选图要服务器能连 GitHub 或已缓存，否则记 skipped）、
 *            自定义导入一张 PNG 并设为使用中、恢复默认
 * 往后加新组：在 GROUPS 里加一项 {name, run}，用 pass()/skip() 记录，需要对局时调用 ensureGame()。
 *
 * 运行（先起服务器，8888 HTTP / 8889 WS；务必用隔离的战绩与日志路径）：
 *   SANGUOSHA_HISTORY_PATH=/tmp/xxx/history.json SANGUOSHA_GAME_LOG_DIR=/tmp/xxx/logs \
 *     PYTHONPATH=... python3 game_server.py &
 *   # 不带预置档案（全新档案，只有见面礼 1 张身份卡）：
 *   PLAYWRIGHT_MODULE=/opt/npm-tools/node_modules/playwright node scripts/manual/browser_check.cjs
 *   # 带预置档案（先 seed，档案有见面礼 + 连胜奖励共 2 张卡）：
 *   SANGUOSHA_HISTORY_PATH=/tmp/xxx/history.json python3 scripts/manual/seed_browser_profile.py my_prof_1
 *   BC_PROFILE_ID=my_prof_1 PLAYWRIGHT_MODULE=... node scripts/manual/browser_check.cjs
 *   # 手机视口：BC_VIEWPORT=390x844 ；只跑某些组：BC_GROUPS=lobby,chat
 *
 * 环境变量（旧的 B5_PROFILE_ID / B5_BASE_URL 仍然认）：
 *   PLAYWRIGHT_MODULE  playwright 模块路径（默认 'playwright'）
 *   BC_BASE_URL        默认 http://127.0.0.1:8888
 *   BC_PROFILE_ID      预置档案 ID（需先用 seed_browser_profile.py 预置）
 *   BC_VIEWPORT        默认 1280x900
 *   BC_GROUPS          逗号分隔的组名，默认全部
 *   BC_TURN_WAIT_MS    等待真人 your_turn 的上限，默认 60000
 *   BC_OUT_DIR         失败截图目录，默认系统临时目录
 */
const os = require('os');
const path = require('path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const base = process.env.BC_BASE_URL || process.env.B5_BASE_URL || 'http://127.0.0.1:8888';
const profileEnv = process.env.BC_PROFILE_ID || process.env.B5_PROFILE_ID || '';
const [vw, vh] = (process.env.BC_VIEWPORT || '1280x900').split('x').map(Number);
const wanted = (process.env.BC_GROUPS || '').split(',').map(s => s.trim()).filter(Boolean);
const turnWait = Number(process.env.BC_TURN_WAIT_MS || 60000);
const outDir = process.env.BC_OUT_DIR || os.tmpdir();
const PLAYER_NAME = '浏览器验收';

const results = [];
let curGroup = '';
class CheckFail extends Error {}
const pass = (name, ok, detail = '') => {
  if (!ok) throw new CheckFail(name + (detail ? ' | ' + detail : ''));
  results.push({group: curGroup, name, status: 'pass', detail});
};
const skip = (name, reason) => results.push({group: curGroup, name, status: 'skipped', reason});

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--no-sandbox']});
  const page = await browser.newPage({viewport: {width: vw, height: vh}});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  if (profileEnv) {
    await page.addInitScript(id => localStorage.setItem('profileId', JSON.stringify(id)), profileEnv);
  }

  // ---- 公用步骤 -------------------------------------------------------------------------
  const isDrawer = () => page.evaluate(() => matchMedia('(max-width: 1100px)').matches);
  // 手机上侧栏是抽屉：先点右上角聊天钮展开；宽屏常驻，什么都不用做。
  const openSide = async () => {
    if (await isDrawer() && !(await page.locator('#sidePanel.open').count())) await page.locator('#chatToggle').click();
  };
  const profileIdNow = () => page.evaluate(() => JSON.parse(localStorage.getItem('profileId') || 'null'));
  const gotoLobby = async () => {
    await page.goto(base + '/index.html', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#startGameBtn');
    await page.waitForFunction(() => !!JSON.parse(localStorage.getItem('profileId') || 'null'));
  };
  const sealState = () => page.evaluate(() => ({
    checked: document.getElementById('useIdentityCard').checked,
    value: document.getElementById('identitySelect').value,
    aria: [...document.querySelectorAll('#idCardChoices [data-identity]')].filter(b => b.getAttribute('aria-checked') === 'true').map(b => b.dataset.identity)
  }));
  // 开一局：大厅 -> 点身份印选主公 -> 开始 -> 选刘备 -> 进入对局页。返回是否点了身份印。
  const startGame = async (opts = {}) => {
    await gotoLobby();
    // 同一标签页里上一局的 activeGame 会让 game.html 走"重连"而不是新开局；要新开一局就先清掉。
    await page.evaluate(() => { try { sessionStorage.removeItem('activeGame'); } catch (_) {} });
    await page.locator('#playerName').fill(PLAYER_NAME);
    let usedSeal = false;
    try {
      await page.waitForFunction(() => !document.getElementById('identityCardSection').hidden, null, {timeout: 8000});
      await page.locator('#idCardChoices [data-identity="主公"]').click();
      usedSeal = true;
    } catch (_) { /* 没有身份卡就随机身份，回合可能来得晚，turnWait 兜底 */ }
    // 作弊模式勾选会被大厅记在本地偏好里，所以每次开局都显式设置，不依赖上一局；
    // 放在点「开始」之前，避开大厅初始化期间按偏好重置复选框。
    await page.locator('.lobby-options summary').click();
    await page.locator('#cheatMode').setChecked(!!opts.cheat);
    await page.locator('#chatLevel').selectOption(opts.level || 'normal');
    // 大厅默认已是正式选将；原有各组依赖"自由选将"的 select_hero 流程，所以默认勾上自由选将，行为与改动前一致。
    // opts.draft === 'standard' 时走正式选将（见 draft 组）。
    await page.locator('#freeDraft').setChecked(opts.draft !== 'standard');
    await page.locator('#startGameBtn').click();
    if (opts.draft === 'standard') {
      await page.waitForURL('**/game.html');
      return usedSeal;
    }
    await page.waitForURL('**/select_hero.html');
    await page.locator('.hero-card[data-id="liubei"]').click();
    await page.locator('#confirmBtn').click();
    await page.waitForURL('**/game.html');
    await page.waitForFunction(() => window.GameUI && window.GameUI.players && window.GameUI.players.length === 5, null, {timeout: 30000});
    return usedSeal;
  };
  const ensureGame = async () => {
    const ok = page.url().includes('/game.html') && await page.evaluate(() => !!(window.GameUI && window.GameUI.players && window.GameUI.players.length === 5)).catch(() => false);
    if (!ok) await startGame();
  };

  // ---- 各组 -----------------------------------------------------------------------------
  const GROUPS = [];

  GROUPS.push({name: 'lobby', run: async () => {
    await gotoLobby();
    const profileId = await profileIdNow();
    pass('lobby generates safe profile id', /^[-A-Za-z0-9_]{1,128}$/.test(profileId || ''), String(profileId));
    await page.evaluate(() => localStorage.setItem('userData', JSON.stringify({winStreak: 99, identityCards: 99})));
    await page.reload({waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#startGameBtn');
    pass('profile id persists across reload', await profileIdNow() === profileId);
    pass('legacy stats show migration notice only', await page.locator('#legacyRecordNotice').isVisible());
    pass('server profile fields rendered', await page.locator('#winStreak').textContent() !== null && await page.locator('#totalGames').textContent() !== null);

    // 身份卡：卡面 + 四枚身份印（原 check #useIdentityCard / selectOption #identitySelect 已改为隐藏控件，现在只点身份印）
    await page.waitForFunction(() => !document.getElementById('identityCardSection').hidden, null, {timeout: 8000});
    const count = Number(await page.locator('#cardCount').textContent());
    const expectMin = profileEnv ? 2 : 1;
    pass(profileEnv ? 'seeded profile shows welcome card + win reward (>=2)' : 'fresh profile shows welcome card (>=1)', count >= expectMin, 'cardCount=' + count);
    pass('identity card face and four seals rendered', await page.locator('#idCardArt').isVisible() && await page.locator('#idCardChoices [data-identity]').count() === 4);
    const seals = page.locator('#idCardChoices [data-identity="主公"]');
    await seals.click();
    let s = await sealState();
    pass('clicking the 主公 seal selects it (hidden controls follow)', s.checked === true && s.value === '主公' && s.aria.join() === '主公', JSON.stringify(s));
    await seals.click();
    s = await sealState();
    pass('clicking the same seal again cancels the card', s.checked === false && s.value === '' && s.aria.length === 0, JSON.stringify(s));
    await seals.click();
    s = await sealState();
    pass('re-selecting the seal works', s.checked === true && s.value === '主公', JSON.stringify(s));
  }});

  GROUPS.push({name: 'history', run: async () => {
    await gotoLobby();
    await page.locator('a[href="history.html"]').first().click();
    await page.waitForURL('**/history.html');
    await page.waitForSelector('#historyList');
    pass('history page loaded from server', await page.locator('body').innerText().then(t => t.includes('历史')));
    if (profileEnv) {
      await page.waitForFunction(() => document.getElementById('historyList').innerText.includes('验收测试'), null, {timeout: 8000});
      pass('seeded games listed in history', true);
    } else {
      skip('seeded games listed in history', '未带 BC_PROFILE_ID，全新档案没有预置战绩');
    }
  }});

  GROUPS.push({name: 'game', run: async () => {
    const usedSeal = await startGame();
    pass('identity seal clicked in lobby before start', usedSeal || !profileEnv, 'usedSeal=' + usedSeal);
    pass('real game created with five seats', await page.locator('#opponents .seat').count() >= 1);
    // 等真人 your_turn，然后只操作可见的技能/手牌/座位 UI；不提交战术操作进规则引擎。
    let gotTurn = true;
    try { await page.waitForFunction(() => window.GameUI && window.GameUI.turn, null, {timeout: turnWait}); }
    catch (_) { gotTurn = false; }
    if (gotTurn) {
      const turn = await page.evaluate(() => ({actions: window.GameUI.turn.actions || [], hand: window.GameUI.hand.length, timeout: window.GameUI.turn.timeout}));
      const timerState = await page.evaluate(() => ({deadline: window.GameUI.reqDeadline > Date.now(), visible: getComputedStyle(document.getElementById('abTimer')).visibility === 'visible', idleTracked: window.GameUI.idleSince > 0, warningScheduled: !!window.GameUI.idleWarningTimer}));
      pass('real your_turn shows 120s action timer and five-minute idle warning is scheduled', turn.actions.length > 0 && timerState.deadline && timerState.visible && timerState.idleTracked && timerState.warningScheduled, JSON.stringify({turn: {n: turn.actions.length, hand: turn.hand, timeout: turn.timeout}, timerState}));
      const skill = turn.actions.find(a => a.type === 'use_skill' && a.skill_name === '仁德');
      if (skill) {
        await page.locator('.skill-btn[data-skill="仁德"]').click();
        pass('actual skill selection enters skill mode', await page.evaluate(() => window.GameUI.sel?.kind === 'skill'));
        if (turn.hand > 0) {
          await page.locator('#hand [data-index="0"]').click();
          pass('actual hand card selectable for skill', await page.evaluate(() => window.GameUI.sel?.cards.length === 1));
        } else {
          skip('actual hand card selectable for skill', '手牌为 0，无牌可点');
        }
        await page.locator('#cancelBtn').click();
        pass('skill choice can be canceled by UI', await page.evaluate(() => !window.GameUI.sel));
        await page.locator('#endBtn').click();
        await page.waitForFunction(() => !window.GameUI.turn, null, {timeout: 5000}).catch(() => {});
        const idleAfter = await page.evaluate(() => ({idleSince: window.GameUI.idleSince, timer: !!window.GameUI.idleWarningTimer, turn: !!window.GameUI.turn, req: !!window.GameUI.req}));
        pass('real end-phase click clears or restarts local idle warning timer', (idleAfter.idleSince === 0 && !idleAfter.timer) || ((idleAfter.turn || idleAfter.req) && idleAfter.idleSince > 0 && idleAfter.timer), JSON.stringify(idleAfter));
        // 取消改发 cancel（20261017_2156）：只有恰好来了"可取消"请求时才能用真实取消钮验证，不会强造。
        const cancelable = await page.waitForFunction(() => {
          const r = window.GameUI.req;
          return r && !r.expired && r.kind !== 'confirm' && ((r.selection && r.selection.cancelable) || (!r.selection && !(r.options || []).some(o => o.is_pass)));
        }, null, {timeout: 10000}).then(() => true).catch(() => false);
        if (cancelable) {
          const reqId = await page.evaluate(() => window.GameUI.req.request_id);
          await page.locator('#cancelBtn').click();
          await page.waitForFunction(id => !window.GameUI.req || window.GameUI.req.request_id !== id, reqId, {timeout: 5000});
          await page.waitForTimeout(800);
          const badToast = await page.locator('.toast.bad').allInnerTexts();
          pass('cancelable request canceled by real click without error toast', !badToast.some(t => /参数|无效|没有生效/.test(t)), JSON.stringify(badToast));
        } else {
          skip('cancelable request canceled by real click without error toast', '结束出牌后 10 秒内没有来可取消的请求（后续多为必须弃牌的不可取消请求），不强造');
        }
      } else {
        skip('actual skill action click (仁德 select/hand/cancel/end)', '当前真人回合的合法 actions 不含仁德，未伪造合法操作');
      }
    } else {
      skip('real turn countdown and skill selection', turnWait + ' 毫秒内服务端未向浏览器下发真人 your_turn；AI 对局已启动，未注入假 WS/状态');
    }

    const defaultLink = await page.evaluate(() => ({
      configured: !!window.GameUI.cfg.trustee_default,
      localKey: (() => { try { return JSON.parse(localStorage.getItem('gameConfig') || '{}').trustee_default?.apiKey || ''; } catch (_) { return ''; } })()
    }));
    pass('default trustee uses first lobby seat and local config strips its key', defaultLink.configured && !defaultLink.localKey, JSON.stringify({configured: defaultLink.configured, localKeyEmpty: !defaultLink.localKey}));
    await page.locator('#opponents .seat-frame').first().click();
    pass('actual opponent seat click opens hero information', await page.locator('#playerInfoModal').evaluate(e => e.open));
    await page.locator('#playerInfoModal [data-close]').click();

    await page.locator('#trusteeBtn').click();
    pass('trustee modal opens by click', await page.locator('#trusteeModal').evaluate(e => e.open));
    await page.locator('#trusteeSource').selectOption('copy_ai');
    pass('copy AI source reveals seat selector', await page.locator('#trusteeCopyRow').isVisible());
    await page.locator('#trusteeSource').selectOption('custom');
    pass('custom source reveals provider/model controls', await page.locator('#trusteeCustomFields').isVisible());
    await page.locator('#trusteeSource').selectOption('rules');
    await page.locator('#trusteeForm button[type="submit"]').click();
    await page.waitForTimeout(300);
    pass('trustee request accepted by UI', !(await page.locator('#trusteeModal').evaluate(e => e.open)));
    await page.locator('#trusteeBtn').click();
    await page.locator('#trusteeSource').selectOption('default');
    await page.locator('#trusteeForm button[type="submit"]').click();
    await page.waitForFunction(() => (window.GameUI.trustee?.source === 'default') || (window.GameUI.state?.trustee?.source === 'default'), null, {timeout: 10000});
    pass('default model trustee setting reaches server', await page.evaluate(() => (window.GameUI.trustee || window.GameUI.state?.trustee)?.source === 'default'));
    await page.locator('#trusteeBtn').click();
    await page.locator('#trusteeOff').click();
    await page.waitForFunction(() => window.GameUI.trustee?.enabled === false, null, {timeout: 10000});
    pass('trustee can be disabled by click', await page.evaluate(() => window.GameUI.trustee?.enabled === false));

    await openSide();
    await page.locator('#tabLog').click();
    pass('battle log tab opens', await page.locator('#logPane').isVisible());
    const trace = page.locator('#decisionTracePanel');
    pass('decision trace defaults collapsed', !(await trace.evaluate(e => e.open)));
    await trace.locator(':scope > summary').click();
    pass('decision trace can expand by click', await trace.evaluate(e => e.open));
    await trace.locator(':scope > summary').click();
    pass('decision trace can collapse by click', !(await trace.evaluate(e => e.open)));
  }});

  GROUPS.push({name: 'chat', run: async () => {
    await ensureGame();
    await openSide();
    await page.locator('#tabChat').click();
    pass('席间 tab opens', await page.locator('#chatPane').isVisible() && await page.locator('#tabChat').getAttribute('aria-selected') === 'true' && await page.locator('#logPane').isHidden());
    const msg = '席间验收' + Date.now();
    await page.locator('#chatInput').fill(msg);
    await page.locator('#chatForm button[type="submit"]').click();
    await page.waitForFunction(m => [...document.querySelectorAll('#chatList .msg .text')].some(e => e.textContent === m), msg, {timeout: 8000});
    // 无 Key 的规则 AI 不会回复，这是预期；这里只多等一会儿，确认没有重复回显。
    await page.waitForTimeout(1500);
    const rows = await page.evaluate(m => [...document.querySelectorAll('#chatList .msg')]
      .filter(r => r.querySelector('.text')?.textContent === m)
      .map(r => ({cls: r.className, who: r.querySelector('.who b')?.textContent})), msg);
    pass('sent message appears exactly once in 席间', rows.length === 1, JSON.stringify(rows));
    pass('message has human style (kind-human, me)', /\bkind-human\b/.test(rows[0].cls) && /\bme\b/.test(rows[0].cls) && !/\bkind-ai\b/.test(rows[0].cls), rows[0].cls);
    // P5 起聊天名字前带公开座位号（“N号 名字”），座位号必须是 1 起的正整数。
    pass('speaker name is the player', /^[1-9]\d*号 /.test(String(rows[0].who)) && String(rows[0].who).replace(/^[1-9]\d*号 /, '') === PLAYER_NAME, String(rows[0].who));
    pass('input cleared after send', await page.locator('#chatInput').inputValue() === '');
    pass('empty-chat placeholder removed', await page.locator('#chatList .chat-empty').count() === 0);
    const bad = await page.locator('.toast.bad').allInnerTexts();
    pass('no error toast after sending', !bad.some(t => /没连上/.test(t)), JSON.stringify(bad));
  }});

  GROUPS.push({name: 'cheat', run: async () => {
    // 非作弊局：AI 座位没有 "›"，前端也没有收到任何笔记。
    await startGame({cheat: false});
    pass('non-cheat game reports cheat_mode=false', await page.evaluate(() => window.GameUI.state && window.GameUI.state.cheat_mode === false));
    pass('non-cheat game has no cheat-peek "›" on any seat', await page.locator('.cheat-peek').count() === 0);
    pass('non-cheat game client holds no cognitive notes', await page.evaluate(() => Object.keys(window.GameUI.notes || {}).length === 0));
    // 作弊局：勾选作弊模式开局。
    await startGame({cheat: true});
    await page.waitForFunction(() => window.GameUI.state && window.GameUI.state.cheat_mode === true, null, {timeout: 10000}).catch(() => {});
    pass('cheat game reports cheat_mode=true', await page.evaluate(() => window.GameUI.state && window.GameUI.state.cheat_mode === true));
    await page.waitForSelector('.cheat-peek', {timeout: 10000});
    const peeks = await page.locator('.cheat-peek').count();
    pass('every AI seat shows the "›" peek button (4 AI seats)', peeks === 4, 'count=' + peeks);
    pass('"›" is not shown on my own seat', await page.evaluate(() => !document.querySelector('.cheat-peek[data-peek-seat="' + window.GameUI.meId + '"]')));
    await page.locator('.cheat-peek').first().click();
    await page.waitForSelector('#thoughtsModal[open]', {timeout: 5000});
    const modalText = await page.locator('#thoughtsModal').innerText();
    pass('peek dialog opens with a 认知笔记 section', await page.locator('#thoughtsNotes').count() === 1 && /认知笔记/.test(modalText), modalText.slice(0, 80));
    // 本环境没有 API Key：全部是规则 AI，不写笔记，应显示"无笔记"提示而不是表格。
    pass('rule AI shows the 无笔记 hint', /无笔记/.test(await page.locator('#thoughtsNotes').innerText()));
    pass('rule AI shows no notes table', await page.locator('#thoughtsNotes .notes-table').count() === 0);
    await page.locator('#thoughtsModal [data-close]').click();
    pass('peek dialog closes', await page.locator('#thoughtsModal[open]').count() === 0);
  }});

  GROUPS.push({name: 'level', run: async () => {
    await gotoLobby();
    const options = await page.locator('#chatLevel option').evaluateAll(list => list.map(o => o.value));
    pass('lobby offers three chat levels', options.join() === 'quiet,normal,lively', options.join());
    await page.evaluate(() => { try { localStorage.removeItem('lobbyPrefs'); } catch (_) {} });
    await page.reload({waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#chatLevel');
    pass('lobby chat level defaults to 正常', await page.locator('#chatLevel').inputValue() === 'normal');
    await page.locator('#chatLevel').selectOption('lively');
    await startGame({level: 'lively'});
    await page.waitForFunction(() => window.GameUI.state && window.GameUI.state.chat_level, null, {timeout: 10000});
    pass('game starts at the level chosen in the lobby (lively)', await page.evaluate(() => window.GameUI.state.chat_level === 'lively'));
    await page.locator('#sbtn').click();
    await page.waitForSelector('#globalSettingsOverlay.show');
    pass('in-game settings show the chat level row', await page.locator('#gsChatSection').isVisible());
    pass('settings row shows the server-confirmed level', await page.locator('#gsChatLevel').inputValue() === 'lively');
    await page.locator('#gsChatLevel').selectOption('quiet');
    await page.locator('#gsSave').click();
    await page.waitForFunction(() => window.GameUI.state && window.GameUI.state.chat_level === 'quiet', null, {timeout: 10000});
    pass('update_settings reaches the server and the new level comes back in game state', true);
    await page.locator('#sbtn').click();
    await page.waitForSelector('#globalSettingsOverlay.show');
    pass('reopened settings display the new level (安静)', await page.locator('#gsChatLevel').inputValue() === 'quiet');
    await page.keyboard.press('Escape');
    const bad = await page.locator('.toast.bad').allInnerTexts();
    pass('no error toast after changing level', bad.length === 0, JSON.stringify(bad));
  }});

  // 正式选将：默认进对局页先出选将面板；点选 -> 确定 -> 进入第 1 回合；勾"自由选将"仍走 select_hero。
  GROUPS.push({name: 'draft', run: async () => {
    await gotoLobby();
    // 前面的组可能把"自由选将"勾选记进了本地偏好，这里清掉再看真正的默认值
    await page.evaluate(() => { try { localStorage.removeItem('lobbyPrefs'); } catch (_) {} });
    await page.reload({waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#freeDraft', {state: 'attached'});
    pass('lobby: 自由选将默认关闭', await page.locator('#freeDraft').isChecked() === false);
    await startGame({draft: 'standard'});
    await page.waitForSelector('#heroDraft .hd-card', {timeout: 30000});
    const panel = await page.evaluate(() => ({
      shown: !document.getElementById('heroDraft').hidden,
      cards: document.querySelectorAll('#heroDraft .hd-card').length,
      scrollH: document.documentElement.scrollHeight, vh: window.innerHeight,
      sheet: (() => { const r = document.querySelector('#heroDraft .hd-sheet').getBoundingClientRect(); return {l: r.left, r: r.right, t: r.top, b: r.bottom}; })(),
      vw: window.innerWidth
    }));
    pass('选将面板在对局页出现并有候选', panel.shown && (panel.cards === 5 || panel.cards === 7), JSON.stringify(panel));
    pass('面板整体在视口内且整页不滚动', panel.sheet.l >= 0 && panel.sheet.r <= panel.vw && panel.sheet.t >= 0 && panel.sheet.b <= panel.vh && panel.scrollH <= panel.vh + 1, JSON.stringify(panel));
    pass('没点选前确定按钮不可用', await page.locator('#hdOk').isDisabled());
    await page.locator('#heroDraft .hd-card').first().click();
    pass('点选后显示技能说明且确定可用', await page.locator('#heroDraft .hd-d-skill').count() >= 1 && await page.locator('#hdOk').isEnabled());
    await page.locator('#hdOk').click();
    await page.waitForSelector('#heroDraft', {state: 'hidden', timeout: 40000});
    await page.waitForFunction(() => window.GameUI && window.GameUI.players && window.GameUI.players.length === 5 && window.GameUI.players.every(p => p.hero_name && p.hero_name !== '选将中'), null, {timeout: 30000});
    pass('选完后面板收起，五名玩家都有武将', true);
    pass('回合开始（进入第 1 轮）', await page.waitForFunction(() => window.GameUI.state && window.GameUI.state.round >= 1, null, {timeout: 30000}).then(() => true).catch(() => false));
    // 勾"自由选将"：保持原来的 select_hero 流程
    await gotoLobby();
    await page.evaluate(() => { try { sessionStorage.removeItem('activeGame'); } catch (_) {} });
    await page.locator('#playerName').fill(PLAYER_NAME);
    await page.locator('.lobby-options summary').click();
    await page.locator('#freeDraft').setChecked(true);
    await page.locator('#startGameBtn').click();
    await page.waitForURL('**/select_hero.html', {timeout: 10000});
    pass('勾选自由选将仍进入 select_hero.html', true);
  }});

  GROUPS.push({name: 'skins', run: async () => {
    await gotoLobby();
    await page.goto(base + '/skins.html', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('.sk-hero');
    pass('gallery lists 27 heroes with no English id input', await page.locator('.sk-hero').count() === 27 && await page.locator('#skinHeroId').count() === 0);
    pass('gallery shows no error banner on open', !(await page.locator('#skError').isVisible()));
    await page.locator('#skSearch').fill('曹操');
    pass('search narrows the hero grid', await page.locator('.sk-hero').count() === 1);
    await page.locator('#skSearch').fill('');
    await page.locator('#skFaction button[data-faction="蜀"]').click();
    const shu = await page.locator('.sk-hero').count();
    pass('faction filter works', shu > 0 && shu < 27, String(shu));
    await page.locator('#skFaction button.all').click();
    await page.locator('.sk-hero[data-hero="caocao"]').click();
    await page.waitForSelector('#skTiles .sk-tile');
    pass('hero panel opens with default tile in use', await page.locator('#skTiles .sk-tile[data-kind="default"][aria-pressed="true"]').count() === 1);
    pass('panel lists noname candidates without typing any id', await page.locator('#skTiles .sk-tile[data-kind="noname"]').count() > 0);
    pass('custom import tile is the last tile', await page.locator('#skTiles .sk-tile-wrap').last().locator('#skImportTile').count() === 1);
    // 候选图：服务器连得上 GitHub 或已缓存才能选中；否则不强造
    await page.locator('#skTiles .sk-tile[data-kind="noname"]').first().click();
    const used = await page.waitForFunction(() => {
      const on = document.querySelector('#skTiles .sk-tile[data-kind="noname"][aria-pressed="true"]');
      const bad = document.getElementById('skPanelStatus').classList.contains('bad');
      return on ? 'on' : (bad ? 'bad' : false);
    }, null, {timeout: 20000}).then(h => h.jsonValue()).catch(() => 'timeout');
    if (used === 'on') pass('clicking a candidate marks it 使用中', await page.locator('.sk-badge').count() === 1);
    else skip('clicking a candidate marks it 使用中', '服务器当前拉不到 GitHub 且无缓存：' + (await page.locator('#skPanelStatus').innerText()).slice(0, 60));
    // 自定义导入（纯本地生成的 PNG，不依赖外网）
    const makePng = (w, h) => {
      const zlib = require('zlib');
      const table = new Int32Array(256).map((_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; return c; });
      const crc32 = buf => { let c = -1; for (const b of buf) c = table[(c ^ b) & 255] ^ (c >>> 8); return (c ^ -1) >>> 0; };
      const chunk = (type, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const body = Buffer.concat([Buffer.from(type), data]); const sum = Buffer.alloc(4); sum.writeUInt32BE(crc32(body)); return Buffer.concat([len, body, sum]); };
      const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
      const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(w * 3, 120)]);
      return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(Buffer.concat(Array(h).fill(row)))), chunk('IEND', Buffer.alloc(0))]);
    };
    await page.locator('#skFile').setInputFiles({name: 'check.png', mimeType: 'image/png', buffer: makePng(96, 128)});
    await page.waitForSelector('#skTiles .sk-tile[data-kind="upload"][aria-pressed="true"]', {timeout: 10000});
    pass('custom import becomes 使用中', true);
    await page.locator('#skFile').setInputFiles({name: 'tiny.png', mimeType: 'image/png', buffer: makePng(32, 32)});
    // 候选图拉不到时状态栏本来就是红字，所以要等到出现尺寸提示本身，而不是只看 bad 样式
    await page.waitForFunction(() => { const el = document.getElementById('skPanelStatus'); return el.classList.contains('bad') && el.textContent.includes('64'); }, null, {timeout: 5000}).catch(() => {});
    pass('too-small image is refused with a message', (await page.locator('#skPanelStatus').innerText()).includes('64'));
    await page.locator('#skResetBtn').click();
    await page.waitForSelector('#skTiles .sk-tile[data-kind="default"][aria-pressed="true"]');
    pass('restore default marks 默认原画 in use again', await page.locator('.sk-badge').count() === 1);
    // 清理：删掉本检查导入的图片，别污染档案
    page.once('dialog', d => d.accept());
    await page.locator('#skTiles .sk-del').first().click();
    await page.waitForFunction(() => document.querySelectorAll('#skTiles .sk-tile[data-kind="upload"]').length === 0, null, {timeout: 5000});
    pass('imported image can be deleted', true);
    await page.keyboard.press('Escape');
    pass('panel closes on Escape', await page.locator('#skSheet').isHidden());
  }});

  // ---- 执行 -----------------------------------------------------------------------------
  let failed = 0;
  for (const g of GROUPS) {
    if (wanted.length && !wanted.includes(g.name)) continue;
    curGroup = g.name;
    const errStart = errors.length;
    try {
      await g.run();
      const fresh = errors.slice(errStart);
      pass('no browser runtime errors in group', fresh.length === 0, fresh.join('; '));
    } catch (e) {
      failed++;
      results.push({group: g.name, name: e instanceof CheckFail ? e.message.split(' | ')[0] : 'unexpected error', status: 'fail', detail: String(e.message || e).split('\n')[0]});
      try { await page.screenshot({path: path.join(outDir, 'browser_check_fail_' + g.name + '.png')}); } catch (_) {}
    }
  }
  const summary = {};
  for (const r of results) {
    const s = summary[r.group] = summary[r.group] || {pass: 0, skipped: 0, fail: 0};
    s[r.status]++;
  }
  console.log(JSON.stringify({viewport: vw + 'x' + vh, profile: profileEnv ? 'seeded:' + profileEnv : 'fresh', summary, checks: results, page_errors: errors}, null, 2));
  await browser.close();
  process.exit(failed ? 1 : 0);
})().catch(error => { console.error(error); process.exit(1); });
