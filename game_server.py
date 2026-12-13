#!/usr/bin/env python3
'''游戏服务器 v2：HTTP 静态页面 + WebSocket 纯消息泵。'''
import asyncio
import json
import ipaddress
import logging
import math
import os
import secrets
import sys
import time
import traceback
import uuid
import httpx
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from websockets.exceptions import ConnectionClosedOK
from game_engine import MainEngine
from game_engine.config_validator import sanitize_client_config
from game_engine.game_history import GameHistoryStore, validate_profile_id
from game_engine.model_catalog import ModelListError, list_models
from game_engine.hero_package_store import HeroImportError, HeroPackageStore, MAX_IMPORT_BYTES
from game_engine.hero_trial import HeroTrialError, error_trial, run_hero_trial
from game_engine.ai_decision import AIGateway
from game_engine.hero_registry import HeroRegistry
from game_engine.game_logs import GameLogStore, build_game_log, validate_game_id
from game_engine.identity_system import IdentitySystem
from game_engine.mode_registry import get_mode
from game_engine.room_registry import RoomRegistry
from game_engine.multiplayer_game import create_table, validate_ai_config
from game_engine.multiplayer_projection import project_event
from game_engine.seats import seat_of
from game_engine.card_knowledge import sees_move_face
from game_engine.protocol import INBOUND, OUTBOUND, ENGINE_EVENT, ENGINE_EVENT_MAP, ENGINE_EVENTS
from game_engine.recovery import RecoveryStore, dump_engine, restore_engine
from game_engine.skill_parity_certification import REPORT_PATH, report_is_current
from game_engine import runtime_paths
from game_engine.skin_links import read_image_link
from game_engine.skin_store import MAX_UPLOAD_BYTES as MAX_SKIN_UPLOAD_BYTES, SkinError, SkinStore
BASE_DIR = Path(__file__).resolve().parent
HTTP_PORT = 8_888
WS_PORT = 8889
HISTORY_PATH = Path(os.environ.get("SANGUOSHA_HISTORY_PATH") or BASE_DIR / "logs/runtime/game_history.json")
GAME_LOG_DIR = Path(os.environ.get("SANGUOSHA_GAME_LOG_DIR") or BASE_DIR / "logs/runtime/game_logs")
RECOVERY_DIR = Path(os.environ.get("SANGUOSHA_RECOVERY_DIR") or BASE_DIR / "logs/runtime/recovery")
# 皮肤资源目录：按档案隔离的导入图 + 公共的 noname 缓存，运行时数据不进仓库。
SKIN_DIR = Path(os.environ.get("SANGUOSHA_SKIN_DIR") or BASE_DIR / "data/skins")
SKIN_CATALOG_PATH = BASE_DIR / "frontend/data/noname_skin_candidates.json"
SKIN_STORE = None
SKIN_STORE_LOCK = __import__("threading").Lock()
# 写接口必带的自定义头：跨站网页想直接 POST 过来会因此触发预检并被拒绝（服务器不响应 OPTIONS）。
SKIN_WRITE_HEADER = "X-SGS-Skin"
# 运行中的 GameServer；HTTP 线程只读取它，用于局内“拉取模型”沿用该 AI 已保存的 Key。
ACTIVE_SERVER = None
# 对局列表里给人看的模式名；未登记的模式直接用模式 ID（5人身份局、8人身份局、斗地主本身就是中文）。
MODE_DISPLAY_NAME = {"2v2": "2v2 团战"}


def configure_embedded_runtime(asset_root, data_root):
    """Use the app's local assets and private writable directory."""
    global BASE_DIR, HISTORY_PATH, GAME_LOG_DIR, RECOVERY_DIR, SKIN_DIR, SKIN_CATALOG_PATH, SKIN_STORE
    if ACTIVE_SERVER is not None:
        raise RuntimeError("运行中不能更改资源目录")
    runtime_paths.configure(asset_root, data_root)
    BASE_DIR, data = runtime_paths.asset_root(), runtime_paths.writable_root()
    HISTORY_PATH = data / "logs/runtime/game_history.json"
    GAME_LOG_DIR = data / "logs/runtime/game_logs"
    RECOVERY_DIR = data / "logs/runtime/recovery"
    SKIN_DIR = data / "data/skins"
    SKIN_CATALOG_PATH = BASE_DIR / "frontend/data/noname_skin_candidates.json"
    SKIN_STORE = None


