// 自动生成，勿手改。来源：game_engine/protocol.py，由 scripts/gen_protocol_js.py 生成。
'use strict';
const Protocol = {
  VERSION: "1.0",
  INBOUND: {
  CREATE_GAME: "create_game",   PLAYER_ACTION: "player_action",   CHAT: "chat",   CARD_ANIMATION_DONE: "card_animation_done",   END_GAME: "end_game",   UPDATE_AI_CONFIG: "update_ai_config",   SET_TRUSTEE: "set_trustee",   PING: "ping",   SERVER_INFO: "server_info",   RESUME_GAME: "resume_game",   UPDATE_SETTINGS: "update_settings",   POST_DEATH_ACTION: "post_death_action",   SET_PAUSE: "set_pause",   LEAVE_GAME: "leave_game",   ROOM_CREATE: "room_create",   ROOM_JOIN: "room_join",   ROOM_READY: "room_ready",   ROOM_LEAVE: "room_leave",   ROOM_START: "room_start",   ROOM_RESUME: "room_resume",   ROOM_LIST: "room_list"
  },
  OUTBOUND: {
  PONG: "pong",   SERVER_INFO: "server_info",   GAME_CREATED: "game_created",   GAME_STATE: "game_state",   YOUR_TURN: "your_turn",   REQUIRE_RESPONSE: "require_response",   ACTION_RESULT: "action_result",   SELECTION_RESULT: "selection_result",   CARD_MOVED: "card_moved",   AI_ACTION: "ai_action",   CHAT: "chat",   EVENT_NOTIFICATION: "event_notification",   AI_CONFIG_UPDATED: "ai_config_updated",   TRUSTEE_STATUS: "trustee_status",   DECISION_TRACE: "decision_trace",   END_GAME_ACCEPTED: "end_game_accepted",   GAME_END: "game_end",   ERROR: "error",   GAME_RESUMED: "game_resumed",   RESUME_FAILED: "resume_failed",   COGNITIVE_NOTES: "cognitive_notes",   CHAT_REJECTED: "chat_rejected",   POST_DEATH_ACTION_RESULT: "post_death_action_result",   PAUSE_STATUS: "pause_status",   LEAVE_GAME_RESULT: "leave_game_result",   ROOM_STATE: "room_state",   ROOM_LEFT: "room_left",   ROOM_GAME_STARTED: "room_game_started",   ROOM_RESUMED: "room_resumed",   ROOM_CLOSED: "room_closed",   ROOM_LIST: "room_list"
  },
  PROVIDERS: [
  {
    "value": "qwen",
    "name": "通义千问",
    "default_model": "qwen-plus",
    "default_url": "https://dashscope.aliyuncs.com/compatible-mode/v1"
  },
  {
    "value": "deepseek",
    "name": "DeepSeek",
    "default_model": "deepseek-chat",
    "default_url": "https://api.deepseek.com/v1"
  },
  {
    "value": "openai",
    "name": "OpenAI",
    "default_model": "gpt-4o-mini",
    "default_url": "https://api.openai.com/v1"
  },
  {
    "value": "gemini",
    "name": "Gemini",
    "default_model": "gemini-2.0-flash-exp",
    "default_url": "https://generativelanguage.googleapis.com/v1beta"
  },
  {
    "value": "claude",
    "name": "Claude",
    "default_model": "claude-3-5-sonnet-20241022",
    "default_url": "https://api.anthropic.com/v1"
  },
  {
    "value": "glm",
    "name": "智谱GLM",
    "default_model": "glm-4-flash",
    "default_url": "https://open.bigmodel.cn/api/paas/v4"
  },
  {
    "value": "grok",
    "name": "Grok",
    "default_model": "grok-2-latest",
    "default_url": "https://api.x.ai/v1"
  },
  {
    "value": "doubao",
    "name": "豆包",
    "default_model": "doubao-pro-32k",
    "default_url": "https://ark.cn-beijing.volces.com/api/v3"
  }
],
};
if (typeof module !== 'undefined' && module.exports) module.exports = Protocol;
