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
    const window = {};
    const source = fs.readFileSync(path.join(__dirname, '../../frontend/js/lobby.js'), 'utf8');
    const startup = "document.addEventListener('DOMContentLoaded', () => { window.lobby = new LobbyController(); });";
    assert.ok(source.includes(startup));
    vm.runInNewContext(source.replace(startup, 'window.LobbyController = LobbyController;'), {
        window, document: { getElementById: element },
        SGS: {
            esc: String, store: {}, toast() {},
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
        modes: [{id: '5人身份局', ai_count: 4}, {id: '8人身份局', ai_count: 7}],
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
    assert.equal(element('freeDraft').checked, true);
    assert.equal(element('freeDraft').disabled, true);
    assert.equal((element('guestRow').innerHTML.match(/规则 AI/g) || []).length, 7);
    assert.doesNotMatch(element('guestRow').innerHTML, /模型对弈/);
    lobby.selectedMode = '5人身份局';
    lobby.renderDraftOption(true);
    assert.equal(element('freeDraft').checked, false);
    assert.equal(element('freeDraft').disabled, false);
    console.log('LOBBY_ROSTER_OK');
})().catch(error => { console.error(error); process.exitCode = 1; });