def configure_logging():
    """进程入口统一配置：引擎/服务器日志输出到控制台，保留原始消息文本。

    尊重既有的 stderr 过滤习惯，并保留被启动器重定向 stdout 的兼容路径。
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
        force=True,
    )


class GameServer:
    """对局与浏览器连接脱钩：断线只是观众离开，对局继续，由 5 分钟离席 watchdog 与托管兜底。"""

    FINISHED_KEEP = 20          # 无人观看时结束的对局，保留多少条结果供重连领取
    DISCONNECT_GRACE = 300.0    # 断线后保留对局的秒数，与 5 分钟离席铁规则一致
    ANIMATION_ACK_TIMEOUT = 2.5
    PAUSE_LIMIT_SECONDS = 900.0  # 暂停期限（用户拍板 15 分钟）：到点没继续，本局按中断结束；测试可调小
    ACTIVE_GAMES_MAX = 20        # /api/active_games 最多返回的局数

    def __init__(self, history_path=None, recovery_path=None):
        self.engines = {}
        self.rooms = RoomRegistry()
        self.multiplayer = {}  # ws -> (engine, player_id); never trust an ID sent by the client
        self.multiplayer_tasks = {}  # room code -> task
        self.multiplayer_games = {}  # room code -> engine, controllers and reconnect sessions
        self.multiplayer_sessions = {}  # private token -> one guest seat
        self.tasks = {}
        self.ws_map = {}            # ws -> game_id
        self.viewers = {}           # game_id -> 当前观看的 ws（可在重连时替换）
        self.finished = {}          # game_id -> {"profile_id", "game_end"}：无人观看时结束的结果
        self.history = GameHistoryStore(history_path or HISTORY_PATH)
        self.game_logs = GameLogStore(GAME_LOG_DIR)
        self.recovery = RecoveryStore(recovery_path or RECOVERY_DIR)
        self.animation_waiters = {}
        self.animation_seq = 0
        self.animation_metrics = {}
        self.grace_tasks = {}       # game_id -> 断线宽限计时任务
        self.viewer_modes = {}      # game_id -> player | spectator
        # 主动选择后台结算的局不走意外断线宽限，也不被同档案新局中止。
        self.background_games = {}  # game_id -> profile_id
        # 暂停：期限计时任务与截止时刻（墙钟，供前端显示倒计时）。
        self.pause_tasks = {}       # game_id -> 暂停期限计时任务
        self.pause_deadlines = {}   # game_id -> deadline_ts（time.time() 刻度）
        self.game_touched = {}      # game_id -> 最近一次状态变化的墙钟时刻（active_games 的 updated_at）

    async def handle(self, ws):
        print(f"[连接] {ws.remote_address}")
        try:
            async for raw in ws:
                try:
                    data = json.loads(raw)
                    await self.dispatch(ws, data)
                except json.JSONDecodeError:
                    await self.send_error(ws, "消息不是合法JSON")
                except Exception as exc:
                    print(f"[消息处理错误] {exc}")
                    traceback.print_exc()
                    await self.send_error(ws, str(exc))
        except Exception as exc:
            print(f"[连接关闭] {exc}")
        finally:
            await self._detach(ws)

    async def _detach(self, ws):
        """连接断开：只解除观看关系。进行中的对局保留，等重连或由离席规则收尾。"""
        code = self.rooms.membership.get(ws)
        room = self.rooms.rooms.get(code)
        if room is not None and room.host is ws:
            await self._close_multiplayer_room(room, '房主断线，房间已关闭')
            return
        binding = self.multiplayer.pop(ws, None)
        if binding and room is not None:
            game = self.multiplayer_games.get(room.code)
            session = next((s for s in game['sessions'].values() if s['connection'] is ws), None) if game else None
            if session is not None:
                game['controllers'].pop(ws, None)
                self.rooms.membership.pop(ws, None)
                session['connection'] = None
                session['seat'].connection = None
                binding[0].set_multiplayer_offline(binding[1], True)
                session['timer'] = asyncio.create_task(self._expire_multiplayer_seat(session))
                await self._multiplayer_notice(game, f"{session['seat'].name}断线，已由规则 AI 托管；5 分钟内可重连。")
                return
        room = self.rooms.leave(ws)
        if room is not None:
            await self._broadcast_room(room)
        gid = self.ws_map.pop(ws, None)
        if gid is None or self.viewers.get(gid) is not ws:
            return
        self.viewers.pop(gid, None)
        self.viewer_modes.pop(gid, None)
        self._release_animation_waiters(gid)
        engine = self.engines.get(gid)
        task = self.tasks.get(gid)
        if engine is None or task is None or task.done():
            self._drop_game(gid)
            return
        self._cancel_grace(gid)
        if engine.paused:
            # 暂停中的 5 分钟离席监控冻结：暂停期间断线不安排 5 分钟中止，由暂停期限负责收尾。
            print(f"[观众离开] game_{gid} 暂停中，由暂停期限负责收尾")
            return
        print(f"[观众离开] game_{gid} 对局继续，{int(self.DISCONNECT_GRACE)} 秒内可重连")
        self.grace_tasks[gid] = asyncio.create_task(self._disconnect_grace(gid))

    def _cancel_grace(self, gid):
        task = self.grace_tasks.pop(gid, None)
        if task is not None and not task.done():
            task.cancel()

    async def _disconnect_grace(self, gid):
        """断线超过宽限期仍未重连：按离席规则中止对局（记为中断），不让无人对局一直消耗模型调用。"""
        try:
            await asyncio.sleep(self.DISCONNECT_GRACE)
        except asyncio.CancelledError:
            return
        self.grace_tasks.pop(gid, None)
        engine = self.engines.get(gid)
        if engine is None or self.viewers.get(gid) is not None or engine.game_aborted:
            return
        if gid in self.background_games or engine.paused:
            return
        try:
            await engine.request_end_game("离线超过 5 分钟，对局中止")
        except Exception as exc:
            logging.getLogger(__name__).error("断线收摊失败: %s", exc)

    def _release_animation_waiters(self, gid):
        prefix = f"{gid}-"
        for animation_id, waiter in list(self.animation_waiters.items()):
            if animation_id.startswith(prefix):
                if not waiter.done():
                    waiter.set_result(False)
                self.animation_waiters.pop(animation_id, None)

    def _cancel_pause_timer(self, gid):
        task = self.pause_tasks.pop(gid, None)
        if task is not None and not task.done():
            task.cancel()
        self.pause_deadlines.pop(gid, None)

    def _drop_game(self, gid):
        self._cancel_grace(gid)
        self._cancel_pause_timer(gid)
        self.game_touched.pop(gid, None)
        self.tasks.pop(gid, None)
        self.engines.pop(gid, None)
        self.viewers.pop(gid, None)
        self.viewer_modes.pop(gid, None)
        self.background_games.pop(gid, None)
        self.animation_metrics.pop(gid, None)
        self._release_animation_waiters(gid)

    async def dispatch(self, ws, data):
        message_type = data.get("type", "")
        if ws in self.multiplayer and message_type not in (INBOUND.PLAYER_ACTION, INBOUND.CHAT, INBOUND.PING):
            await self.send_error(ws, '联机对局中暂不支持此操作')
            return
        handlers = {
            INBOUND.CREATE_GAME: lambda: self.do_create(ws, data.get("config", {})),
            INBOUND.RESUME_GAME: lambda: self.do_resume(ws, data),
            INBOUND.PLAYER_ACTION: lambda: self.do_action(ws, data),
            INBOUND.CHAT: lambda: self.do_chat(ws, data),
            INBOUND.CARD_ANIMATION_DONE: lambda: self.do_animation_done(data),
            INBOUND.END_GAME: lambda: self.do_end_game(ws, data),
            INBOUND.UPDATE_AI_CONFIG: lambda: self.do_update_ai_config(ws, data),
            INBOUND.SET_TRUSTEE: lambda: self.do_set_trustee(ws, data),
            INBOUND.UPDATE_SETTINGS: lambda: self.do_update_settings(ws, data),
            INBOUND.POST_DEATH_ACTION: lambda: self.do_post_death_action(ws, data),
            INBOUND.SET_PAUSE: lambda: self.do_set_pause(ws, data),
            INBOUND.LEAVE_GAME: lambda: self.do_leave_game(ws, data),
            INBOUND.ROOM_CREATE: lambda: self.do_room(ws, 'create', data),
            INBOUND.ROOM_JOIN: lambda: self.do_room(ws, 'join', data),
            INBOUND.ROOM_READY: lambda: self.do_room(ws, 'ready', data),
            INBOUND.ROOM_LEAVE: lambda: self.do_room(ws, 'leave', data),
            INBOUND.ROOM_START: lambda: self.do_room(ws, 'start', data),
            INBOUND.ROOM_RESUME: lambda: self.do_room(ws, 'resume', data),
            INBOUND.ROOM_LIST: lambda: self.send(ws, {'type': OUTBOUND.ROOM_LIST, 'rooms': self.rooms.public_rooms()}),
            INBOUND.PING: lambda: self.send(ws, {"type": OUTBOUND.PONG}),
            INBOUND.SERVER_INFO: lambda: self.send(
                ws, {"type": OUTBOUND.SERVER_INFO, **MainEngine.server_info()}
            ),
        }
        handler = handlers.get(message_type)
        if handler:
            await handler()
        else:
            await self.send_error(ws, f"未知消息类型: {message_type}")

    async def _broadcast_room(self, room):
        for seat in list(room.seats):
            if seat.connection is None:
                continue
            await self.send(seat.connection, {'type': OUTBOUND.ROOM_STATE,
                                             'room': self.rooms.snapshot(room, seat.connection)})

    async def do_room(self, ws, operation, data):
        try:
            if operation in ('create', 'join') and ws in self.ws_map:
                raise ValueError('请先离开当前对局')
            if operation == 'create':
                room = self.rooms.create(ws, data.get('name'), data.get('public', False), data.get('password', ''))
            elif operation == 'join':
                room = self.rooms.join(ws, data.get('code'), data.get('name'), data.get('password', ''))
            elif operation == 'ready':
                room = self.rooms.ready(ws, data.get('ready'))
            elif operation == 'start':
                room = self.rooms._room_for(ws)
                if room.host is not ws or room.started or any(not s.ready for s in room.seats if s.connection is not ws):
                    raise ValueError('只有房主可以开局，其他玩家须先准备')
                ai_config = validate_ai_config(data['ai_config']) if 'ai_config' in data else None
                if ai_config and ai_config['api_key']:
                    peer = getattr(ws, 'remote_address', None)
                    try:
                        loopback = ipaddress.ip_address(peer[0]).is_loopback
                    except (TypeError, ValueError, IndexError):
                        loopback = False
                    transport = getattr(ws, 'transport', None)
                    tls = transport is not None and transport.get_extra_info('ssl_object') is not None
                    if not loopback and not tls:
                        raise ValueError('远程提交AI密钥需要加密连接')
                try:
                    engine, controllers = create_table(room, ai_config)
                except Exception as exc:
                    logging.getLogger(__name__).error('创建联机牌桌失败: %s', type(exc).__name__)
                    raise ValueError('创建联机牌桌失败') from None
                self.rooms.start(ws)
                game = {'room': room, 'engine': engine, 'controllers': controllers, 'sessions': {}}
                self.multiplayer_games[room.code] = game
                for connection, pid in controllers.items():
                    self.multiplayer[connection] = (engine, pid)
                    if connection is not room.host:
                        token = secrets.token_urlsafe(32)
                        seat = next(s for s in room.seats if s.connection is connection)
                        session = {'token': token, 'game': game, 'seat': seat, 'player_id': pid,
                                   'connection': connection, 'timer': None}
                        game['sessions'][token] = session
                        self.multiplayer_sessions[token] = session
                for event in ENGINE_EVENTS + (ENGINE_EVENT.CARD_ANIMATION,):
                    engine.on(event, self._multiplayer_forward(engine, controllers, event))
                for connection, pid in controllers.items():
                    session = next((s for s in game['sessions'].values() if s['connection'] is connection), None)
                    await self.send(connection, {'type': OUTBOUND.ROOM_GAME_STARTED,
                                                 'game_id': engine.game_id, 'player_id': pid,
                                                 'resume_token': session['token'] if session else None})
                self.multiplayer_tasks[room.code] = asyncio.create_task(
                    self._run_multiplayer(room, engine, controllers))
                return
            elif operation == 'resume':
                await self._resume_multiplayer(ws, data.get('token'))
                return
            elif operation == 'leave':
                if ws not in self.rooms.membership:
                    raise ValueError('尚未加入房间')
                room = self.rooms.leave(ws)
                await self.send(ws, {'type': OUTBOUND.ROOM_LEFT})
            else:
                raise ValueError('未知房间操作')
            if room is not None:
                await self._broadcast_room(room)
        except ValueError as exc:
            if operation == 'resume':
                await self.send(ws, {'type': OUTBOUND.RESUME_FAILED, 'message': str(exc)})
            else:
                await self.send_error(ws, str(exc))

    async def _multiplayer_notice(self, game, message):
        for connection in list(game['controllers']):
            if connection in self.multiplayer:
                await self.send(connection, {'type': OUTBOUND.EVENT_NOTIFICATION, 'message': message})

    async def _close_multiplayer_room(self, room, reason):
        game = self.multiplayer_games.get(room.code)
        connected = self.rooms.close(room)
        if game:
            for session in game['sessions'].values():
                self.multiplayer_sessions.pop(session['token'], None)
                if session['timer']:
                    session['timer'].cancel()
            await game['engine'].request_end_game(reason)
        for connection in connected:
            self.multiplayer.pop(connection, None)
            await self.send(connection, {'type': OUTBOUND.ROOM_CLOSED, 'message': reason})

    async def _expire_multiplayer_seat(self, session):
        try:
            await asyncio.sleep(self.DISCONNECT_GRACE)
        except asyncio.CancelledError:
            return
        game = session['game']
        if session['connection'] is not None or self.multiplayer_sessions.get(session['token']) is not session:
            return
        self.multiplayer_sessions.pop(session['token'], None)
        game['sessions'].pop(session['token'], None)
        room, engine = game['room'], game['engine']
        if session['seat'] in room.seats:
            room.seats.remove(session['seat'])
        player = next((p for p in engine.game_state.players if p.id == session['player_id']), None)
        if player is not None:
            player.is_ai = True
            player.ai_config = {}
        await self._multiplayer_notice(game, f"{session['seat'].name}离线超过 5 分钟，已退出房间，角色继续由规则 AI 托管。")
        await engine.emit(ENGINE_EVENT.STATE_CHANGED, state=engine.serialize(viewer_id=None))

    async def _resume_multiplayer(self, ws, token):
        if not isinstance(token, str) or len(token) > 128 or ws in self.rooms.membership or ws in self.ws_map:
            raise ValueError('无法接回该席位')
        session = self.multiplayer_sessions.get(token)
        if session is None:
            raise ValueError('席位不可接回或已过期')
        game, room = session['game'], session['game']['room']
        engine, pid = game['engine'], session['player_id']
        if not room.started or engine.game_aborted or engine.game_state.game_over or room.code not in self.rooms.rooms:
            raise ValueError('对局已结束')
        if session['timer']:
            session['timer'].cancel()
            session['timer'] = None
        previous = session['connection']
        if previous is not None:
            # A reconnect can reach us before the old socket's close event.
            # The private seat token authenticates replacement of that socket.
            self.multiplayer.pop(previous, None)
            self.rooms.membership.pop(previous, None)
            game['controllers'].pop(previous, None)
        session['connection'] = ws
        session['seat'].connection = ws
        self.rooms.membership[ws] = room.code
        game['controllers'][ws] = pid
        self.multiplayer[ws] = (engine, pid)
        engine.set_multiplayer_offline(pid, False)
        if previous is not None and callable(getattr(previous, 'close', None)):
            try:
                await previous.close(code=1000, reason='seat reconnected')
            except Exception:
                logging.getLogger(__name__).info('关闭旧联机连接失败')
        await self.send(ws, {'type': OUTBOUND.ROOM_RESUMED, 'game_id': engine.game_id, 'player_id': pid})
        await self.send(ws, {'type': OUTBOUND.GAME_STATE, 'state': engine.serialize(viewer_id=pid)})
        for prompt in engine.pending_prompts(viewer_id=pid):
            payload = prompt['payload']
            request_id = payload.get('request_id')
            if request_id:
                future = engine._pending_requests.get(request_id)
                if future is None or future.done():
                    continue
            elif engine._player_event is None or engine._player_event.is_set():
                continue
            await self.send(ws, {'type': ENGINE_EVENT_MAP.get(prompt['event'], prompt['event']), **payload})
        await self._multiplayer_notice(game, f"{session['seat'].name}已重新连接。")

    def _multiplayer_forward(self, engine, controllers, event):
        async def forward(**data):
            for connection, pid in list(controllers.items()):
                if self.multiplayer.get(connection) != (engine, pid):
                    continue
                message = project_event(engine, pid, event, data)
                if message is not None:
                    await self.send(connection, message)
        return forward

    async def _run_multiplayer(self, room, engine, controllers):
        try:
            await engine.run()
            for connection, pid in list(controllers.items()):
                if self.multiplayer.get(connection) == (engine, pid):
                    player = next(p for p in engine.game_state.players if p.id == pid)
                    winner = engine.game_state.winner
                    won = winner == player.identity or (winner == 'lord' and player.identity == 'loyalist')
                    await self.send(connection, {'type': OUTBOUND.GAME_END,
                                                 'winner': winner, 'player_won': won,
                                                 'player_identity': player.identity,
                                                 'state': engine.serialize(viewer_id=pid)})
        except Exception as exc:
            logging.getLogger(__name__).error('联机引擎异常: %s', type(exc).__name__)
            for connection, pid in list(controllers.items()):
                if self.multiplayer.get(connection) == (engine, pid):
                    await self.send_error(connection, '联机对局异常结束', fatal=True)
        finally:
            for connection, pid in list(controllers.items()):
                if self.multiplayer.get(connection) == (engine, pid):
                    self.multiplayer.pop(connection, None)
            self.multiplayer_tasks.pop(room.code, None)
            game = self.multiplayer_games.pop(room.code, None)
            if game:
                for session in game['sessions'].values():
                    self.multiplayer_sessions.pop(session['token'], None)
                    if session['timer']:
                        session['timer'].cancel()
                room.seats = [seat for seat in room.seats if seat.connection is not None]
            room.started = False
            for seat in room.seats:
                seat.ready = False
            if room.code in self.rooms.rooms:
                await self._broadcast_room(room)

    def engine_for(self, ws):
        gid = self.ws_map.get(ws)
        # 只有当前观看者能操作对局；被新页面接管的旧连接不再能下指令。
        if gid is None or self.viewers.get(gid) is not ws:
            return None
        return self.engines.get(gid)

    def controller_engine_for(self, ws):
        """Return an engine only while this connection still controls the live seat."""
        engine = self.engine_for(ws)
        if engine is None:
            return None
        gid = getattr(self, "ws_map", {}).get(ws)
        if getattr(self, "viewer_modes", {}).get(gid) == "spectator":
            return None
        return engine

    async def _end_orphaned_games(self, profile_id):
        """同一档案开新局时，结束它在后台无人观看、仍在进行的旧局（记为中断）。"""
        for gid, engine in list(self.engines.items()):
            if self.viewers.get(gid) is not None:
                continue
            if gid in self.background_games:
                continue
            if engine.game_config.get("profile_id") != profile_id or engine.game_aborted:
                continue
            try:
                await engine.request_end_game("开始了新对局，旧对局中止")
            except Exception as exc:
                logging.getLogger(__name__).error("结束旧对局失败: %s", exc)

    async def do_create(self, ws, raw_config):
        if ws in self.rooms.membership:
            await self.send_error(ws, "请先离开房间")
            return
        old_gid = self.ws_map.get(ws)
        if old_gid and old_gid in self.tasks and not self.tasks[old_gid].done():
            await self.send_error(ws, "当前连接已有正在运行的游戏")
            return
        cfg = MainEngine.normalize_config(sanitize_client_config(raw_config), BASE_DIR)
        gid = uuid.uuid4().hex
        cfg["profile_id"] = validate_profile_id(cfg.get("profile_id") or f"guest_{gid}")
        cfg["player"]["title"] = (self.history.profile(cfg["profile_id"]).get("titles") or {}).get("equipped")
        # A smaller table can still seat an alternate from the seven saved profiles.
        selected_ids = [self.history._ai_id(ai.get("ai_id")) for ai in cfg["ais"]]
        roster_size = max([len(cfg["ais"])] + [int(ai_id[3:]) for ai_id in selected_ids if ai_id])
        roster = {row["id"]: row for row in self.history.ai_players(
            cfg["profile_id"], count=roster_size)}
        used_ai_ids = set()
        for index, ai in enumerate(cfg["ais"], start=1):
            ai_id = selected_ids[index - 1]
            if ai_id is None or ai_id in used_ai_ids:
                available = (candidate for candidate in roster
                             if candidate not in used_ai_ids and candidate not in selected_ids)
                preferred = f"ai_{index}"
                ai_id = (preferred if preferred not in used_ai_ids and preferred not in selected_ids
                         else next(available))
            used_ai_ids.add(ai_id)
            account = roster[ai_id]
            ai["ai_id"] = ai_id
            ai["name"] = account["name"]
            ai["title"] = (account.get("titles") or {}).get("equipped")
        engine = MainEngine(cfg)
        engine.game_id = gid
        identity_card = cfg.get("identity_card") or {}
        if identity_card.get("use"):
            if (IdentitySystem.IDENTITY_ALIASES.get(identity_card.get("identity"))
                    not in get_mode(cfg["mode"]).identities):
                await self.send_error(ws, "身份卡指定了无效身份")
                return
            try:
                self.history.reserve_identity_card(cfg["profile_id"], gid)
            except (ValueError, OSError, RuntimeError) as exc:
                await self.send_error(ws, f"身份卡使用失败: {exc}")
                return
        # Only retire the previous game once the replacement has passed admission.
        if old_gid:
            self.ws_map.pop(ws, None)
            if self.viewers.get(old_gid) is ws:
                self._drop_game(old_gid)
        await self._end_orphaned_games(cfg["profile_id"])
        print(f"\n[创建] game_{gid} | 模式: {cfg['mode']} | 玩家: {cfg['player']['name']}")
        self.engines[gid] = engine
        self.game_touched[gid] = time.time()
        engine.animation_metrics = self.animation_metrics.setdefault(gid, {
            "awaited": 0, "acked": 0, "timed_out": 0, "no_viewer": 0,
            "total_ack_ms": 0.0, "max_ack_ms": 0.0,
        })
        self.ws_map[ws] = gid
        self.viewers[gid] = ws
        self.viewer_modes[gid] = "player"
        for event in ENGINE_EVENTS:
            engine.on(event, self._forward(gid, event))
        engine.on(ENGINE_EVENT.CARD_ANIMATION, self._animation_handler(gid))
        engine.recovery_checkpoint = self._checkpoint_handler(gid, engine)
        await self.send(ws, {"type": OUTBOUND.GAME_CREATED, "game_id": gid,
                             "profile_id": cfg["profile_id"]})
        self.tasks[gid] = asyncio.create_task(self._run_engine(gid, engine))

    async def do_resume(self, ws, data):
        """重连：校验档案后把新连接设为观看者，补发状态快照和仍在等待的提示。"""
        if ws in self.rooms.membership:
            await self.send_error(ws, "请先离开房间")
            return
        gid = str(data.get("game_id") or "")
        try:
            profile_id = validate_profile_id(data.get("profile_id"))
        except ValueError:
            await self.send(ws, {"type": OUTBOUND.RESUME_FAILED, "game_id": gid,
                                 "reason": "bad_profile", "message": "档案 ID 无效"})
            return
        engine = self.engines.get(gid)
        if engine is None and gid not in self.finished:
            try:
                snapshot = self.recovery.load(gid)
            except (FileNotFoundError, ValueError, OSError, json.JSONDecodeError):
                snapshot = None
            if snapshot is not None:
                if snapshot.get("profile_id") != profile_id:
                    await self.send(ws, {"type": OUTBOUND.RESUME_FAILED, "game_id": gid,
                                         "reason": "forbidden", "message": "这局不属于当前浏览器档案"})
                    return
                try:
                    engine = restore_engine(snapshot, MainEngine)
                    self.engines[gid] = engine
                    self.game_touched[gid] = time.time()
                    engine.animation_metrics = self.animation_metrics.setdefault(gid, {
                        "awaited": 0, "acked": 0, "timed_out": 0, "no_viewer": 0,
                        "total_ack_ms": 0.0, "max_ack_ms": 0.0,
                    })
                    for event in ENGINE_EVENTS:
                        engine.on(event, self._forward(gid, event))
                    engine.on(ENGINE_EVENT.CARD_ANIMATION, self._animation_handler(gid))
                    engine.recovery_checkpoint = self._checkpoint_handler(gid, engine)
                except (KeyError, TypeError, ValueError, OSError) as exc:
                    logging.getLogger(__name__).error("恢复快照失败 game_%s: %s", gid, type(exc).__name__)
                    engine = None
        if engine is None or gid in self.finished:
            # 对局已结束（包括引擎还在收尾的瞬间）：直接把结算结果交给重连的页面。
            finished = self.finished.get(gid)
            if finished and finished["profile_id"] == profile_id:
                await self.send(ws, {"type": OUTBOUND.GAME_RESUMED, "game_id": gid,
                                     "profile_id": profile_id, "finished": True})
                await self.send(ws, finished["game_end"])
                return
            await self.send(ws, {"type": OUTBOUND.RESUME_FAILED, "game_id": gid, "reason": "not_found",
                                 "message": "这局已经不在服务器上了（可能服务器重启过）"})
            return
        if engine.game_config.get("profile_id") != profile_id:
            await self.send(ws, {"type": OUTBOUND.RESUME_FAILED, "game_id": gid,
                                 "reason": "forbidden", "message": "这局不属于当前浏览器档案"})
            return
        previous = self.viewers.get(gid)
        if previous is not None and previous is not ws:
            self.ws_map.pop(previous, None)
            await self.send_error(previous, "本局已在另一个页面继续")
        old_gid = self.ws_map.get(ws)
        if old_gid and old_gid != gid and self.viewers.get(old_gid) is ws:
            self.viewers.pop(old_gid, None)
        self.ws_map[ws] = gid
        self.viewers[gid] = ws
        self.background_games.pop(gid, None)
        human = engine.human_player()
        self.viewer_modes[gid] = "spectator" if human is not None and not human.alive else "player"
        self._cancel_grace(gid)
        print(f"[重连] game_{gid}")
        await self.send(ws, {"type": OUTBOUND.GAME_RESUMED, "game_id": gid, "profile_id": profile_id,
                             "finished": False, "idle_seconds": int(engine.idle_seconds())})
        await self.send(ws, {"type": OUTBOUND.GAME_STATE,
                             "state": self._client_state(gid, engine)})
        status = engine.trustee_status() if hasattr(engine, "trustee_status") else None
        if status:
            await self.send(ws, {"type": OUTBOUND.TRUSTEE_STATUS, **status})
        if engine.paused:
            await self.send(ws, self._pause_status(gid, engine))
        if self.viewer_modes.get(gid) != "spectator":
            for prompt in engine.pending_prompts(viewer_id=self._viewer_player_id(gid, engine)):
                await self.send(ws, {"type": ENGINE_EVENT_MAP.get(prompt["event"], prompt["event"]),
                                     **prompt["payload"]})
        # 作弊局重连：补发一次最新笔记（非作弊局 cheat_notes_payload() 为 None，什么都不发）。
        notes_payload = engine.cheat_notes_payload()
        if notes_payload is not None:
            await self.send(ws, {"type": OUTBOUND.COGNITIVE_NOTES, **notes_payload})
        if gid not in self.tasks:
            self.tasks[gid] = asyncio.create_task(self._run_engine(gid, engine))

    def _checkpoint_handler(self, gid, engine):
        async def save_checkpoint():
            if self.engines.get(gid) is not engine or engine._game_end_emitted:
                return
            # Freeze engine-owned state on its event loop; only the JSON disk write
            # runs in a worker, so chat/events cannot mutate objects mid-encode.
            payload = dump_engine(engine)
            await asyncio.to_thread(self.recovery.save_payload, gid, payload)
        return save_checkpoint

    async def _run_engine(self, gid, engine):
        try:
            await engine.run()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[引擎错误] game_{gid}: {exc}")
            traceback.print_exc()
            if (engine.game_config.get("identity_card") or {}).get("use"):
                try:
                    self.history.refund_identity_card(engine.game_config["profile_id"], gid)
                except (OSError, ValueError, RuntimeError) as refund_exc:
                    logging.getLogger(__name__).error("身份卡退款失败: %s", type(refund_exc).__name__)
            ws = self.viewers.get(gid)
            if ws is not None:
                await self.send_error(ws, f"游戏引擎异常: {exc}", fatal=True)
        finally:
            if self.viewers.get(gid) is None:
                # 无人观看时结束：结果已写入战绩并留在 finished 里供重连领取，释放引擎。
                self._drop_game(gid)

    async def do_action(self, ws, data):
        binding = self.multiplayer.get(ws)
        if binding is not None:
            engine, player_id = binding
            receipt = engine.submit_action(data.get('action', {}), data.get('target_ids', []), player_id=player_id)
            if receipt is not None:
                await self.send(ws, {'type': OUTBOUND.ACTION_RESULT, **receipt})
            return
        engine = self.controller_engine_for(ws)
        if not engine:
            await self.send_error(ws, "当前连接没有可操作的玩家座位")
            return
        viewer_id = self._viewer_player_id(self.ws_map[ws], engine)
        receipt = engine.submit_action(data.get("action", {}), data.get("target_ids", []), player_id=viewer_id)
        if receipt is not None:
            await self.send(ws, {"type": OUTBOUND.ACTION_RESULT, **receipt})
    async def do_chat(self, ws, data):
        message = str(data.get("message", "")).strip()[:200]
        if not message:
            return
        binding = self.multiplayer.get(ws)
        if binding is not None:
            engine, player_id = binding
            if engine.paused:
                await self.send_error(ws, '暂停中不能发言')
                return
            await engine.submit_chat(player_id, message)
            return
        engine = self.engine_for(ws)
        human = engine.human_player() if engine else None
        if engine is not None and engine.paused:
            await self.send_error(ws, "暂停中不能发言")
            return
        if engine is not None and human is not None:
            # 真人发言交给引擎入库（AI 下次出牌决策能看到）；回显由引擎事件统一转发，这里不再自己发。
            await engine.submit_chat(human.id, message)
            return
        # 没有对局时（例如大厅里误发）只给发送者一条系统回显。
        await self.send(ws, {"type": OUTBOUND.CHAT, "from": "玩家", "message": message,
                             "is_self": True, "kind": "system"})
    async def do_animation_done(self, data):
        waiter = self.animation_waiters.get(str(data.get("animation_id", "")))
        if waiter and not waiter.done():
            waiter.set_result(True)
    async def do_end_game(self, ws, data):
        engine = self.controller_engine_for(ws)
        if not engine:
            await self.send_error(ws, "当前连接没有可操作的玩家座位")
            return
        reason = str(data.get("reason", "玩家主动结束游戏"))[:100]
        accepted = await engine.request_end_game(reason)
        if accepted:
            await self.send(ws, {"type": OUTBOUND.END_GAME_ACCEPTED})
        else:
            await self.send_error(ws, "对局已结束")

    def _viewer_player_id(self, gid, engine):
        # 单人连接适配层。多人房间必须在这里从已认证连接解析所属玩家，
        # 而不是相信客户端自报 ID，也不能从「第一个非 AI」推断权限。
        if self.viewer_modes.get(gid) == "spectator" or engine is None:
            return None
        human = engine.human_player()
        return human.id if human is not None else None

    def _client_state(self, gid, engine):
        """Add connection lifecycle data to a fresh engine snapshot."""
        state = engine.serialize(viewer_id=self._viewer_player_id(gid, engine))
        state["paused"] = bool(engine.paused)
        human = engine.human_player()
        dead = bool(human is not None and not human.alive)
        state["post_death"] = {
            "available": bool(dead and not engine.game_state.game_over and not engine.game_aborted),
            "mode": self.viewer_modes.get(gid, "spectator" if dead else "player"),
            "actions": ["spectate", "background", "end"] if dead else [],
        }
        return state

    async def do_post_death_action(self, ws, data):
        """Apply the dead human's explicit table lifecycle choice."""
        engine = self.engine_for(ws)
        if engine is None:
            await self.send_error(ws, "当前连接没有游戏")
            return
        human = engine.human_player()
        if human is None or human.alive:
            await self.send_error(ws, "只有真人阵亡后才能选择观战或后台结算")
            return
        action = str(data.get("action") or "")
        if action not in {"spectate", "background", "end"}:
            await self.send_error(ws, "阵亡后操作无效")
            return
        gid = self.ws_map.get(ws)
        if action == "spectate":
            self.viewer_modes[gid] = "spectator"
            await self.send(ws, {"type": OUTBOUND.POST_DEATH_ACTION_RESULT,
                                 "game_id": gid, "action": action, "status": "accepted"})
            await self.send(ws, {"type": OUTBOUND.GAME_STATE,
                                 "state": self._client_state(gid, engine)})
            return
        if action == "end":
            accepted = await engine.request_end_game("真人阵亡后明确结束本局")
            await self.send(ws, {"type": OUTBOUND.POST_DEATH_ACTION_RESULT,
                                 "game_id": gid, "action": action,
                                 "status": "accepted" if accepted else "already_finished"})
            return

        if engine.paused:
            # 选择后台结算就是要让对局打完：先解除暂停，别让它挂到暂停期限被结束。
            await self._apply_pause(gid, engine, False)
        # ACK first, then detach without scheduling the disconnect watchdog.
        self.background_games[gid] = engine.game_config.get("profile_id")
        await self.send(ws, {"type": OUTBOUND.POST_DEATH_ACTION_RESULT,
                             "game_id": gid, "action": action, "status": "accepted"})
        self.ws_map.pop(ws, None)
        if self.viewers.get(gid) is ws:
            self.viewers.pop(gid, None)
        self.viewer_modes.pop(gid, None)
        self._cancel_grace(gid)
        self._release_animation_waiters(gid)

    # ---------- 暂停 / 离开 ----------

    def _pause_status(self, gid, engine):
        deadline = self.pause_deadlines.get(gid) if engine.paused else None
        remaining = max(0, math.ceil(deadline - time.time())) if deadline is not None else 0
        return {"type": OUTBOUND.PAUSE_STATUS, "paused": bool(engine.paused),
                "remaining_seconds": remaining, "deadline_ts": float(deadline or 0.0)}

    @staticmethod
    def pause_end_message(limit):
        return f"暂停超过 {limit / 60:g} 分钟，对局结束"

    async def _pause_expiry(self, gid, engine, limit):
        """暂停期限到点仍未继续：按中断结束本局。"""
        try:
            await asyncio.sleep(limit)
        except asyncio.CancelledError:
            return
        self.pause_tasks.pop(gid, None)
        self.pause_deadlines.pop(gid, None)
        if self.engines.get(gid) is not engine or not engine.paused or engine.game_aborted:
            return
        try:
            await engine.request_end_game(self.pause_end_message(limit))
        except Exception as exc:
            logging.getLogger(__name__).error("暂停到期收摊失败: %s", exc)

    async def _broadcast_pause(self, gid, engine):
        """暂停状态变化：先发 pause_status，再推一份带 paused 字段的状态快照。"""
        ws = self.viewers.get(gid)
        if ws is not None:
            await self.send(ws, self._pause_status(gid, engine))
        await engine.emit(ENGINE_EVENT.STATE_CHANGED, state=engine.serialize(viewer_id=None))

    async def _apply_pause(self, gid, engine, paused):
        """切换暂停。幂等：状态没变时只重发一次当前状态。返回错误文本或 None。"""
        if engine.game_aborted:
            return "对局已结束"
        if not engine.started:
            return "对局尚未开始"
        if paused and not engine.paused:
            engine.pause()
            limit = float(self.PAUSE_LIMIT_SECONDS)
            self.pause_deadlines[gid] = time.time() + limit
            self._cancel_grace(gid)     # 暂停期间离席 / 断线宽限冻结，由暂停期限负责
            self.pause_tasks[gid] = asyncio.create_task(self._pause_expiry(gid, engine, limit))
            print(f"[暂停] game_{gid}，{int(limit)} 秒内未继续则结束")
        elif not paused and engine.paused:
            engine.resume()
            self._cancel_pause_timer(gid)
            print(f"[继续] game_{gid}")
        await self._broadcast_pause(gid, engine)
        return None

    async def do_set_pause(self, ws, data):
        engine = self.engine_for(ws)
        if engine is None:
            await self.send_error(ws, "当前连接没有游戏")
            return
        paused = data.get("paused")
        if not isinstance(paused, bool):
            await self.send_error(ws, "paused 必须是 true 或 false")
            return
        error = await self._apply_pause(self.ws_map[ws], engine, paused)
        if error:
            await self.send_error(ws, error)

    async def do_leave_game(self, ws, data):
        """离开牌桌。trustee：托管代打、对局在服务器打完；pause：暂停后离开，由暂停期限收尾。"""
        engine = self.engine_for(ws)
        if engine is None:
            await self.send_error(ws, "当前连接没有游戏")
            return
        mode = data.get("mode")
        if mode not in ("trustee", "pause"):
            await self.send_error(ws, "离开方式必须是 trustee 或 pause")
            return
        gid = self.ws_map[ws]
        if engine.game_aborted:
            await self.send_error(ws, "对局已结束")
            return
        if mode == "pause":
            error = await self._apply_pause(gid, engine, True)
            if error:
                await self.send_error(ws, error)
                return
            await self.send(ws, {"type": OUTBOUND.LEAVE_GAME_RESULT, "ok": True, "mode": mode,
                                 "game_id": gid})
            return
        human = engine.human_player()
        human_alive = bool(human is not None and human.alive)
        if engine.paused:
            # 选择托管离开就是要对局继续打：先解除暂停，不让它挂到 15 分钟期限被结束。
            await self._apply_pause(gid, engine, False)
        if human_alive:
            try:
                engine.start_leave_trustee()
            except ValueError as exc:
                await self.send_error(ws, str(exc))
                return
            await engine.emit(ENGINE_EVENT.TRUSTEE_STATUS, **engine.trustee_status())
        # 先回执，再脱离观看关系；标记为后台局：断线不触发 5 分钟离线中止，新开局也不会中止它。
        self.background_games[gid] = engine.game_config.get("profile_id")
        await self.send(ws, {"type": OUTBOUND.LEAVE_GAME_RESULT, "ok": True, "mode": mode,
                             "game_id": gid, "human_alive": human_alive,
                             "trustee": bool(engine._trustee_active)})
        self.ws_map.pop(ws, None)
        if self.viewers.get(gid) is ws:
            self.viewers.pop(gid, None)
        self.viewer_modes.pop(gid, None)
        self._cancel_grace(gid)
        self._release_animation_waiters(gid)

    async def do_update_ai_config(self, ws, data):
        engine = self.controller_engine_for(ws)
        if not engine:
            await self.send_error(ws, "当前连接没有可操作的玩家座位")
            return
        try:
            updated = engine.update_ai_config(
                int(data.get("player_id")), data.get("config") or {}
            )
            await self.send(ws, {"type": OUTBOUND.AI_CONFIG_UPDATED, "config": updated})
        except Exception as exc:
            await self.send_error(ws, f"AI配置更新失败: {exc}")
    async def do_update_settings(self, ws, data):
        engine = self.controller_engine_for(ws)
        if engine is None:
            await self.send_error(ws, "当前连接没有可操作的玩家座位")
            return
        try:
            engine.update_settings(data.get("settings"))
        except ValueError as exc:
            await self.send_error(ws, str(exc))
            return
        # 新档位随状态快照回到界面（界面显示的是服务器确认后的值）。
        await engine.emit(ENGINE_EVENT.STATE_CHANGED, state=engine.serialize(viewer_id=None))

    async def do_set_trustee(self, ws, data):
        engine = self.controller_engine_for(ws)
        if engine is None:
            await self.send_error(ws, "当前连接没有可操作的玩家座位")
            return
        try:
            status = engine.set_trustee(
                data.get("enabled") is True,
                source=data.get("source", "rules"),
                player_id=data.get("player_id"),
                config=data.get("config"),
            )
            await engine.emit(ENGINE_EVENT.TRUSTEE_STATUS, **status)
            await engine.emit(ENGINE_EVENT.STATE_CHANGED, state=engine.serialize(viewer_id=None))
        except ValueError as exc:
            await self.send_error(ws, str(exc))
    def _forward(self, gid, event):
        async def handler(**data):
            engine = self.engines.get(gid)
            # Public events (including game-end persistence) don't need a seat lookup.
            personal = {ENGINE_EVENT.YOUR_TURN, ENGINE_EVENT.REQUIRE_RESPONSE,
                        ENGINE_EVENT.SELECTION_RESULT, ENGINE_EVENT.CARD_MOVE, OUTBOUND.CHAT}
            viewer_id = self._viewer_player_id(gid, engine) if event in personal else None
            # 这里的 ID 来自接收连接，不来自事件发起者或公开座位号。
            if event in {ENGINE_EVENT.YOUR_TURN, ENGINE_EVENT.REQUIRE_RESPONSE,
                         ENGINE_EVENT.SELECTION_RESULT}:
                if viewer_id is None or data.get("player_id") != viewer_id:
                    return
            if event == ENGINE_EVENT.GAME_END and engine is not None:
                # 战绩写入不依赖是否有人在看：断线期间结束的对局同样入账。
                try:
                    data["_title_hidden_players"] = self._title_hidden_players(engine)
                    data.update(self.history.record_result(
                        engine.game_config.get("profile_id") or f"guest_{engine.game_id}", engine.game_id, data
                    ))
                except (OSError, ValueError, RuntimeError) as exc:
                    logging.getLogger(__name__).error("战绩持久化失败: %s", exc)
                    data["history_error"] = "战绩保存失败，请检查服务器日志"
                data.pop("_title_hidden_players", None)
            if event in (ENGINE_EVENT.COGNITIVE_NOTES, ENGINE_EVENT.CHAT_REJECTED) and (engine is None or not engine.cheat_mode):
                # 认知笔记只在作弊局下发：第二道闸门，即使引擎误发也不转给前端。
                return
            if event == OUTBOUND.CHAT and "from_" in data:
                data["from"] = data.pop("from_")
            if event == OUTBOUND.CHAT and isinstance(data.get("from_id"), int):
                data["seat"] = seat_of(engine.game_state, data["from_id"]) if engine else None
            if event == OUTBOUND.CHAT and data.get("kind") == "human":
                data["is_self"] = viewer_id is not None and data.get("from_id") == viewer_id
            if event == ENGINE_EVENT.CARD_MOVE and isinstance(data.get("move"), dict):
                move = dict(data["move"])
                src = (move.get("from_owner"), move.get("from_zone"))
                dst = (move.get("to_owner"), move.get("to_zone"))
                if not sees_move_face(viewer_id, src, dst, move.get("visibility")):
                    move["card_id"] = None
                data["move"] = move
            if event == ENGINE_EVENT.STATE_CHANGED and engine is not None:
                data["state"] = self._client_state(gid, engine)
                self.game_touched[gid] = time.time()
            if event == ENGINE_EVENT.GAME_END and engine is not None:
                data["log_saved"] = self._save_game_log(engine, data)
            message = {"type": ENGINE_EVENT_MAP.get(event, event), **data}
            if event == ENGINE_EVENT.GAME_END and engine is not None:
                self.finished[gid] = {"profile_id": engine.game_config.get("profile_id"),
                                      "game_end": message}
                while len(self.finished) > self.FINISHED_KEEP:
                    self.finished.pop(next(iter(self.finished)))
                try:
                    self.recovery.delete(gid)
                except (OSError, ValueError) as exc:
                    logging.getLogger(__name__).error("删除恢复快照失败: %s", type(exc).__name__)
            ws = self.viewers.get(gid)
            if ws is not None:
                await self.send(ws, message)
        return handler

    @staticmethod
    def _title_hidden_players(engine):
        """Return player IDs never guessed correctly at high confidence by any AI."""
        notes = getattr(engine, "notes", None)
        snapshots = list(getattr(notes, "snapshots", []) or []) if notes is not None else []
        if not snapshots:
            return []
        players = list(engine.game_state.players)
        by_round = {}
        for snapshot in snapshots:
            try:
                round_number = int(snapshot.get("round") or 0)
            except (TypeError, ValueError):
                continue
            by_round.setdefault(round_number, []).append(snapshot)
        eligible = []
        owner_ids = set(getattr(notes, "owners", []) or [])
        if not owner_ids:
            owner_ids = {row.get("player_id") for row in snapshots if isinstance(row.get("player_id"), int)}
        death_rounds = getattr(notes, "_death_round", {}) or {}
        for player in players:
            if player.identity not in ("loyalist", "rebel", "spy"):
                continue  # 主公全局公开，不可能获得“深藏不露”。
            reveal_round = None
            guessed_correctly = False
            seat = seat_of(engine.game_state, player.id)
            if seat is None:
                continue
            guessed_correctly = any(event.get("target_id") == player.id and event.get("guess") == player.identity
                                    for event in getattr(notes, "high_guess_events", []))
            for round_number, rows in by_round.items():
                for snapshot in rows:
                    notes_by_seat = snapshot.get("notes") or {}
                    has_public_seats = "seat" in snapshot
                    key = str(seat) if has_public_seats else str(player.id)
                    entry = notes_by_seat.get(key, notes_by_seat.get(int(key)))
                    if not isinstance(entry, dict):
                        continue
                    if entry.get("locked"):
                        reveal_round = round_number if reveal_round is None else min(reveal_round, round_number)
                        continue
                    if entry.get("conf") == "高" and entry.get("guess") == player.identity:
                        guessed_correctly = True
            final_round = int(getattr(engine.game_state, "round_number", 0) or 0)
            last_private_round = min(final_round, reveal_round - 1) if reveal_round is not None else final_round
            required_rounds = set(range(1, last_private_round + 1))
            complete_coverage = bool(required_rounds and (owner_ids - {player.id}))
            for round_number in required_rounds:
                expected_owners = {owner_id for owner_id in owner_ids
                                   if owner_id != player.id
                                   and (owner_id not in death_rounds or int(death_rounds[owner_id]) >= round_number)}
                round_rows = {row.get("player_id"): row for row in by_round.get(round_number, [])}
                if not expected_owners:
                    complete_coverage = False
                    break
                for owner_id in expected_owners:
                    snapshot = round_rows.get(owner_id)
                    if not isinstance(snapshot, dict):
                        complete_coverage = False
                        break
                    notes_by_seat = snapshot.get("notes") or {}
                    has_public_seats = "seat" in snapshot
                    key = str(seat) if has_public_seats else str(player.id)
                    entry = notes_by_seat.get(key, notes_by_seat.get(int(key)))
                    judged_seats = snapshot.get("judged_seats") or []
                    was_judged = seat in judged_seats or str(seat) in judged_seats
                    if not isinstance(entry, dict) or entry.get("locked") or not was_judged:
                        complete_coverage = False
                        break
                if not complete_coverage:
                    break
            if complete_coverage and not guessed_correctly:
                eligible.append(player.id)
        return eligible

    def _save_game_log(self, engine, game_end):
        """对局结束自动保存日志；开局时设了无痕模式则跳过。失败只记服务器日志，不影响结算。"""
        settings = engine.game_config.get("global_settings") or {}
        if settings.get("log_incognito") is True:
            return False
        try:
            record = build_game_log(engine, game_end,
                                    include_thinking=settings.get("log_include_thinking") is not False)
            self.game_logs.save(record)
            return True
        except (OSError, ValueError, TypeError) as exc:
            logging.getLogger(__name__).error("对局日志保存失败: %s", type(exc).__name__)
            return False

    def _animation_handler(self, gid):
        async def handler(**data):
            await_ui = bool(data.pop("await_ui", False))
            ws = self.viewers.get(gid)
            metrics = self.animation_metrics.setdefault(gid, {
                "awaited": 0, "acked": 0, "timed_out": 0, "no_viewer": 0,
                "total_ack_ms": 0.0, "max_ack_ms": 0.0,
            })
            engine = self.engines.get(gid)
            if engine is not None:
                engine.animation_metrics = metrics
            if ws is None:
                # 没人在看就不等动画 ACK，后台对局全速推进。
                if await_ui:
                    metrics["no_viewer"] += 1
                return
            # 摸牌动画只给摸牌者牌面，其他连接只收到张数。
            if data.get("event_kind") == "draw" and data.get("actor_id") != self._viewer_player_id(gid, engine):
                data["cards"] = None
            self.animation_seq += 1
            animation_id = f"{gid}-{self.animation_seq}"
            waiter = asyncio.get_running_loop().create_future()
            if await_ui:
                self.animation_waiters[animation_id] = waiter
            await self.send(
                ws, {"type": OUTBOUND.EVENT_NOTIFICATION, "animation_id": animation_id, **data}
            )
            if not await_ui:
                return
            metrics["awaited"] += 1
            started = asyncio.get_running_loop().time()
            try:
                acknowledged = await asyncio.wait_for(waiter, timeout=self.ANIMATION_ACK_TIMEOUT)
                if acknowledged:
                    elapsed_ms = (asyncio.get_running_loop().time() - started) * 1000
                    metrics["acked"] += 1
                    metrics["total_ack_ms"] += elapsed_ms
                    metrics["max_ack_ms"] = max(metrics["max_ack_ms"], elapsed_ms)
            except asyncio.TimeoutError:
                metrics["timed_out"] += 1
                print(f"[动画ACK超时] {animation_id} {data.get('card_name', '')}")
            except asyncio.CancelledError:
                return
            finally:
                self.animation_waiters.pop(animation_id, None)
        return handler

    async def send_error(self, ws, message, fatal=False):
        await self.send(ws, {"type": OUTBOUND.ERROR, "message": message, "fatal": fatal})
    async def send(self, ws, data):
        try:
            await ws.send(json.dumps(data, ensure_ascii=False))
        except ConnectionClosedOK:
            return
        except Exception as exc:
            print(f"[发送失败] {exc}")
