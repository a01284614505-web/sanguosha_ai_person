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
                '<p>五人身份局，空席由规则 AI 补齐。房主断线关闭房间；其他玩家断线由 AI 托管，五分钟内可重连。</p>' +
                '<label>称呼 <input id="roomName" maxlength="24" value="无名客"></label>' +
                '<label>房间号 <input id="roomCode" maxlength="8" autocomplete="off"></label>' +
                '<div><button class="btn" id="roomCreate" type="button">创建房间</button> ' +
                '<button class="btn" id="roomJoin" type="button">加入房间</button></div>' +
                '<p id="roomStatus" role="status">正在连接…</p><ul id="roomSeats"></ul>' +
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
                if (!panel.hidden) {
                    el('roomStatus').textContent = '连接已断开，请检查地址和服务后刷新页面。';
                } else if (previousDisconnect) {
                    previousDisconnect(info);
                }
            };
            el('roomCreate').onclick = () => send({type: Protocol.INBOUND.ROOM_CREATE, name: el('roomName').value});
            el('roomJoin').onclick = () => send({type: Protocol.INBOUND.ROOM_JOIN, name: el('roomName').value, code: el('roomCode').value});
            el('roomReady').onclick = () => send({type: Protocol.INBOUND.ROOM_READY, ready: !state.seats[state.you].ready});
            el('roomStart').onclick = () => send({type: Protocol.INBOUND.ROOM_START});
            el('roomLeave').onclick = () => send({type: Protocol.INBOUND.ROOM_LEAVE});
            client.onRoomState = value => {
                state = value;
                el('roomCode').value = value.code;
                el('roomStatus').textContent = '房间号：' + value.code + '，将网页地址和房间号发给朋友。';
                el('roomSeats').replaceChildren(...value.seats.map(s => {
                    const item = document.createElement('li');
                    item.textContent = s.name + (s.host ? '（房主）' : s.ready ? '（已准备）' : '（未准备）');
                    return item;
                }));
                const mine = value.seats[value.you];
                el('roomReady').disabled = mine.host;
                el('roomReady').textContent = mine.ready ? '取消准备' : '准备';
                el('roomStart').disabled = !mine.host || value.seats.some(s => !s.host && !s.ready);
                el('roomLeave').disabled = false;
                el('roomCreate').disabled = el('roomJoin').disabled = true;
            };
            client.onRoomLeft = () => {
                state = null;
                el('roomStatus').textContent = '已离开房间';
                el('roomSeats').replaceChildren();
                el('roomReady').disabled = el('roomStart').disabled = el('roomLeave').disabled = true;
                el('roomCreate').disabled = el('roomJoin').disabled = false;
            };
            client.onRoomGameStarted = data => {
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
            }
        },
        clearSession() {
            client.autoReconnect = false;
            try { sessionStorage.removeItem('sgsRoomResume'); } catch (_) {}
        }
    };
    window.RoomUI = room;
})();
