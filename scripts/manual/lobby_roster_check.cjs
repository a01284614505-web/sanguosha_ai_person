/* Run with node scripts/manual/lobby_roster_check.cjs (no browser or API keys). */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

(async () => {
    const byId = new Map();
    function element(id) {
        if (!byId.has(id)) byId.set(id, { dataset: {}, innerHTML: '', querySelectorAll: () => [] });
        return byId.get(id);
    }
    const calls = [];
    const window = { location: {} };
    const session = new Map(), local = new Map();
    let socket;
    class FakeWebSocket {
        constructor() { this.listeners = {}; socket = this; }
        addEventListener(event, callback) { this.listeners[event] = callback; }
        close() { Promise.resolve().then(() => this.listeners.close?.()); }
        message(data) { this.listeners.message({data: JSON.stringify(data)}); }
    }
    const source = fs.readFileSync(path.join(__dirname, '../../frontend/js/lobby.js'), 'utf8');
    const startup = "document.addEventListener('DOMContentLoaded', () => { window.lobby = new LobbyController(); });";
    assert.ok(source.includes(startup));
    vm.runInNewContext(source.replace(startup, 'window.LobbyController = LobbyController;'), {
        window, document: { getElementById: element },
        location: {protocol: 'http:', port: '8888', hostname: '127.0.0.1'},
        WebSocket: FakeWebSocket, setTimeout: () => 1, clearTimeout() {},
        SGS: {
            esc: String, store: {
                get: (key, fallback) => local.has(key) ? local.get(key) : fallback,
                set: (key, value) => local.set(key, value),
                sset: (key, value) => session.set(key, value),
            }, toast() {},
            async fetchJSON(url) {
                calls.push(url);
                if (url === '/api/providers') return {providers: []};
                return {success: true, players: Array.from({length: 7}, (_, i) => ({
                    id: 'ai_' + (i + 1), name: '牌友' + (i + 1), titles: {}
                }))};
            }
        }
    });
    const lobby = Object.create(window.LobbyController.prototype);
    Object.assign(lobby, {
        getProfileId: () => 'audit', setConnection() {},
        form: {elements: {provider: {}}},
        restoreAIConfigs() {
            this.aiConfigs = this.aiRoster.map(player => ({
                ...player, aiId: player.id, provider: 'openai', apiKey: 'fake'
            }));
        },
        assignments: ['ai_7', 'ai_3', 'ai_1', 'ai_2', 'ai_5', 'ai_6', 'ai_4'],
        modes: [{id: '5人身份局', ai_count: 4, identities_public: false, victory: 'identity'}, {id: '8人身份局', ai_count: 7, identities_public: false, victory: 'identity'}],
        selectedMode: '5人身份局', current: 6,
    });
    await lobby.loadProviders();
    assert.deepEqual(calls, ['/api/providers', '/api/ai-players?profile_id=audit&count=7']);
    lobby.renderTabs();
    assert.match(element('aiTabs').innerHTML, /aria-selected="true" data-tab="6">二号位 · 牌友7/);
    assert.match(element('syncTargets').innerHTML, /data-sync-to="2"> 三号位/);
    assert.doesNotMatch(element('aiTabs').innerHTML, /牌友4/);
    assert.match(element('guestRow').innerHTML, /模型对弈/);

    element('freeDraft').checked = false;
    lobby.selectedMode = '8人身份局';
    lobby.renderDraftOption(true);
    lobby.renderGuests();
    assert.equal(element('freeDraft').checked, false);
    assert.equal(element('freeDraft').disabled, false);
    assert.equal((element('guestRow').innerHTML.match(/模型对弈/g) || []).length, 7);
    assert.doesNotMatch(element('guestRow').innerHTML, /规则 AI/);
    Object.assign(lobby, {savePrefs() {}, dialog: {open: false}, pendingProfileSaves: [], prefs: {}});
    element('playerName').value = '测试牌友';
    element('chatLevel').value = 'normal';
    element('chatEnabled').checked = true;
    local.set('lobbyAIMigrated', true);
    for (const [index, a] of lobby.aiConfigs.entries()) {
        a.apiKey = 'fake-local-test-' + index;
        a.model = 'mock-' + index;
    }
    await lobby.startGame();
    let cfg = session.get('gameConfig');
    assert.equal(cfg.mode, '8人身份局');
    assert.equal(cfg.hero_draft, 'standard');
    assert.equal(window.location.href, 'game.html');
    assert.equal(cfg.ais.length, 7);
    assert.equal(cfg.ais[0].model, 'mock-6');
    assert.equal(cfg.ais[0].apiKey, 'fake-local-test-6');
    assert.equal(cfg.ais[6].apiKey, 'fake-local-test-3');
    assert.ok(local.get('gameConfig').ais.every(a => a.apiKey === ''));
    assert.equal(local.get('gameConfig').trustee_default.apiKey, '');
    element('freeDraft').checked = true;
    await lobby.startGame();
    assert.equal(session.get('gameConfig').hero_draft, 'free');
    assert.equal(window.location.href, 'select_hero.html');
    assert.equal(session.get('gameConfig').ais.length, 7);
    element('freeDraft').checked = false;
    lobby.selectedMode = '5人身份局';
    lobby.renderDraftOption(true);
    assert.equal(element('freeDraft').checked, false);
    assert.equal(element('freeDraft').disabled, false);

    // New local modes: capability gate, real seat order, keys, no forced free mode.
    lobby.modes.push({id:'斗地主', ai_count:2, player_count:3, identities_public:true, victory:'landlord'},
                     {id:'2v2', ai_count:3, player_count:4, identities_public:true, victory:'team_elimination'});
    lobby.modeRules = {};
    assert.equal(lobby.isModeOpen('2v2'), false);
    assert.equal(lobby.isModeOpen('斗地主'), false);
    lobby.modeRules = {'2v2': {standard_draft:true, rank_human_seats:[1,2,3,4], teams:[[1,4],[2,3]]},
                       '斗地主': {standard_draft:true}};
    assert.equal(lobby.isModeOpen('2v2'), true);
    assert.equal(lobby.isModeOpen('斗地主'), true);
    lobby.prefs = {draftByMode:{}, deckByMode:{}, rankHumanSeat:3};
    lobby.selectedMode='2v2';
    lobby.renderModeControls();
    lobby.renderDraftOption(true);
    lobby.renderGuests();
    assert.equal(element('rankSeatRow').hidden,false);
    assert.equal(element('rankHumanSeat').value,'3');
    assert.match(element('rankSeatNote').textContent,/三号入席.*二号是你的队友/);
    assert.equal(element('playMultiplayer').disabled,true);
    assert.equal(element('roomAddressRow').hidden,true);
    assert.equal(element('guestRow').dataset.aiCount,'3');
    assert.match(element('guestRow').innerHTML,/title="四号位">四/);
    assert.match(element('guestRow').innerHTML,/title="一号位">一/);
    assert.match(element('guestRow').innerHTML,/title="二号位">二/);
    assert.equal((element('guestRow').innerHTML.match(/guest-role ally/g)||[]).length,1);
    assert.equal((element('guestRow').innerHTML.match(/guest-role opponent/g)||[]).length,2);
    await lobby.startGame();
    cfg=session.get('gameConfig');
    assert.equal(cfg.mode,'2v2');assert.equal(cfg.rank_human_seat,3);assert.equal(cfg.hero_draft,'standard');assert.equal(cfg.ais.length,3);
    assert.equal(cfg.ais[0].apiKey,'fake-local-test-6');
    element('freeDraft').checked=true;await lobby.startGame();
    assert.equal(session.get('gameConfig').hero_draft,'free');assert.equal(window.location.href,'select_hero.html');
    lobby.selectedMode='斗地主';
    lobby.renderModeControls();lobby.renderDraftOption(true);lobby.renderGuests();
    assert.equal(element('rankSeatRow').hidden,true);
    assert.equal(element('guestRow').dataset.aiCount,'2');
    assert.equal(element('freeDraft').checked,false);
    assert.match(element('guestRow').innerHTML,/二号报名位/);
    await lobby.startGame();cfg=session.get('gameConfig');
    assert.equal(cfg.mode,'斗地主');assert.equal(cfg.ais.length,2);assert.equal(cfg.hero_draft,'standard');assert.equal(cfg.rank_human_seat,undefined);
    assert.equal(cfg.ais[0].apiKey,'fake-local-test-6');
    assert.ok(local.get('gameConfig').ais.every(a=>a.apiKey===''));
    assert.equal(local.get('gameConfig').trustee_default.apiKey,'');
    lobby.prefs.draftByMode['斗地主']=true;
    lobby.selectedMode='5人身份局';lobby.renderModeControls();lobby.renderDraftOption(true);lobby.renderGuests();
    assert.equal(element('playMultiplayer').disabled,false);assert.equal(element('guestRow').dataset.aiCount,'4');
    lobby.selectedMode='斗地主';lobby.renderDraftOption(true);assert.equal(element('freeDraft').checked,true);
    lobby.deckList=[{id:'standard'},{id:'extra'},{id:'combined'}];lobby.defaultDeckChoice='standard';lobby.serverDeckChoice='standard';
    lobby.updateDeckLabel=()=>{};
    lobby.renderDeckChoice();assert.equal(element('deckSelect').value,'combined');
    lobby.prefs.deckByMode['斗地主']='extra';lobby.renderDeckChoice();assert.equal(element('deckSelect').value,'extra');
    lobby.selectedMode='5人身份局';lobby.renderDeckChoice();assert.equal(element('deckSelect').value,'standard');

    // Mode probing intentionally closes the socket before the roster may be ready.
    let finishRoster;
    lobby.rosterReady = new Promise(resolve => { finishRoster = resolve; });
    lobby.renderModes = () => {};
    const start = element('playSingle'), note = element('singleModeStatus');
    lobby.loadModes();
    socket.message({type: 'server_info', modes: [{id: '5人身份局', ai_count: 4}]});
    await Promise.resolve();
    assert.equal(start.disabled, true);
    assert.equal(note.textContent, '本机游戏服务已连接。');
    finishRoster();
    await lobby.rosterReady;
    assert.equal(start.disabled, false);
    assert.equal(note.textContent, '本机游戏服务已连接。');

    lobby.loadModes();
    socket.message({type: 'server_info', modes: []});
    await Promise.resolve();
    assert.equal(start.disabled, true);
    assert.equal(note.textContent, '本机游戏服务未提供可用模式。');

    lobby.loadModes();
    socket.message(null);
    socket.message({type: "server_info", modes: {}});
    socket.close();
    await Promise.resolve();
    assert.equal(start.disabled, true);
    assert.match(note.textContent, /本机游戏服务不可用/);
    console.log('LOBBY_ROSTER_OK');
})().catch(error => { console.error(error); process.exitCode = 1; });
