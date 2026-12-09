(function () {
    'use strict';
    let client, panel, state = null;
    const room = {
        active: false,
        init(gameClient) {
            this.active = true;
            client = gameClient;
            panel = document.createElement('section');
            panel.className = 'room-overlay';
            panel.innerHTML = '<div class="frame room-card"><h1>联机房间（测试）</h1>' +
                '<p>五人身份局，空席由 AI 补齐。房主断线关闭房间；其他玩家断线由 AI 托管，五分钟内可重连。</p>' +
                '<label>称呼 <input id="roomName" maxlength="24" value="无名客"></label>' +
                '<label>房间号 <input id="roomCode" maxlength="8" autocomplete="off"></label>' +
                '<label>房间密码 <input id="roomPassword" type="password" maxlength="64" autocomplete="off" placeholder="无密码留空"></label>' +
                '<label class="room-public-option"><input id="roomPublic" type="checkbox"> 公开房间（同一服务器可见）</label>' +
                '<div><button class="btn" id="roomCreate" type="button">创建房间</button> ' +
                '<button class="btn" id="roomJoin" type="button">加入房间</button></div>' +
                '<div class="room-list-heading"><strong>公开房间</strong> <button class="btn small" id="roomRefresh" type="button">刷新</button></div>' +
                '<ul id="roomPublicList" class="room-public-list"></ul>' +
                '<p id="roomStatus" role="status">正在连接…</p><ul id="roomSeats"></ul>' +
                '<fieldset id="roomAiSettings" class="room-ai-settings" hidden><legend>空席补位（仅房主）</legend>' +
                '<label>补位方式 <select id="roomAiMode"><option value="rules">规则 AI</option><option value="model">大模型</option></select></label>' +
                '<div id="roomAiModelFields" class="room-ai-fields" hidden>' +
                '<label>供应商 <input id="roomAiProvider" value="deepseek" autocomplete="off" placeholder="例如 deepseek、openai"></label>' +
                '<label>API 地址 <input id="roomAiUrl" type="url" autocomplete="off" placeholder="可选，留空使用默认地址"></label>' +
                '<label>API Key <input id="roomAiKey" type="password" autocomplete="off" spellcheck="false"></label>' +
                '<label>模型 <input id="roomAiModel" value="deepseek-chat" autocomplete="off"></label>' +
                '<p class="room-ai-warning">开局时密钥会传给房间服务器，请仅使用可信服务器。局域网 HTTP/WS 明文可能被同网用户截取；请使用 HTTPS，或在服务器本机打开。自定义 API 地址被拒绝时，请联系服务器管理员配置允许访问。</p></div></fieldset>' +
                '<div><button class="btn" id="roomReady" type="button" disabled>准备</button> ' +
                '<button class="btn primary" id="roomStart" type="button" disabled>房主开局</button> ' +
                '<button class="btn" id="roomLeave" type="button" disabled>离开房间</button></div>' +
                '<p><a href="/">返回</a></p></div>';
            document.body.appendChild(panel);
            const el = id => document.getElementById(id);
            const send = data => client.send(data);
            const previousError = client.onError;
            client.onError = data => {
                if (!panel.hidden) el('roomStatus').textContent = data.message || '房间操作失败';
                if (previousError) previousError(data);
            };
            const previousDisconnect = client.onDisconnect;
            client.onDisconnect = info => {
                el('roomAiKey').value = '';
                if (!panel.hidden) {
                    el('roomStatus').textContent = '连接已断开，请检查地址和服务后刷新页面。';
                } else if (previousDisconnect) {
                    previousDisconnect(info);
                }
            };
            const refreshRooms = () => send({type: Protocol.INBOUND.ROOM_LIST});
            el('roomRefresh').onclick = refreshRooms;
            setInterval(() => {
                if (client.connected && !panel.hidden && !state) refreshRooms();
            }, 10000);
            el('roomCreate').onclick = () => send({type: Protocol.INBOUND.ROOM_CREATE, name: el('roomName').value, public: el('roomPublic').checked, password: el('roomPassword').value});
            el('roomJoin').onclick = () => send({type: Protocol.INBOUND.ROOM_JOIN, name: el('roomName').value, code: el('roomCode').value, password: el('roomPassword').value});
            client.onRoomList = rooms => {
                const list = el('roomPublicList');
                list.replaceChildren();
                if (!Array.isArray(rooms) || !rooms.length) {
                    const item = document.createElement('li');
                    item.textContent = '暂无公开房间';
                    list.appendChild(item);
                    return;
                }
                rooms.forEach(info => {
                    const item = document.createElement('li');
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.className = 'btn small';
                    button.textContent = info.code + ' · ' + info.host + ' · ' + info.players + '/' + info.capacity + (info.password_required ? ' · 需密码' : '');
                    button.disabled = !!state || info.players >= info.capacity;
                    button.onclick = () => {
                        el('roomCode').value = info.code;
                        if (info.password_required) { el('roomPassword').focus(); el('roomStatus').textContent = '请输入房间密码，再点击加入房间。'; }
                        else { el('roomPassword').value = ''; el('roomJoin').click(); }
                    };
                    item.appendChild(button);
                    list.appendChild(item);
                });
            };
            el('roomReady').onclick = () => send({type: Protocol.INBOUND.ROOM_READY, ready: !state.seats[state.you].ready});
            const clearAiSettings = () => {
                el('roomAiKey').value = '';
                el('roomAiMode').value = 'rules';
                el('roomAiModelFields').hidden = true;
                el('roomAiSettings').hidden = true;
            };
            el('roomAiMode').onchange = () => {
                el('roomAiModelFields').hidden = el('roomAiMode').value !== 'model';
            };
            el('roomStart').onclick = () => {
                if (!state || !state.seats[state.you].host || el('roomStart').disabled) return;
                const message = {type: Protocol.INBOUND.ROOM_START};
                if (el('roomAiMode').value === 'model') {
                    const hostname = window.location.hostname.toLowerCase();
                    if (window.location.protocol !== 'https:' && hostname !== 'localhost' && hostname !== '127.0.0.1' && hostname !== '[::1]') {
                        el('roomStatus').textContent = '发送模型密钥需要 HTTPS，或在服务器本机打开页面。';
                        return;
                    }
                    const provider = el('roomAiProvider').value.trim();
                    const api_url = el('roomAiUrl').value.trim();
                    const api_key = el('roomAiKey').value.trim();
                    const model = el('roomAiModel').value.trim();
                    if (!provider || !api_key || !model) {
                        el('roomStatus').textContent = '请填写供应商、API Key 和模型。';
                        return;
                    }
                    if (api_url && !/^https:\/\//i.test(api_url)) {
                        el('roomStatus').textContent = 'API 地址须以 https:// 开头。';
                        return;
                    }
                    message.ai_config = {provider, api_url, api_key, model};
                }
                send(message);
            };
            el('roomLeave').onclick = () => {
                clearAiSettings();
                send({type: Protocol.INBOUND.ROOM_LEAVE});
            };
            client.onRoomState = value => {
                state = value;
                el('roomPassword').value = '';
                el('roomCode').value = value.code;
                el('roomStatus').textContent = '房间号：' + value.code + '，将网页地址和房间号发给朋友。';
                el('roomSeats').replaceChildren(...value.seats.map(s => {
                    const item = document.createElement('li');
                    item.textContent = s.name + (s.host ? '（房主）' : s.ready ? '（已准备）' : '（未准备）');
                    return item;
                }));
                const mine = value.seats[value.you];
                if (!mine.host) clearAiSettings();
                el('roomAiSettings').hidden = !mine.host;
                el('roomReady').disabled = mine.host;
                el('roomReady').textContent = mine.ready ? '取消准备' : '准备';
                el('roomStart').disabled = !mine.host || value.seats.some(s => !s.host && !s.ready);
                el('roomLeave').disabled = false;
                el('roomCreate').disabled = el('roomJoin').disabled = true;
                refreshRooms();
            };
            client.onRoomLeft = () => {
                clearAiSettings();
                state = null;
                el('roomStatus').textContent = '已离开房间';
                el('roomSeats').replaceChildren();
                el('roomReady').disabled = el('roomStart').disabled = el('roomLeave').disabled = true;
                el('roomCreate').disabled = el('roomJoin').disabled = false;
                refreshRooms();
            };
            client.onRoomGameStarted = data => {
                clearAiSettings();
                if (data.resume_token) {
                    try { sessionStorage.setItem('sgsRoomResume', data.resume_token); } catch (_) {}
                    client.autoReconnect = true;
                }
                panel.hidden = true;
                ['pauseBtn', 'trusteeBtn', 'quitBtn'].forEach(id => { if (el(id)) el(id).hidden = true; });
                el('endLobby').href = '/';
            };
            client.onRoomResumed = data => {
                panel.hidden = true;
                client.autoReconnect = true;
                ['pauseBtn', 'trusteeBtn', 'quitBtn'].forEach(id => { if (el(id)) el(id).hidden = true; });
                el('endLobby').href = '/';
                if (client.onGameResumed) client.onGameResumed(data);
            };
            client.onRoomClosed = data => {
                clearAiSettings();
                this.clearSession();
                const banner = el('reconnectBanner');
                if (banner) banner.hidden = true;
                panel.hidden = false;
                state = null;
                el('roomStatus').textContent = data.message || '房间已关闭';
                el('roomSeats').replaceChildren();
                el('roomReady').disabled = el('roomStart').disabled = el('roomLeave').disabled = true;
                el('roomCreate').disabled = el('roomJoin').disabled = false;
            };
            client.onResumeFailed = data => {
                clearAiSettings();
                this.clearSession();
                const banner = el('reconnectBanner');
                if (banner) banner.hidden = true;
                panel.hidden = false;
                el('roomStatus').textContent = data.message || '席位已失效，请重新加入房间。';
                el('roomReady').disabled = el('roomStart').disabled = el('roomLeave').disabled = true;
                el('roomCreate').disabled = el('roomJoin').disabled = false;
            };
        },
        connected() {
            let token = '';
            try { token = sessionStorage.getItem('sgsRoomResume') || ''; } catch (_) {}
            if (token) {
                client.autoReconnect = true;
                client.send({type: Protocol.INBOUND.ROOM_RESUME, token: token});
                document.getElementById('roomStatus').textContent = '正在接回原席位…';
            } else {
                document.getElementById('roomStatus').textContent = '已连接，可创建或加入房间。';
                client.send({type: Protocol.INBOUND.ROOM_LIST});
            }
        },
        clearSession() {
            client.autoReconnect = false;
            try { sessionStorage.removeItem('sgsRoomResume'); } catch (_) {}
        }
    };
    window.RoomUI = room;
})();
