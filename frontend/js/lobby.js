// 大厅：入席设置、四席 AI 配置、牌堆选择。纯 UI：配置的合法性由引擎 normalize_config 复核。
// 开局配置格式（free 交给 select_hero → game；standard 直接进 game）：
//   { mode, player_name, ais:[{name,provider,apiUrl,apiKey,model,temperature,thinking}],
//     hero_pool, hero_draft:'standard'|'free', deck_id, chat:{enabled,provider,model}, global_settings, custom_worldbook, identity_card? }
(function () {
    'use strict';
    const { esc, store, toast } = SGS;

    const SEAT_NAMES = ['二', '三', '四', '五', '六', '七', '八'];
    const DEFAULT_NAMES = ['诸葛村夫', '曹操的粉丝', '小乔我老婆', '酒馆常客', '长坂坡听书人', '江东来客', '洛阳棋友'];
    const DEFAULT_MODE = '5人身份局';
    // 已开放的模式（其余模式的模型 AI 提示词还没按模式改好，大厅里标"暂未开放"）
    const BASE_OPEN_MODES = new Set(['5人身份局', '8人身份局']);
    const NEW_MODES = new Set(['2v2','斗地主']);
    const CN_SEATS = ['一','二','三','四','五','六','七','八'];

    class LobbyController {
        // 大厅控制器：一个页面只有一个实例（window.lobby）。
        constructor() {
            this.providers = [];
            this.aiConfigs = [];
            this.aiRoster = DEFAULT_NAMES.map((name, i) => ({ id: 'ai_' + (i + 1), name, titles: { earned: [], equipped: null } }));
            this.assignments = this.aiRoster.map(p => p.id);
            this.pendingProfileSaves = [];
            this.modes = [];
            this.selectedMode = DEFAULT_MODE;
            this.modeRules = {};
            this.deckList = [];
            this.resumable = null;
            this.current = 0;
            this.prefs = Object.assign({ playerName: '', chatEnabled: true, aiSpectate: true, chatLevel: 'normal', rememberKeys: false, cheatMode: false, hideDeadIdentity: false }, store.get('lobbyPrefs', {}));
            this.prefs.draftByMode = Object.assign({}, this.prefs.draftByMode || {});
            this.prefs.deckByMode = Object.assign({}, this.prefs.deckByMode || {});
            this.selectedMode = typeof this.prefs.mode === 'string' ? this.prefs.mode : DEFAULT_MODE;
            this.dialog = document.getElementById('aiDialog');
            this.form = document.getElementById('aiForm');
            this.init();
        }

        // 绑定表单与按钮事件，并读取 Provider、牌堆和本机战绩。
        init() {
            const postDeathNotice = store.sget('postDeathNotice', '');
            if (postDeathNotice) {
                store.sset('postDeathNotice', null);
                toast(postDeathNotice, { ms: 6000 });
            }
            const name = document.getElementById('playerName');
            name.value = this.prefs.playerName || '';
            name.addEventListener('input', () => this.savePrefs());
            const chat = document.getElementById('chatEnabled');
            chat.checked = this.prefs.chatEnabled !== false;
            chat.addEventListener('change', () => this.savePrefs());
            const spectate = document.getElementById('aiSpectate');
            spectate.checked = this.prefs.aiSpectate !== false;
            spectate.addEventListener('change', () => this.savePrefs());
            const banter = document.getElementById('banterLevel');
            banter.value = ['off', 'normal', 'spicy'].includes(this.prefs.banterLevel) ? this.prefs.banterLevel : 'normal';
            banter.addEventListener('change', () => this.savePrefs());
            const level = document.getElementById('chatLevel');
            level.value = ['quiet', 'normal', 'lively'].includes(this.prefs.chatLevel) ? this.prefs.chatLevel : 'normal';
            level.addEventListener('change', () => this.savePrefs());
            ['cheatMode', 'hideDeadIdentity'].forEach(id => {
                const box = document.getElementById(id);
                box.checked = !!this.prefs[id];
                box.addEventListener('change', () => this.savePrefs());
            });
            document.getElementById('rememberKeys').checked = !!this.prefs.rememberKeys;
            document.getElementById('rankHumanSeat').addEventListener('change', () => {
                this.prefs.rankHumanSeat = this.rankSeat();
                store.set('lobbyPrefs', this.prefs);
                this.renderModeControls();
                this.renderGuests();
            });
            document.getElementById('freeDraft').addEventListener('change', e => {
                if (!e.target.disabled) {
                    this.prefs.draftByMode[this.selectedMode] = e.target.checked;
                    store.set('lobbyPrefs', this.prefs);
                }
                this.updateDraftNote();
                this.renderGuests();
            });

            document.getElementById('useIdentityCard').addEventListener('change', (e) => {
                document.getElementById('identitySelect').disabled = !e.target.checked;
                this.renderIdentityCard();
            });
            document.getElementById('identitySelect').addEventListener('change', () => this.renderIdentityCard());
            // 身份卡：点右侧身份印选择/取消；点卡面本身在已选时取消。
            document.getElementById('idCardChoices').addEventListener('click', (e) => {
                const b = e.target.closest('[data-identity]');
                if (b) this.pickIdentity(b.dataset.identity);
            });
            document.getElementById('idCardArt').addEventListener('click', () => {
                if (document.getElementById('useIdentityCard').checked) this.pickIdentity(null);
                else toast('点右边的身份印，本局就以该身份入席');
            });
            this.cardCount = 0;
            const modeDialog = document.getElementById('playModeDialog');
            document.getElementById('startGameBtn').addEventListener('click', () => modeDialog.showModal());
            document.getElementById('closePlayMode').addEventListener('click', () => modeDialog.close());
            document.getElementById('playSingle').addEventListener('click', () => { modeDialog.close(); this.startGame(); });
            document.getElementById('playMultiplayer').addEventListener('click', () => {
                if (this.selectedMode !== DEFAULT_MODE) return;
                const input = document.getElementById('roomServerAddress').value.trim();
                const error = document.getElementById('roomAddressError');
                try {
                    const url = new URL(input || location.origin);
                    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.pathname !== '/' || url.search || url.hash) throw new Error('invalid');
                    url.pathname = '/game.html';
                    url.search = '?room=1';
                    location.href = url.href;
                } catch (_) {
                    error.textContent = '请输入完整的服务器地址，例如 http://192.168.1.2:8888';
                    error.hidden = false;
                }
            });
            document.getElementById('resumeGameBtn').addEventListener('click', () => this.resumeGame());
            this.loadResumable();
            document.getElementById('openGlobalSettings').addEventListener('click', () => window.openGlobalSettings && window.openGlobalSettings());
            document.getElementById('deckSelect').addEventListener('change', (e) => {
                if (e.target.value) {
                    this.prefs.deckByMode[this.selectedMode] = e.target.value;
                    store.set('lobbyPrefs', this.prefs);
                    if (BASE_OPEN_MODES.has(this.selectedMode)) store.set('active_deck_choice', e.target.value);
                }
                this.updateDeckLabel();
            });

            this.dialog.querySelector('[data-close]').addEventListener('click', () => this.dialog.close());
            this.dialog.addEventListener('click', (e) => { if (e.target === this.dialog) this.dialog.close(); });
            this.form.addEventListener('submit', (e) => { e.preventDefault(); this.saveCurrent(); this.dialog.close(); toast('已保存'); });
            this.form.elements.provider.addEventListener('change', (e) => this.onProviderChange(e.target.value));
            const f = this.form.elements;
            this.modelPicker = SGS.attachModelPicker(f.model, () => ({
                provider: f.provider.value, api_url: f.apiUrl.value.trim(), api_key: f.apiKey.value.trim()
            }));
            this.connectionTest = ConnectionLibrary.attachTester(f.model, () => ({
                provider: f.provider.value, api_url: f.apiUrl.value.trim(),
                api_key: f.apiKey.value.trim(), model: f.model.value.trim()
            }));
            ConnectionLibrary.attach(f.apiKey, 'keys', () => f.provider.value);
            ConnectionLibrary.attach(f.apiUrl, 'urls', () => f.provider.value);
            ['provider', 'apiUrl', 'apiKey', 'model'].forEach(n => f[n].addEventListener('change', () => {
                if (n !== 'model' && this.modelPicker) this.modelPicker.reset();
                if (this.connectionTest) this.connectionTest.reset();
            }));
            document.getElementById('syncBtn').addEventListener('click', () => this.syncAPIConfig());

            this.loadUserData();
            this.rosterReady = this.loadProviders();
            this.loadDecks();
            this.loadModes();
        }

        // 模式能力只取当前 WebSocket 服务端的 server_info，不在客户端硬编码开放状态。
        loadModes() {
            const start = document.getElementById('playSingle');
            start.disabled = true;
            const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
            const httpPort = Number(location.port || (location.protocol === 'https:' ? 443 : 80));
            const wsPort = httpPort === 80 || httpPort === 443 ? 8889 : httpPort + 1;
            const socket = new WebSocket(`${scheme}://${location.hostname || '127.0.0.1'}:${wsPort}`);
            let receivedServerInfo = false;
            const timeout = setTimeout(() => socket.close(), 4000);
            socket.addEventListener('open', () => socket.send(JSON.stringify({type: 'server_info'})), {once: true});
            socket.addEventListener('message', event => {
                let data;
                try { data = JSON.parse(event.data); } catch (_) { return; }
                if (receivedServerInfo || data?.type !== 'server_info' || !Array.isArray(data.modes)) return;
                receivedServerInfo = true;
                clearTimeout(timeout);
                socket.close();
                this.modeRules = data.mode_rules && typeof data.mode_rules === 'object' ? data.mode_rules : {};
                const supported = new Set(Array.isArray(data.supported_modes) ? data.supported_modes : data.modes.map(mode => mode && mode.id));
                this.modes = data.modes.filter(mode => mode && supported.has(mode.id) && typeof mode.id === 'string' &&
                    Number.isInteger(mode.ai_count) && mode.ai_count >= 1 && mode.ai_count <= SEAT_NAMES.length);
                if (!this.modes.length) {
                    document.getElementById('singleModeStatus').textContent = '本机游戏服务未提供可用模式。';
                    return;
                }
                document.getElementById('singleModeStatus').textContent = '本机游戏服务已连接。';
                if (!this.modes.some(mode => mode.id === this.selectedMode) || !this.isModeOpen(this.selectedMode)) {
                    const firstOpen = this.modes.find(mode => this.isModeOpen(mode.id));
                    this.selectedMode = (firstOpen || this.modes[0]).id;
                }
                this.rosterReady.then(() => {
                    this.renderModes();
                    this.renderGuests();
                    start.disabled = !this.isModeOpen(this.selectedMode);
                });
            });
            socket.addEventListener('close', () => {
                if (!receivedServerInfo) document.getElementById('singleModeStatus').textContent = '本机游戏服务不可用；仍可连接自建联机服务器。';
            }, {once: true});
            socket.addEventListener('error', () => {
                if (receivedServerInfo) return;
                clearTimeout(timeout); socket.close();
                document.getElementById('connText').textContent = '无法读取游戏模式，请检查游戏服务';
            }, {once: true});
        }

        ensureAIRosterCapacity(count) {
            const oldLength = this.aiRoster.length;
            for (let i = oldLength; i < count; i++) {
                this.aiRoster.push({id: 'ai_' + (i + 1), name: DEFAULT_NAMES[i] || ('AI' + (i + 1)),
                    titles: {earned: [], equipped: null}, localOnly: true});
            }
            for (let i = this.aiConfigs.length; i < count; i++) this.aiConfigs.push(this.defaultAI(i));
            if (!Array.isArray(this.assignments)) this.assignments = [];
            for (const profile of this.aiRoster) {
                if (this.assignments.length >= count) break;
                if (!this.assignments.includes(profile.id)) this.assignments.push(profile.id);
            }
        }

        /**
         * 继续上一局：问服务器当前档案有没有能接回的对局（进行中、托管代打中、暂停中，或服务器重启后可从存档恢复的）。
         * 有就在"开始游戏"下面亮出绿色按钮。接口由批次 4 提供；旧服务器没有这个接口时按钮保持隐藏。
         */
        loadResumable() {
            const btn = document.getElementById('resumeGameBtn');
            const note = document.getElementById('resumeGameNote');
            let profileId = '';
            try { profileId = this.getProfileId(); } catch (_) { return; }
            if (!profileId) return;
            SGS.fetchJSON('/api/active_games?profile_id=' + encodeURIComponent(profileId)).then(data => {
                const games = data && data.success && Array.isArray(data.games) ? data.games : [];
                const game = games[0];
                if (!game || !game.game_id) { btn.hidden = true; this.resumable = null; return; }
                this.resumable = Object.assign({ profile_id: profileId }, game);
                const bits = [];
                if (game.round) bits.push('第 ' + game.round + ' 轮');
                if (game.paused) bits.push('暂停中');
                else if (game.trustee) bits.push('托管代打中');
                else if (game.recoverable_only) bits.push('从存档恢复');
                if (game.human_alive === false) bits.push('你已阵亡');
                note.textContent = bits.length ? ' · ' + bits.join(' · ') : '';
                btn.hidden = false;
                // 托管代打中的局会在后台继续；暂停中或无人观看的局，开新局时服务器会把它结束（记为中断），提前说一声
                const warn = document.getElementById('resumeWarn');
                if (warn) {
                    warn.hidden = !!game.trustee || game.human_alive === false;
                    warn.textContent = game.paused ? '开新局会结束暂停中的上一局（记为中断）' : '开新局会结束上一局（记为中断）';
                }
            }).catch(() => { btn.hidden = true; });
        }

        resumeGame() {
            const g = this.resumable;
            if (!g) return;
            store.sset('activeGame', { game_id: g.game_id, profile_id: g.profile_id });
            window.location.href = 'game.html';
        }

        activeMode() { return this.modes.find(mode => mode.id === this.selectedMode) || null; }

        // 5/8 与老版本兼容；新玩法必须由当前运行中的后端声明完整模式能力。
        modeRule(id = this.selectedMode) { return this.modeRules?.[id] || {}; }
        isModeOpen(id) { return BASE_OPEN_MODES.has(id) || (NEW_MODES.has(id) && this.modeRule(id).standard_draft === true); }
        isIdentityMode() { const mode = this.activeMode(); return mode ? mode.identities_public === false && mode.victory === 'identity' : BASE_OPEN_MODES.has(this.selectedMode); }
        rankSeats() {
            const seats = this.modeRule('2v2').rank_human_seats;
            return Array.isArray(seats) && seats.some(n => Number.isInteger(n) && n >= 1 && n <= 4)
                ? [...new Set(seats.filter(n => Number.isInteger(n) && n >= 1 && n <= 4))] : [1,2,3,4];
        }
        rankSeat() {
            const allowed = this.rankSeats();
            const n = Number(document.getElementById('rankHumanSeat')?.value || this.prefs?.rankHumanSeat || 1);
            return allowed.includes(n) ? n : allowed[0];
        }
        rankTeams() {
            const teams = this.modeRule('2v2').teams;
            return Array.isArray(teams) && teams.length === 2 && teams.every(t => Array.isArray(t) && t.length === 2) &&
                teams.flat().slice().sort((a,b) => a-b).join(',') === '1,2,3,4' ? teams : [[1,4],[2,3]];
        }
        actualAISeat(index) { return ((this.rankSeat() + index) % 4) + 1; }
        seatName(index) { return this.selectedMode === '2v2' ? CN_SEATS[this.actualAISeat(index)-1] : SEAT_NAMES[index]; }
        slotLabel(index) {
            const bidding = this.selectedMode === '斗地主' && this.supportsHeroDraft() && !document.getElementById('freeDraft').checked;
            return this.seatName(index) + (bidding ? '号报名位' : '号位');
        }
        renderModeControls() {
            const rank = this.selectedMode === '2v2' && this.isModeOpen('2v2');
            document.getElementById('rankSeatRow').hidden = !rank;
            if (rank) {
                const select = document.getElementById('rankHumanSeat');
                const allowed = this.rankSeats();
                let seat = Number(this.prefs?.rankHumanSeat || 1);
                if (!allowed.includes(seat)) seat = allowed[0];
                select.innerHTML = allowed.map(n => '<option value="' + n + '">' + CN_SEATS[n-1] + '号位</option>').join('');
                select.value = String(seat);
                const team = this.rankTeams().find(t => t.includes(seat)) || [];
                document.getElementById('rankSeatNote').textContent = CN_SEATS[seat-1] + '号入席 · ' + (team.includes(1) ? 'A队' : 'B队') + '，' + CN_SEATS[team.find(n=>n!==seat)-1] + '号是你的队友。';
            }
            const multiplayer = this.selectedMode === DEFAULT_MODE;
            document.getElementById('playMultiplayer').disabled = !multiplayer;
            document.getElementById('multiplayerHint').hidden = multiplayer;
            document.getElementById('roomAddressRow').hidden = !multiplayer;
            document.getElementById('roomAddressNote').hidden = !multiplayer;
            document.getElementById('roomAddressError').hidden = true;
        }

        renderModes() {
            const box = document.getElementById('modeCards');
            const descriptions = {
                '5人身份局': '你和四个 AI 打一局。主公开局亮身份，其他人是谁，要看他们怎么打。',
                '8人身份局': '八人身份局：一主、二忠、四反、一内。七位 AI 牌友可各自使用规则或模型，也可席间聊天。',
                '2v2': '本地欢乐排位 · 1、4号对阵2、3号，队友手牌互见。1号首回合少摸1张，4号起手多1张。',
                '斗地主': '一人地主对两名农民，正式局先抢地主。地主体力+1，跋扈、飞扬强化回合，农民队友阵亡可获补偿。'
            };
            box.replaceChildren();
            this.modes.forEach(mode => {
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'frame locked-mode mode-choice' + (mode.id === this.selectedMode ? ' selected' : '');
                button.setAttribute('aria-pressed', String(mode.id === this.selectedMode));
                button.dataset.mode = mode.id;
                const title = document.createElement('span');
                title.className = 'brush';
                title.textContent = mode.id === "2v2" ? "2v2 排位" : mode.id;
                const note = document.createElement('small');
                note.textContent = (mode.player_count || mode.ai_count + 1) + ' 人 · ' + mode.ai_count + ' 个 AI';
                const desc = document.createElement('small');
                desc.textContent = descriptions[mode.id] || (mode.identities_public ? '公开队伍对抗。' : '身份信息按服务端规则处理。');
                button.append(title, note, desc);
                // 暂未开放（用户 10-23 定）：2v2、斗地主的规则引擎有了，但模型 AI 的提示词还是按 5 人身份局写的，
                // 用模型 AI 打会拿到错误的胜负说明。先标"暂未开放"，点了只提示，不能选中开局。
                const open = this.isModeOpen(mode.id);
                if (!open) {
                    button.classList.add('mode-closed');
                    button.setAttribute('aria-disabled', 'true');
                    const tag = document.createElement('em');
                    tag.className = 'mode-closed-tag';
                    tag.textContent = '暂未开放';
                    button.append(tag);
                }
                button.addEventListener('click', () => {
                    if (!open) { SGS.toast('当前游戏服务尚未提供「' + mode.id + '」完整规则，请更新服务后重试。'); return; }
                    this.selectedMode = mode.id;
                    this.prefs.mode = mode.id;
                    store.set('lobbyPrefs', this.prefs);
                    this.renderModes();
                    this.renderGuests();
                });
                box.appendChild(button);
            });
            const mode = this.activeMode();
            if (mode) {
                document.getElementById('modeName').textContent = mode.id === '2v2' ? '欢乐排位' : mode.id;
                document.getElementById('modeDescription').textContent = descriptions[mode.id] ||
                    `${mode.player_count} 人入席，身份与队伍信息按服务端规则显示。`;
                const identityMode = mode.identities_public === false && mode.victory === 'identity';
                const lineup = document.getElementById('identityLineup');
                lineup.hidden = !identityMode && mode.identities_public !== true;
                lineup.setAttribute('aria-label', mode.identities_public ? '公开队伍组成' : '身份构成');
                lineup.replaceChildren();
                const pool = Array.isArray(mode.identity_pool) ? mode.identity_pool : [];
                pool.forEach(identity => {
                    const badge = document.createElement('span');
                    const info = SGS.IDENTITY[identity];
                    badge.className = 'seal ' + (info ? 'id-' + identity : 'id-unknown');
                    badge.textContent = info ? info.short : '?';
                    badge.title = info ? info.name : identity;
                    lineup.appendChild(badge);
                });
                const summary = document.createElement('small');
                summary.textContent = (mode.player_count || mode.ai_count+1) + '人 · ' + (identityMode ? '身份暗置' : '阵营公开');
                lineup.appendChild(summary);
                document.getElementById('identityCardSection').hidden = !identityMode || this.cardCount < 1;
                this.renderDraftOption(this.supportsHeroDraft());
                const hideRow = document.getElementById('hideDeadIdentity').closest('label');
                if (hideRow) hideRow.hidden = !identityMode;
                this.renderModeControls();
                this.renderDeckChoice();
                if (!identityMode) {
                    document.getElementById('useIdentityCard').checked = false;
                    document.getElementById('identitySelect').disabled = true;
                }
                this.renderIdentityCard();
            }
        }

        // 选将方式：有主公的身份局默认走正式选将（身份分完后再选），勾选"自由选将"才进入选将页任选武将。
        // 2v2、斗地主身份固定且公开，没有主公先选的环节，只有自由选将。
        supportsHeroDraft() {
            const mode = this.activeMode();
            return !mode || (mode.identities_public === false && mode.victory === 'identity') ||
                (NEW_MODES.has(mode.id) && this.modeRule(mode.id).standard_draft === true);
        }

        renderDraftOption(supported) {
            const box = document.getElementById('freeDraft');
            if (!box) return;
            if (this.renderedDraftMode !== this.selectedMode) {
                box.checked = this.prefs?.draftByMode?.[this.selectedMode] === true;
                this.renderedDraftMode = this.selectedMode;
            }
            box.disabled = !supported;
            if (!supported) box.checked = true;
            this.updateDraftNote();
        }

        updateDraftNote() {
            const note = document.getElementById('freeDraftNote');
            const box = document.getElementById('freeDraft');
            if (box.disabled) { note.textContent = '当前服务仅支持自由选将'; return; }
            if (this.selectedMode === '斗地主') note.textContent = box.checked
                ? '自由选将：你固定为地主，跳过叫分。仅作练习。'
                : '正式：发将、叫分抢地主，再选将；地主额外获得两名候选。';
            else if (this.selectedMode === '2v2') note.textContent = box.checked
                ? '自由选将：任选武将练习，不计入本地排位。'
                : '正式：按座次同队选将，计入本地排位。';
            else if (this.selectedMode === '8人身份局') note.textContent = '正式：主公先选，其余七席各获独立候选；勾选后可自由选将。';
            else note.textContent = '勾选后开局前任选武将；默认正式选将。';
        }

        // 保存“称呼 / 席间聊天 / 记住 Key”等偏好到 localStorage['lobbyPrefs']。
        savePrefs() {
            this.prefs.playerName = document.getElementById('playerName').value.trim();
            this.prefs.chatEnabled = document.getElementById('chatEnabled').checked;
            this.prefs.aiSpectate = document.getElementById('aiSpectate').checked;
            this.prefs.banterLevel = document.getElementById('banterLevel').value;
            this.prefs.chatLevel = document.getElementById('chatLevel').value;
            this.prefs.cheatMode = document.getElementById('cheatMode').checked;
            this.prefs.hideDeadIdentity = document.getElementById('hideDeadIdentity').checked;
            this.prefs.rememberKeys = document.getElementById('rememberKeys').checked;
            this.prefs.mode = this.selectedMode;
            this.prefs.draftByMode = this.prefs.draftByMode || {};
            if (!document.getElementById('freeDraft').disabled) this.prefs.draftByMode[this.selectedMode] = document.getElementById('freeDraft').checked;
            if (this.selectedMode === '2v2') this.prefs.rankHumanSeat = this.rankSeat();
            store.set('lobbyPrefs', this.prefs);
        }

        // Provider 清单以服务端 /api/providers 为准（来源 protocol.py）；拉取失败时回退到生成的 Protocol.PROVIDERS。
        loadProviders() {
            const apply = (list, online) => {
                this.providers = (list && list.length) ? list : (window.Protocol ? Protocol.PROVIDERS : []);
                this.setConnection(online);
                this.form.elements.provider.innerHTML = this.providers.map(p => '<option value="' + esc(p.value) + '">' + esc(p.name) + '</option>').join('');
                this.restoreAIConfigs();
                this.renderGuests();
            };
            const profileId = this.getProfileId();
            return Promise.allSettled([SGS.fetchJSON('/api/providers'),
                SGS.fetchJSON('/api/ai-players?profile_id=' + encodeURIComponent(profileId) + '&count=' + SEAT_NAMES.length)]).then(results => {
                const providers = results[0].status === 'fulfilled' ? results[0].value : null;
                const roster = results[1].status === 'fulfilled' ? results[1].value : null;
                if (roster && roster.success && Array.isArray(roster.players) && roster.players.length === SEAT_NAMES.length) this.aiRoster = roster.players;
                else this.aiRoster.forEach(player => { player.localOnly = true; });
                apply(providers && providers.providers, !!providers);
            });
        }

        // 开始按钮下方的小绿点：能读到 /api/providers 就算服务已就绪。
        setConnection(ok) {
            document.getElementById('connDot').className = 'conn-dot ' + (ok ? 'ok' : 'bad');
            document.getElementById('connText').textContent = ok ? '游戏服务已就绪' : '连不上游戏服务，请先运行 game_server.py';
        }

        // 牌堆下拉框：选项来自服务器 /api/decks；优先恢复上次在大厅的选择，其次是设置页保存的默认牌堆。
        loadDecks() {
            const select = document.getElementById('deckSelect');
            SGS.fetchJSON('/api/decks').then(data => {
                if (!data.success || !Array.isArray(data.decks)) throw new Error('bad');
                this.deckList = data.decks;
                this.defaultDeckChoice = store.get('active_deck_choice', null) || localStorage.getItem('active_deck') || data.active_deck;
                this.serverDeckChoice = data.active_deck;
                select.innerHTML = data.decks.map(d => '<option value="' + esc(d.id) + '">' + esc(d.name) + '（' + d.cards_count + ' 张）</option>').join('');
                this.renderDeckChoice();
            }).catch(() => {
                select.innerHTML = '<option value="">服务器默认</option>';
                this.updateDeckLabel();
            });
        }

        renderDeckChoice() {
            if (!this.deckList?.length) return;
            const select = document.getElementById('deckSelect');
            const saved = this.prefs?.deckByMode?.[this.selectedMode];
            const preferred = NEW_MODES.has(this.selectedMode) ? 'combined' : this.defaultDeckChoice;
            const found = [saved, preferred, this.serverDeckChoice, this.deckList[0].id].find(id => this.deckList.some(d => d.id === id));
            if (found) select.value = found;
            this.updateDeckLabel();
        }

        // 把当前牌堆名同步到左侧牌匾上的“牌堆 xxx”。
        updateDeckLabel() {
            const select = document.getElementById('deckSelect');
            const opt = select.options[select.selectedIndex];
            document.getElementById('deckLabel').textContent = opt ? opt.textContent : '服务器默认';
        }

        // 第 i 席的默认配置：优先用全局设置里的默认提供方/模型，否则按提供方列表轮流分配。
        defaultAI(i) {
            const globalSettings = window.getGlobalSettings ? getGlobalSettings() : {};
            const preferred = this.providers.find(p => p.value === globalSettings.default_provider);
            const defaultProvider = preferred || this.providers[i % this.providers.length] || { value: 'deepseek', default_url: '', default_model: 'deepseek-chat' };
            return {
                name: DEFAULT_NAMES[i] || ('AI' + (i + 1)),
                provider: defaultProvider.value,
                apiUrl: defaultProvider.default_url,
                apiKey: '',
                model: globalSettings.default_model || defaultProvider.default_model,
                temperature: globalSettings.default_temperature ?? 0.8,
                thinking: false
            };
        }

        // 恢复四席配置：localStorage 里的配置（不含 Key）+ 本标签页 sessionStorage 里的 Key。
        restoreAIConfigs() {
            const saved = store.get('lobbyAIs', []);
            const sessionKeys = store.sget('lobbyKeys', []);
            const profileSaved = store.get('lobbyAIProfiles', {});
            const migrateLegacy = !store.get('lobbyAIMigrated', false) && Array.isArray(saved);
            const migrations = [];
            const required = Math.max(4, this.modes.reduce((n, mode) => Math.max(n, mode.ai_count), 0));
            this.ensureAIRosterCapacity(required);
            this.assignments = store.get('lobbyAISeats', this.aiRoster.map(p => p.id));
            this.assignments = Array.isArray(this.assignments) ? [...new Set(this.assignments.filter(id => this.aiRoster.some(p => p.id === id)))] : [];
            for (const p of this.aiRoster) if (!this.assignments.includes(p.id)) this.assignments.push(p.id);
            this.aiConfigs = this.aiRoster.map((profile, i) => {
                const base = this.defaultAI(i);
                const old = (profileSaved && profileSaved[profile.id]) || (Array.isArray(saved) && saved[i]) || {};
                const merged = Object.assign(base, old);
                if (!merged.apiKey && (sessionKeys[profile.id] || (Array.isArray(sessionKeys) && sessionKeys[i]))) merged.apiKey = sessionKeys[profile.id] || sessionKeys[i];
                if (!this.providers.some(p => p.value === merged.provider)) merged.provider = base.provider;
                if (migrateLegacy && old.name) {
                    profile.name = String(old.name).slice(0, 16);
                    const migration = profile.localOnly ? Promise.resolve(true) : SGS.fetchJSON('/api/ai-players/update', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile_id: this.getProfileId(), ai_id: profile.id, name: profile.name }) }).then(() => true).catch(() => false);
                    migrations.push(migration);
                    this.pendingProfileSaves.push(migration);
                }
                merged.name = profile.name || base.name;
                merged.aiId = profile.id;
                merged.title = (profile.titles && profile.titles.equipped) || null;
                return merged;
            });
            if (migrateLegacy) Promise.all(migrations).then(results => store.set('lobbyAIMigrated', results.every(Boolean)));
        }

        // 保存四席配置。Key 默认只放 sessionStorage（关掉标签页即清除）；勾选“记住 Key”才写进 localStorage。
        persistAIConfigs() {
            const remember = !!this.prefs.rememberKeys;
            const profiles = {};
            const keys = {};
            this.aiConfigs.forEach(a => {
                profiles[a.aiId] = Object.assign({}, a, { apiKey: remember ? a.apiKey : '' });
                keys[a.aiId] = a.apiKey || '';
            });
            store.set('lobbyAIProfiles', profiles);
            store.sset('lobbyKeys', keys);
            store.set('lobbyAISeats', this.assignments);
            // 兼容选将页和旧配置恢复逻辑。
            store.set('lobbyAIs', this.assignments.map(id => Object.assign({}, this.aiConfigs.find(a => a.aiId === id), { apiKey: '' })));
        }

        // 渲染“座上宾”四张卡片：显示称呼、提供方/模型，以及是“模型对弈”还是“规则 AI”。
        renderGuests() {
            const row = document.getElementById('guestRow');
            const active = this.activeMode();
            const aiCount = active ? active.ai_count : 4;
            this.ensureAIRosterCapacity(aiCount);
            row.dataset.aiCount = String(aiCount);
            row.innerHTML = this.assignments.slice(0, aiCount).map((aiId, i) => {
                const a = this.aiConfigs.find(item => item.aiId === aiId) || this.aiConfigs[i];
                const provider = this.providers.find(p => p.value === a.provider);
                const hasKey = !!(a.apiKey && a.apiKey.trim());
                const rankTeam = this.selectedMode === '2v2' ? this.rankTeams().find(t => t.includes(this.actualAISeat(i))) : null;
                const friendly = !!rankTeam?.includes(this.rankSeat());
                const role = rankTeam ? '<span class="guest-role ' + (friendly ? 'ally' : 'opponent') + '">' + (friendly ? '队友' : '对手') + '</span>' : '';
                return '<div class="frame guest"><select class="ai-player-select" data-seat="' + i + '" aria-label="选择' + this.slotLabel(i) + ' AI 选手">' + this.aiRoster.map(player => '<option value="' + esc(player.id) + '"' + (player.id === aiId ? ' selected' : '') + '>' + esc(player.name) + '</option>').join('') + '</select><button type="button" class="guest-config" data-ai="' + i + '" aria-label="配置' + esc(a.name) + '">' +
                '<span class="seat-no" title="' + esc(this.slotLabel(i)) + '">' + this.seatName(i) + '</span>' +
                    '<span><strong>' + esc(a.name) + '</strong>' + role +
                    '<small>' + esc(provider ? provider.name : a.provider) + ' · ' + esc(a.model || '默认模型') + '</small>' +
                    '<span class="brain' + (hasKey ? ' model' : '') + '"><i></i>' + (hasKey ? '模型对弈' : '规则 AI') + '</span>' + (a.title ? '<span class="title-badge title-' + esc(a.title.tier || '普通') + '">' + esc(a.title.name) + '</span>' : '') + '</span>' +
                    '<span class="edit">配置</span></button></div>';
            }).join('');
            row.querySelectorAll('.ai-player-select').forEach(select => select.addEventListener('change', () => {
                const seat = Number(select.dataset.seat);
                const displacedSeat = this.assignments.findIndex((value, index) => value === select.value && index !== seat);
                if (displacedSeat >= 0) this.assignments[displacedSeat] = this.assignments[seat];
                this.assignments[seat] = select.value;
                this.persistAIConfigs();
                this.renderGuests();
            }));
            row.querySelectorAll('.guest-config').forEach(btn => btn.addEventListener('click', () => this.openDialog(Number(btn.dataset.ai))));
        }

        // 打开某一席的配置弹窗。
        openDialog(index) {
            this.currentSeat = index;
            this.current = Math.max(0, this.aiConfigs.findIndex(a => a.aiId === this.assignments[index]));
            this.renderTabs();
            this.fillForm();
            if (!this.dialog.open) this.dialog.showModal();
        }

        // 弹窗顶部的席位标签，以及“同步给”勾选框（不包括当前席）。
        renderTabs() {
            const tabs = document.getElementById('aiTabs');
            const seats = this.activeConfigIndices();
            tabs.innerHTML = seats.map((index, seat) =>
                '<button type="button" role="tab" aria-selected="' + (index === this.current) + '" data-tab="' + index + '">' + this.slotLabel(seat) + ' · ' + esc(this.aiConfigs[index].name) + '</button>').join('');
            tabs.querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
                this.saveCurrent();
                this.current = Number(b.dataset.tab);
                this.renderTabs();
                this.fillForm();
            }));
            const targets = document.getElementById('syncTargets');
            targets.innerHTML = seats.map((index, seat) => index === this.current ? '' :
                '<label class="check"><input type="checkbox" data-sync-to="' + index + '"> ' + this.slotLabel(seat) + '</label>').join('');
        }

        activeConfigIndices() {
            const count = this.activeMode()?.ai_count ?? 4;
            return this.assignments.slice(0, count)
                .map(id => this.aiConfigs.findIndex(a => a.aiId === id));
        }

        // 把当前席的配置填进表单。
        fillForm() {
            if (this.modelPicker) this.modelPicker.reset();
            if (this.connectionTest) this.connectionTest.reset();
            const a = this.aiConfigs[this.current];
            const f = this.form.elements;
            SGS.fillPersona(this.form, a);
            f.name.value = a.name;
            f.provider.value = a.provider;
            f.apiUrl.value = a.apiUrl || '';
            f.apiKey.value = a.apiKey || '';
            f.model.value = a.model || '';
            f.temperature.value = a.temperature ?? 0.8;
            f.thinking.checked = !!a.thinking;
        }

        // 从表单读回当前席的配置（温度限制在 0~2），保存并刷新卡片。
        saveCurrent() {
            const f = this.form.elements;
            const t = parseFloat(f.temperature.value);
            this.aiConfigs[this.current] = {
                name: f.name.value.trim() || DEFAULT_NAMES[this.current],
                provider: f.provider.value,
                apiUrl: f.apiUrl.value.trim(),
                apiKey: f.apiKey.value.trim(),
                model: f.model.value.trim(),
                persona: f.persona.value,
                persona_text: f.persona_text.value.trim(),
                temperature: Number.isFinite(t) ? Math.max(0, Math.min(2, t)) : 0.8,
                thinking: f.thinking.checked,
                aiId: this.aiConfigs[this.current].aiId,
                title: this.aiConfigs[this.current].title
            };
            const profile = this.aiRoster.find(p => p.id === this.aiConfigs[this.current].aiId);
            if (profile && profile.name !== this.aiConfigs[this.current].name && !profile.localOnly) {
                profile.name = this.aiConfigs[this.current].name;
                const pendingSave = SGS.fetchJSON('/api/ai-players/update', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile_id: this.getProfileId(), ai_id: profile.id, name: profile.name }) })
                    .then(() => true)
                    .catch(() => { store.set('lobbyAIMigrated', false); toast('名称已保存在本机，服务端档案暂不可用', { bad: true }); return false; });
                this.pendingProfileSaves.push(pendingSave);
            }
            this.savePrefs();
            this.persistAIConfigs();
            this.renderGuests();
        }

        // 切换提供方时，自动填入该提供方的默认 API 地址与模型名。
        onProviderChange(providerValue) {
            const provider = this.providers.find(p => p.value === providerValue);
            if (!provider) return;
            this.form.elements.apiUrl.value = provider.default_url;
            this.form.elements.model.value = provider.default_model;
        }

        // 把当前席的连接配置（提供方 / 地址 / Key / 模型）复制给勾选的其他席。
        syncAPIConfig() {
            this.saveCurrent();
            const source = this.aiConfigs[this.current];
            const targets = Array.from(document.querySelectorAll('[data-sync-to]:checked')).map(el => Number(el.dataset.syncTo));
            if (!targets.length) { toast('先勾选要同步的座位', { bad: true }); return; }
            targets.forEach(i => {
                Object.assign(this.aiConfigs[i], { provider: source.provider, apiUrl: source.apiUrl, apiKey: source.apiKey, model: source.model });
            });
            this.persistAIConfigs();
            this.renderGuests();
            this.renderTabs();
            const seats = this.activeConfigIndices();
            toast('已同步给 ' + targets.map(i => this.slotLabel(seats.indexOf(i))).join('、'));
        }

        // 整理成服务器 normalize_config 认识的格式（apiUrl / apiKey 会在引擎侧规范化）。
        collectAIConfigs() {
            const active = this.activeMode();
            const aiCount = active ? active.ai_count : 4;
            return this.assignments.slice(0, aiCount).map(aiId => {
                const a = this.aiConfigs.find(item => item.aiId === aiId) || {};
                return {
                name: a.name,
                ai_id: aiId,
                title: a.title || null,
                provider: a.provider,
                apiUrl: a.apiUrl,
                apiKey: a.apiKey,
                model: a.model,
                persona: a.persona || 'auto',
                persona_text: a.persona === 'custom' ? a.persona_text : '',
                temperature: a.temperature,
                thinking: !!a.thinking
            };
            });
        }

        // 组装开局配置：正式选将直接进对局，自由选将进入选将页。带 Key 的完整配置只写 sessionStorage；localStorage 里的副本去掉 Key。
        async startGame() {
            if (!this.activeMode() || !this.isModeOpen(this.selectedMode)) { toast('请选择当前服务支持的玩法', {bad:true}); return; }
            this.savePrefs();
            if (this.dialog.open) this.saveCurrent();
            if (!store.get('lobbyAIMigrated', false)) this.restoreAIConfigs();
            const pending = this.pendingProfileSaves.splice(0);
            if (pending.length && (await Promise.all(pending)).some(ok => !ok)) {
                toast('AI 名称未能保存到档案，请检查连接后重试', { bad: true });
                return;
            }
            const ais = this.collectAIConfigs();
            const deckId = document.getElementById('deckSelect').value;
            const first = this.providers.find(p => p.value === (ais[0] && ais[0].provider));
            const config = {
                mode: this.selectedMode,
                player_name: document.getElementById('playerName').value.trim() || '无名客',
                ais: ais,
                hero_pool: document.getElementById('heroPool').value,
                chat: {
                    enabled: document.getElementById('chatEnabled').checked,
                    provider: first ? first.value : 'deepseek',
                    model: (ais[0] && ais[0].model) || (first ? first.default_model : 'deepseek-chat')
                },
                global_settings: window.getGlobalSettings ? getGlobalSettings() : {},
                ai_spectate: document.getElementById('aiSpectate').checked,
                chat_level: document.getElementById('chatLevel').value,
                banter_level: this.prefs.banterLevel,
                cheat_mode: document.getElementById('cheatMode').checked,
                hide_dead_identity: this.isIdentityMode() && document.getElementById('hideDeadIdentity').checked,
                // standard = 正式选将（直接进对局，选将面板在对局页内）；free = 自由选将（沿用选将页）
                hero_draft: this.supportsHeroDraft() && !document.getElementById('freeDraft').checked ? 'standard' : 'free',
                custom_worldbook: store.get('worldbook', []),
                // 默认模型托管沿用大厅第一席的连接配置，Key 只随 sessionStorage 传给本局。
                trustee_default: ais[0] ? Object.assign({}, ais[0]) : null
            };
            config.profile_id = this.getProfileId();
            if (this.selectedMode === '2v2') config.rank_human_seat = this.rankSeat();
            if (deckId) {
                config.deck_id = deckId;
                if (BASE_OPEN_MODES.has(this.selectedMode)) { try { localStorage.setItem('active_deck', deckId); } catch (_) {} }
            }
            const active = this.activeMode();
            const identityMode = !active || (active.identities_public === false && active.victory === 'identity');
            if (identityMode && document.getElementById('useIdentityCard').checked) {
                const identity = document.getElementById('identitySelect').value;
                if (!identity) { toast('请选择要使用的身份', { bad: true }); return; }
                config.identity_card = { use: true, identity: identity };
            }
            // 带 Key 的完整配置只放在本标签页的 sessionStorage；localStorage 中的副本去掉 Key。
            store.sset('gameConfig', config);
            const localConfig = Object.assign({}, config, {
                ais: ais.map(a => Object.assign({}, a, { apiKey: '' })),
                trustee_default: config.trustee_default ? Object.assign({}, config.trustee_default, { apiKey: '' }) : null
            });
            store.set('gameConfig', localConfig);
            // 开新局：清掉本标签页里上一局的接回信息，否则对局页会把新局当成"重连上一局"（用户反馈第 15 条）
            store.sset('activeGame', null);
            window.location.href = config.hero_draft === 'standard' ? 'game.html' : 'select_hero.html';
        }

        getProfileId() {
            let id = store.get('profileId', '');
            if (!/^[A-Za-z0-9_-]{1,128}$/.test(id)) {
                id = (window.crypto && crypto.randomUUID)
                    ? crypto.randomUUID().replace(/-/g, '_')
                    : 'p_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2);
                store.set('profileId', id);
            }
            return id;
        }

        /** 选中某个身份（再点一次同一个则取消）；name 为 null 表示取消使用身份卡。 */
        pickIdentity(name) {
            const use = document.getElementById('useIdentityCard');
            const sel = document.getElementById('identitySelect');
            const same = use.checked && sel.value === name;
            if (!name || same) {
                use.checked = false;
                sel.value = '';
                sel.disabled = true;
            } else {
                use.checked = true;
                sel.disabled = false;
                sel.value = name;
            }
            this.renderIdentityCard();
        }

        /** 按当前选择重绘身份卡牌面、身份印状态与提示。 */
        renderIdentityCard() {
            const KEY = { '主公': 'lord', '忠臣': 'loyalist', '反贼': 'rebel', '内奸': 'spy' };
            const use = document.getElementById('useIdentityCard').checked;
            const name = document.getElementById('identitySelect').value;
            const chosen = use && KEY[name] ? KEY[name] : null;
            document.getElementById('idCardArt').innerHTML = SGS.identityCardHTML({ identity: chosen, count: this.cardCount });
            document.querySelectorAll('#idCardChoices [data-identity]').forEach(b =>
                b.setAttribute('aria-checked', String(!!chosen && b.dataset.identity === name)));
            document.getElementById('idCardHint').innerHTML = chosen
                ? '本局以 <b>' + esc(name) + '</b> 入席，开局时消耗 1 张'
                : '点一个身份，本局就用身份卡指定';
        }

        // 战绩与身份卡以服务端档案为准；旧 userData 只显示迁移提示。
        loadUserData() {
            const legacy = store.get('userData', null);
            const notice = document.getElementById('legacyRecordNotice');
            if (notice) notice.hidden = !legacy;
            const profileId = this.getProfileId();
            SGS.fetchJSON('/api/history?profile_id=' + encodeURIComponent(profileId))
                .then(data => {
                    if (!data || !data.success || !data.profile) throw new Error('history unavailable');
                    const profile = data.profile;
                    document.getElementById('winStreak').textContent = profile.win_streak || 0;
                    document.getElementById('totalGames').textContent = profile.total_games || 0;
                    document.getElementById('cardCount').textContent = profile.identity_cards || 0;
                    document.getElementById('identityCardSection').hidden = !this.isIdentityMode() || !(profile.identity_cards > 0);
                    this.cardCount = profile.identity_cards || 0;
                    this.renderIdentityCard();
                    const status = document.getElementById('recordStatus');
                    if (status) status.textContent = '已同步服务端战绩';
                })
                .catch(() => {
                    document.getElementById('winStreak').textContent = '—';
                    document.getElementById('totalGames').textContent = '—';
                    document.getElementById('cardCount').textContent = '—';
                    document.getElementById('identityCardSection').hidden = true;
                    const status = document.getElementById('recordStatus');
                    if (status) status.textContent = '服务端战绩暂不可用';
                });
        }
    }

    document.addEventListener('DOMContentLoaded', () => { window.lobby = new LobbyController(); });
})();