def _active_games(server, profile_id, store=None):
    """某档案名下可以接回的对局：内存里进行中的（含“离开托管代打”和暂停中的）+ 恢复目录里的快照。

    供 /api/active_games 使用，在 HTTP 线程里只读引擎字段。updated_at 是墙钟秒；按它倒序。
    """
    rows = []
    seen = set()
    if server is not None:
        for gid, engine in list(server.engines.items()):
            if engine.game_config.get("profile_id") != profile_id:
                continue
            if engine.game_aborted or gid in server.finished:
                continue
            human = engine.human_player()
            mode = engine.game_state.mode
            seen.add(gid)
            rows.append({
                "game_id": gid, "mode": mode, "mode_name": MODE_DISPLAY_NAME.get(mode, mode),
                "round": int(engine.game_state.round_number or 0),
                "paused": bool(engine.paused), "trustee": bool(engine._trustee_active),
                "human_alive": bool(human is not None and human.alive),
                "recoverable_only": False,
                "updated_at": float(server.game_touched.get(gid) or time.time()),
                "profile_id": profile_id,
            })
    recovery = server.recovery if server is not None else RecoveryStore(RECOVERY_DIR)
    finished = set(server.finished) if server is not None else set()
    for row in recovery.list_for_profile(profile_id):
        if row["game_id"] in seen or row["game_id"] in finished:
            continue
        mode = row["mode"]
        rows.append({
            "game_id": row["game_id"], "mode": mode, "mode_name": MODE_DISPLAY_NAME.get(mode, mode),
            "round": row["round"], "paused": False, "trustee": row["trustee"],
            "human_alive": row["human_alive"], "recoverable_only": True,
            "updated_at": row["updated_at"], "profile_id": profile_id,
        })
    rows.sort(key=lambda item: item["updated_at"], reverse=True)
    limit = server.ACTIVE_GAMES_MAX if server is not None else GameServer.ACTIVE_GAMES_MAX
    return rows[:limit]


def skin_store():
    """惰性创建皮肤存储；武将 ID 每次现读，这样启用武将包后新武将也能换皮。"""
    global SKIN_STORE
    with SKIN_STORE_LOCK:
        if SKIN_STORE is None:
            SKIN_STORE = SkinStore(SKIN_DIR, SKIN_CATALOG_PATH,
                                   lambda: {hero["id"] for hero in HeroRegistry(BASE_DIR).heroes})
        return SKIN_STORE


class CustomHandler(SimpleHTTPRequestHandler):
    ALLOWED_STATIC_SUFFIXES = {".html", ".css", ".js", ".json", ".png", ".jpg", ".mp3"}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR / "frontend"), **kwargs)
    def parse_request(self):
        if not super().parse_request():
            return False
        origin = getattr(self.server, "embedded_origin", None)
        if origin is None:
            return True
        authority = urlsplit(origin).netloc
        origin_headers = self.headers.get_all("Origin") or []
        if (self.headers.get_all("Host") != [authority]
                or self.headers.get("Sec-Fetch-Site") == "cross-site"
                or (origin_headers and origin_headers != [origin])
                or (self.command == "POST" and origin_headers != [origin])):
            self.send_error(403, "Local application origin required")
            return False
        return True

    def end_headers(self):
        if urlsplit(self.path).path.endswith(".html"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()
    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if getattr(self.server, "embedded_origin", None) is None:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)
    def _read_json_body(self, *, max_bytes=None, require_object=False):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            if max_bytes is not None:
                raise ValueError("Content-Length 无效")
            length = 0
        if max_bytes is not None and length > max_bytes:
            raise ValueError(f"请求体超过 {max_bytes} 字节")
        if length <= 0:
            return {}
        data = json.loads(self.rfile.read(length))
        if require_object and not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data if isinstance(data, dict) else {}
    def do_GET(self):
        parsed = urlsplit(self.path)
        request_path = parsed.path
        if request_path == "/api/history":
            try:
                profile_id = validate_profile_id(parse_qs(parsed.query).get("profile_id", [None])[0])
                # 与 WebSocket 线程共用同一个存储对象（同一把锁），补发见面礼时不会和战绩写入互相覆盖。
                store = ACTIVE_SERVER.history if ACTIVE_SERVER is not None else GameHistoryStore(HISTORY_PATH)
                profile = store.profile(profile_id)
                self._send_json(200, {"success": True, "profile": profile})
            except ValueError as exc:
                self._send_json(400, {"success": False, "message": str(exc)})
            except (OSError, RuntimeError) as exc:
                logging.getLogger(__name__).error("读取战绩失败: %s", exc)
                self._send_json(500, {"success": False, "message": "战绩读取失败，请检查服务器日志"})
            return
        if request_path == "/api/active_games":
            try:
                profile_id = validate_profile_id(parse_qs(parsed.query).get("profile_id", [None])[0])
                self._send_json(200, {"success": True, "games": _active_games(ACTIVE_SERVER, profile_id)})
            except ValueError as exc:
                self._send_json(400, {"success": False, "message": str(exc)})
            except (OSError, RuntimeError) as exc:
                logging.getLogger(__name__).error("读取进行中对局失败: %s", type(exc).__name__)
                self._send_json(500, {"success": False, "message": "进行中对局读取失败"})
            return
        if request_path == "/api/ai-players":
            try:
                store = ACTIVE_SERVER.history if ACTIVE_SERVER is not None else GameHistoryStore(HISTORY_PATH)
                query = parse_qs(urlsplit(self.path).query)
                profile_id = validate_profile_id(query.get("profile_id", [None])[0])
                count = int((query.get("count") or [4])[0])
                self._send_json(200, {"success": True, "players": store.ai_players(profile_id, count=count)})
            except ValueError as exc:
                self._send_json(400, {"success": False, "message": str(exc)})
            except (OSError, RuntimeError) as exc:
                logging.getLogger(__name__).error("读取 AI 档案失败: %s", exc)
                self._send_json(500, {"success": False, "message": "AI 档案读取失败"})
            return
        if request_path == "/api/decks":
            try:
                info = MainEngine.deck_list(BASE_DIR)
                self._send_json(200, {"success": True, **info})
            except Exception as exc:
                self._send_json(
                    500,
                    {"success": False, "message": f"{type(exc).__name__}: {exc}"},
                )
            return
        if request_path == "/api/logs" or request_path.startswith("/api/logs/"):
            self._handle_logs_get(request_path, parse_qs(parsed.query))
            return
        if request_path == "/api/providers":
            self._send_json(200, {"success": True, "providers": MainEngine.providers()})
            return
        if request_path == "/api/hero-packages":
            try:
                self._send_json(200, {"success": True, "packages": HeroPackageStore(BASE_DIR).list_packages()})
            except (OSError, RuntimeError, ValueError):
                self._send_json(500, {"success": False, "message": "武将包读取失败"})
            return
        if request_path == "/api/hero-packages/backups":
            try:
                self._send_json(200, {"success": True, "backups": HeroPackageStore(BASE_DIR).list_backups()})
            except OSError:
                self._send_json(500, {"success": False, "message": "武将包备份列表读取失败"})
            return
        if request_path == "/api/heroes":
            try:
                heroes = HeroRegistry(BASE_DIR).all_heroes()
                self._send_json(200, {"success": True, "heroes": heroes})
            except (OSError, RuntimeError, ValueError):
                self._send_json(500, {"success": False, "message": "武将数据读取失败"})
            return
        if request_path == "/api/heroes/certification":
            try:
                path = BASE_DIR / "data/skill_parity_certification.json" if runtime_paths.embedded() else REPORT_PATH
                report = json.loads(path.read_text(encoding="utf-8"))
                current = report_is_current(report, BASE_DIR)
                self._send_json(200, {"success": True, "current": current,
                                      "report": report})
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                self._send_json(503, {"success": False, "current": False,
                                      "message": "技能认证报告暂不可用"})
            return
        if request_path in ("/api/skins", "/api/skins/catalog", "/api/skins/image"):
            self._handle_skins_get(request_path, parse_qs(parsed.query))
            return
        if request_path.startswith("/api/"):
            self.send_error(404)
            return
        if request_path.endswith("/"):
            self.path = request_path + "index.html"
            request_path = self.path
        if Path(request_path).suffix.lower() not in self.ALLOWED_STATIC_SUFFIXES:
            self.send_error(404)
            return
        super().do_GET()
    def _skin_error(self, exc):
        if isinstance(exc, SkinError):
            self._send_json(exc.status, {"success": False, "message": str(exc)})
        elif isinstance(exc, ValueError):
            self._send_json(400, {"success": False, "message": str(exc) or "请求无效"})
        else:
            logging.getLogger(__name__).error("皮肤接口失败: %s", exc)
            self._send_json(500, {"success": False, "message": "皮肤保存/读取失败，请检查服务器日志"})

    def _handle_skins_get(self, request_path, query):
        first = lambda key: (query.get(key) or [None])[0]
        try:
            store = skin_store()
            if request_path == "/api/skins":
                self._send_json(200, {"success": True, **store.state(first("profile_id"))})
            elif request_path == "/api/skins/catalog":
                self._send_json(200, {"success": True, **store.catalog()})
            else:
                hero_id, skin_id = first("hero_id"), first("skin_id")
                if first("profile_id") is not None:
                    path, mime = store.upload_file(first("profile_id"), hero_id, skin_id)
                else:
                    path, mime = store.noname_file(hero_id, skin_id)
                body = path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Content-Type-Options", "nosniff")
                # skin_id 对应的内容不会变，浏览器可以长期缓存，换皮后不会重复下载。
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                self.end_headers()
                self.wfile.write(body)
        except (SkinError, ValueError, OSError, RuntimeError) as exc:
            self._skin_error(exc)

    def _handle_skins_post(self, request_path, query):
        try:
            if self.headers.get(SKIN_WRITE_HEADER) != "1":
                raise SkinError("缺少皮肤写入标记头。", 403)
            store = skin_store()
            if request_path == "/api/skins/upload":
                first = lambda key: (query.get(key) or [None])[0]
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    raise SkinError("Content-Length 无效。")
                if length <= 0:
                    raise SkinError("请求体为空。")
                if length > MAX_SKIN_UPLOAD_BYTES:
                    self.close_connection = True
                    # 适度超限就读掉丢弃，让客户端能收到 413 说明；离谱的大小直接断开不读。
                    remaining = length if length <= 8 * 1024 * 1024 else 0
                    while remaining > 0:
                        chunk = self.rfile.read(min(65536, remaining))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                    raise SkinError("图片大小必须在 1 字节到 2 MiB 之间。", 413)
                data = self.rfile.read(length)
                if len(data) != length:
                    raise SkinError("请求体不完整。")
                result = store.save_upload(first("profile_id"), first("hero_id"), data,
                                           self.headers.get("Content-Type"), label=first("label"),
                                           client_ref=first("client_ref"), select=first("select") or "1")
                self._send_json(200, {"success": True, "upload": result, **store.state(first("profile_id"))})
                return
            body = self._read_json_body(max_bytes=16_000, require_object=True)
            if request_path == "/api/skins/import-link":
                profile_id = validate_profile_id(body.get("profile_id"))
                hero_id = body.get("hero_id")
                store.check_hero(hero_id)
                image, mime, label = read_image_link(body.get("url"))
                result = store.save_upload(profile_id, hero_id, image, mime, label=label, select="1")
                self._send_json(200, {"success": True, "upload": result, **store.state(profile_id)})
                return
            if request_path == "/api/skins/select":
                state = store.select(body.get("profile_id"), body.get("hero_id"), body.get("skin_id"))
            else:
                state = store.delete_upload(body.get("profile_id"), body.get("skin_id"))
            self._send_json(200, {"success": True, **state})
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json(400, {"success": False, "message": "请求体不是合法JSON"})
        except (SkinError, ValueError, OSError, RuntimeError) as exc:
            self._skin_error(exc)

    def _log_store(self):
        server = ACTIVE_SERVER
        return server.game_logs if server is not None else GameLogStore(GAME_LOG_DIR)

    def _handle_logs_get(self, request_path, query):
        try:
            profile_id = validate_profile_id((query.get("profile_id") or [None])[0])
            store = self._log_store()
            if request_path == "/api/logs":
                self._send_json(200, {"success": True, "logs": store.list(profile_id)})
                return
            game_id = validate_game_id(request_path[len("/api/logs/"):])
            record = store.get(profile_id, game_id)
            if record is None:
                self._send_json(404, {"success": False, "message": "日志不存在或已删除"})
                return
            if (query.get("download") or [""])[0] == "1":
                body = json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="sanguosha_{game_id}.json"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self._send_json(200, {"success": True, "log": record})
        except ValueError as exc:
            self._send_json(400, {"success": False, "message": str(exc)})
        except OSError as exc:
            logging.getLogger(__name__).error("读取对局日志失败: %s", type(exc).__name__)
            self._send_json(500, {"success": False, "message": "日志读取失败"})

    def _handle_logs_delete(self):
        try:
            body = self._read_json_body()
            profile_id = validate_profile_id(body.get("profile_id"))
            ids = body.get("game_ids") or []
            if not isinstance(ids, list):
                raise ValueError("game_ids 必须是数组")
            removed = self._log_store().delete(profile_id, ids, delete_all=body.get("all") is True)
            self._send_json(200, {"success": True, "removed": removed})
        except json.JSONDecodeError:
            self._send_json(400, {"success": False, "message": "请求体不是合法JSON"})
        except ValueError as exc:
            self._send_json(400, {"success": False, "message": str(exc)})
        except OSError as exc:
            logging.getLogger(__name__).error("删除对局日志失败: %s", type(exc).__name__)
            self._send_json(500, {"success": False, "message": "删除失败"})

    def _saved_ai_key(self, body):
        """局内调整 AI 时 Key 可留空：按 game_id + 座位取服务器上已保存的 Key（不回传）。"""
        server = ACTIVE_SERVER
        game_id = str(body.get("game_id") or "")
        if server is None or not game_id:
            return ""
        engine = server.engines.get(game_id)
        if engine is None or engine.game_config.get("profile_id") != body.get("profile_id"):
            return ""
        try:
            player_id = int(body.get("player_id"))
        except (TypeError, ValueError):
            return ""
        player = next((p for p in engine.game_state.players if p.id == player_id and p.is_ai), None)
        return str((player.ai_config or {}).get("api_key") or "") if player is not None else ""

    def _handle_list_models(self):
        try:
            body = self._read_json_body()
        except json.JSONDecodeError:
            self._send_json(400, {"success": False, "message": "请求体不是合法JSON"})
            return
        api_key = str(body.get("api_key") or "").strip() or self._saved_ai_key(body)
        try:
            result = list_models(str(body.get("provider") or ""), body.get("api_url"), api_key)
        except ModelListError as exc:
            self._send_json(200, {"success": False, "message": str(exc)})
            return
        except Exception as exc:  # 不把 Key 或请求细节写进日志
            logging.getLogger(__name__).error("拉取模型列表失败: %s", type(exc).__name__)
            self._send_json(200, {"success": False, "message": "拉取失败，请手动填写模型名"})
            return
        self._send_json(200, {"success": True, **result})

    def _handle_connection_test(self):
        """用与对局相同的聊天端点做一次小请求，只回传安全的诊断。"""
        try:
            body = self._read_json_body(max_bytes=16_000, require_object=True)
            provider = str(body.get("provider") or "openai").strip()
            model = str(body.get("model") or "").strip()
            api_key = str(body.get("api_key") or "").strip() or self._saved_ai_key(body)
            api_url = str(body.get("api_url") or "").strip()
            if not api_key or not model:
                raise ValueError("请先填写 API Key 和模型名称")
            if api_url:
                parts = urlsplit(api_url)
                if parts.scheme not in ("http", "https") or not parts.netloc:
                    raise ValueError("API 地址必须以 http:// 或 https:// 开头")
            content = asyncio.run(AIGateway(timeout=12).call_ai(
                provider=provider, model=model, api_key=api_key, base_url=api_url or None,
                messages=[{"role": "user", "content": "连通性测试。请只回复 OK。"}],
            ))
            if not str(content or "").strip():
                raise ValueError("接口返回了空内容；该模型可能不支持当前聊天接口")
            self._send_json(200, {"success": True, "message": "连接成功：模型聊天接口已返回内容"})
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            self._send_json(200, {"success": False, "message": str(exc)[:160]})
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            hint = "Key 无效或没有权限" if status in (401, 403) else (
                "地址或模型不支持聊天接口" if status == 404 else
                "请求过多或额度不足" if status == 429 else "服务商拒绝了请求")
            self._send_json(200, {"success": False, "message": f"{hint}（HTTP {status}）"})
        except httpx.TimeoutException:
            self._send_json(200, {"success": False, "message": "连接超时，请检查 API 地址或中转站状态"})
        except httpx.HTTPError:
            self._send_json(200, {"success": False, "message": "无法连接到 API 地址"})
        except Exception as exc:
            logging.getLogger(__name__).warning("模型连接测试失败: %s", type(exc).__name__)
            self._send_json(200, {"success": False, "message": "接口返回格式不符合聊天接口要求"})

    def do_POST(self):
        request_path = urlsplit(self.path).path
        if request_path == "/api/ai-players/update":
            try:
                body = self._read_json_body(max_bytes=16_000, require_object=True)
                store = ACTIVE_SERVER.history if ACTIVE_SERVER is not None else GameHistoryStore(HISTORY_PATH)
                player = store.update_ai_player(body.get("profile_id"), body.get("ai_id"), name=body.get("name"),
                                                equipped_title=body.get("equipped_title"))
                self._send_json(200, {"success": True, "player": player})
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
                self._send_json(400, {"success": False, "message": str(exc) or "请求体无效"})
            except (OSError, RuntimeError) as exc:
                logging.getLogger(__name__).error("保存 AI 档案失败: %s", exc)
                self._send_json(500, {"success": False, "message": "AI 档案保存失败"})
            return
        if request_path == "/api/history/title":
            try:
                body = self._read_json_body(max_bytes=16_000, require_object=True)
                store = ACTIVE_SERVER.history if ACTIVE_SERVER is not None else GameHistoryStore(HISTORY_PATH)
                profile = store.update_profile_title(body.get("profile_id"), body.get("equipped_title"))
                self._send_json(200, {"success": True, "profile": profile})
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
                self._send_json(400, {"success": False, "message": str(exc) or "请求体无效"})
            except (OSError, RuntimeError) as exc:
                logging.getLogger(__name__).error("保存称号失败: %s", exc)
                self._send_json(500, {"success": False, "message": "称号保存失败"})
            return
        if request_path in ("/api/skins/upload", "/api/skins/select", "/api/skins/delete", "/api/skins/import-link"):
            self._handle_skins_post(request_path, parse_qs(urlsplit(self.path).query))
            return
        if request_path == "/api/models":
            self._handle_list_models()
            return
        if request_path == "/api/connection-test":
            self._handle_connection_test()
            return
        if request_path == "/api/logs/delete":
            self._handle_logs_delete()
            return
        if request_path == "/api/heroes/trial":
            scenario_id = None
            seed = None
            try:
                body = self._read_json_body(max_bytes=MAX_IMPORT_BYTES, require_object=True)
                scenario_id = body.get("scenario_id")
                seed = body.get("seed")
                trial = run_hero_trial(body, BASE_DIR)
                self._send_json(200, {"success": True, "trial": trial})
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                error = HeroTrialError("请求体不是合法JSON", scenario_id=scenario_id, seed=seed)
                self._send_json(400, {"success": False, "message": str(error),
                                      "trial": error_trial(error)})
            except (HeroTrialError, HeroImportError, ValueError) as exc:
                error = exc if isinstance(exc, HeroTrialError) else HeroTrialError(
                    str(exc) or "请求体无效", scenario_id=scenario_id, seed=seed,
                )
                self._send_json(400, {"success": False, "message": str(error),
                                      "trial": error_trial(error)})
            except Exception as exc:
                logging.getLogger(__name__).error("武将技能试运行失败: %s", type(exc).__name__)
                error = HeroTrialError("武将技能试运行失败；正式数据未变更",
                                       code="runtime_error", outcome="runtime_error",
                                       scenario_id=scenario_id, seed=seed)
                self._send_json(500, {"success": False, "message": str(error),
                                      "trial": error_trial(error)})
            return
        if request_path == "/api/heroes/preview-noname":
            try:
                from game_engine.noname_import import MAX_ZIP, preview_noname_zip
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > MAX_ZIP:
                    raise ValueError("ZIP 必须在 1 字节至 5 MB 内")
                result = preview_noname_zip(self.rfile.read(length))
                self._send_json(200, {"success": True, **result})
            except ValueError as exc:
                self._send_json(400, {"success": False, "message": str(exc)})
            except Exception as exc:
                logging.getLogger(__name__).warning("扩展预览失败: %s", type(exc).__name__)
                self._send_json(400, {"success": False, "message": "无法读取扩展 ZIP"})
            return
        if request_path in ("/api/heroes/import", "/api/heroes/import-batch"):
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > MAX_IMPORT_BYTES:
                    raise HeroImportError("请求体大小必须在 1..1000000 字节")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise HeroImportError("请求体必须是 JSON 对象")
                store = HeroPackageStore(BASE_DIR)
                result = (store.import_heroes(body.get("package"), body.get("heroes"))
                          if request_path.endswith("import-batch") else store.import_hero(body.get("package"), body.get("hero")))
                self._send_json(200, {"success": True, **result})
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._send_json(400, {"success": False, "message": "请求体不是合法JSON"})
            except (HeroImportError, ValueError) as exc:
                self._send_json(400, {"success": False, "message": str(exc)})
            except Exception as exc:
                logging.getLogger(__name__).error("导入武将失败: %s", type(exc).__name__)
                self._send_json(500, {"success": False, "message": "武将导入失败；原数据未变更"})
            return
        if request_path.startswith("/api/hero-packages/") and request_path.endswith("/enabled"):
            package_id = request_path[len("/api/hero-packages/"):-len("/enabled")].strip("/")
            try:
                body = self._read_json_body(max_bytes=64_000, require_object=True)
                result = HeroPackageStore(BASE_DIR).set_enabled(package_id, body.get("enabled"))
                self._send_json(200, {"success": True, **result})
            except (json.JSONDecodeError, HeroImportError, ValueError) as exc:
                self._send_json(400, {"success": False, "message": str(exc) or "请求体不是合法JSON"})
            except Exception as exc:
                logging.getLogger(__name__).error("切换武将包失败: %s", type(exc).__name__)
                self._send_json(500, {"success": False, "message": "武将包更新失败"})
            return
        if request_path == "/api/hero-packages/restore":
            try:
                body = self._read_json_body(max_bytes=64_000, require_object=True)
                result = HeroPackageStore(BASE_DIR).restore_backup(body.get("filename"))
                self._send_json(200, {"success": True, **result})
            except (json.JSONDecodeError, HeroImportError, ValueError) as exc:
                self._send_json(400, {"success": False, "message": str(exc) or "请求体无效"})
            except Exception as exc:
                logging.getLogger(__name__).error("恢复武将包备份失败: %s", type(exc).__name__)
                self._send_json(500, {"success": False, "message": "恢复失败；当前数据未变更"})
            return
        if request_path == "/api/heroes/convert":
            self._handle_hero_convert()
            return
        if request_path != "/api/switch_deck":
            self.send_error(404)
            return
        try:
            requested = self._read_json_body().get("deck_id")
            result = MainEngine.switch_deck(requested, BASE_DIR)
            if not result["success"]:
                self._send_json(400, {
                    "success": False, "message": f"未知牌堆ID: {requested}",
                    "active_deck": result["active_deck"], "decks": result["decks"],
                })
                return
            deck = result["deck"]
            self._send_json(200, {
                **result,
                "message": f"默认牌堆已切换为{deck.get('name')}（{deck.get('cards_count')}张），新开局生效",
            })
        except json.JSONDecodeError:
            self._send_json(400, {"success": False, "message": "请求体不是合法JSON"})
        except Exception as exc:
            self._send_json(500, {"success": False, "message": f"{type(exc).__name__}: {exc}"})

    def _handle_hero_convert(self):
        try:
            body = self._read_json_body(max_bytes=MAX_IMPORT_BYTES, require_object=True)
            source = str(body.get("text") or "").strip()
            if not source or len(source) > 20_000:
                raise ValueError("待转换文本必须为 1..20000 字符")
            api_key = str(body.get("api_key") or "").strip()
            provider = str(body.get("provider") or "").strip()
            model = str(body.get("model") or "").strip()
            if not api_key or not provider or not model:
                raise ValueError("请填写 Provider、模型和 API Key")
            prompt = (
                "将下面的三国杀武将文字转换为单个 JSON 对象。只输出 JSON，不要代码围栏。"
                "字段为 id,name,faction,title,max_hp,image,skills,worldbook。每个 skill 使用 name,description,"
                "implementation_status=data_only；不要生成 DSL，不要声称规则已实现。"
                "id 必须以 custom_ 开头，只含小写英文字母、数字或下划线，长度不超过48；"
                "faction 只能是魏、蜀、吴、群之一，sex 为 male 或 female，max_hp 为1到8的整数，skills 最多12项。"
                "worldbook 必须是对象或省略，image 留空。\n原文：\n" + source
            )
            gateway = AIGateway()
            content = asyncio.run(gateway.call_ai(
                provider=provider, model=model, api_key=api_key,
                base_url=body.get("api_url"), temperature=0.1,
                max_tokens=3000, messages=[{"role": "user", "content": prompt}],
            ))
            cleaned = str(content).strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            result = json.loads(cleaned)
            if not isinstance(result, dict):
                raise ValueError("模型返回内容不是武将JSON对象")
            skills = result.get("skills", [])
            if not isinstance(skills, list) or any(not isinstance(skill, dict) for skill in skills):
                raise ValueError("模型返回的技能格式无效")
            for skill in skills:
                skill["implementation_status"] = "data_only"
                skill.pop("dsl", None)
            HeroPackageStore(BASE_DIR)._validate_hero(result)
            self._send_json(200, {"success": True, "hero": result})
        except (ValueError, HeroImportError, json.JSONDecodeError) as exc:
            self._send_json(400, {"success": False, "message": str(exc)[:300]})
        except Exception as exc:
            logging.getLogger(__name__).warning("AI武将转换失败: %s", type(exc).__name__)
            self._send_json(502, {"success": False, "message": "AI转换失败，请检查配置或手动编辑JSON"})
async def main(*, host=None, http_port=HTTP_PORT, ws_port=WS_PORT, ready=None, stop=None):
    """Start and stop HTTP + WS together; the local app never binds a public interface."""
    from websockets.asyncio.server import serve
    global ACTIVE_SERVER
    if ACTIVE_SERVER is not None:
        raise RuntimeError("服务已经启动")
    embedded = runtime_paths.embedded()
    host = host or ("127.0.0.1" if embedded else "0.0.0.0")
    if embedded and host != "127.0.0.1":
        raise ValueError("安装版仅允许本机访问")
    if embedded and not (1024 <= http_port < 65535 and ws_port == http_port + 1):
        raise ValueError("安装版要求两个相邻的本机端口")
    origin = f"http://{host}:{http_port}" if embedded else None
    server = GameServer()
    info = MainEngine.server_info()
    httpd = ThreadingHTTPServer((host, http_port), CustomHandler)
    httpd.daemon_threads = True
    httpd.embedded_origin = origin
    thread = None
    ACTIVE_SERVER = server
    try:
        # Do not start HTTP or report readiness until both sockets have bound.
        async with serve(server.handle, host, ws_port, max_size=2**20,
                         origins=[origin] if embedded else None):
            thread = Thread(target=httpd.serve_forever, kwargs={"poll_interval": .1}, daemon=True)
            thread.start()
            print(f"\n{'=' * 50}\n  🎮 三国杀AI酒馆 P0")
            print(f"  HTTP: http://{host}:{http_port}\n  WS:   ws://{host}:{ws_port}")
            print(f"  武将数据: {info['hero_count']}将\n{'=' * 50}\n")
            if ready is not None:
                ready()
            if stop is not None:
                await stop.wait()
            else:
                await asyncio.Future()
    finally:
        try:
            if thread is not None:
                httpd.shutdown()
                thread.join()
        finally:
            httpd.server_close()
            ACTIVE_SERVER = None


if __name__ == "__main__":
    configure_logging()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n已停止")
