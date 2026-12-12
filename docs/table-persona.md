# 牌友性格与聊天交接

大厅的 AI 设置按本机牌友档案保存性格。复制连接配置不复制性格。局中调整只对这局生效，切换性格时丢弃仍在生成的旧台词。规则 AI 不调用聊天模型，联机补位沿用现有连接配置，默认自动分配，房间设置未增加逐席编辑。

- 自动按内部席位顺序分配八个预设。想让某位朋友换座后还保持原来的个性，在大厅选固定预设。
- 随机在开局或从其他选项切入时抽一次，席间独立，可能抽到相同预设。存档恢复沿用结果。抽签独立于洗牌随机数。
- 自定义最多 160 字。建议写具体反应，例如“被冤枉时懒得解释，谁替你说过话，下次就替他圆场”。描述作为数据传给聊天模型，不进入出牌指令。请勿填入密钥等隐私。
- 无性格关闭个性偏好，仍可正常接话。要关闭聊天请使用原有聊天开关。

## 开发入口

- game_engine/table_persona.py 定义预设、接话倾向、点名空答兜底和牌风。出牌、响应、选择都经过 ai_decision.py 的 _authoritative_situation_block。预设只提示在收益接近时取舍，未改候选分数。
- game_engine/chat_director.py 的 chat_messages 单独组装两条系统消息和一条当前桌面消息，不再复制出牌会话。输入含最近八条发言、最多两条此前与自己有关的原话、最近三件公开行为及两件较早往来。使用本局有限窗口，不做跨局记忆。观战不带活人打法。聊天纠错、预算和冷却沿用原有机制。
- parse_say 接受纯台词、新旧 JSON，过滤常见分析格式。execute 对最近六条做去重。过滤不保证能识别所有自然语言泄漏。每次发言至多一次调用，空答不重试。
- 前端共用 frontend/js/sgs_common.js 的 fillPersona。增删选项时同步 PERSONAS 和该函数。字段为 persona、persona_text，随机结果仅留在引擎和恢复快照。

## 验证

运行 `python -m pytest -q tests/test_table_persona.py tests/test_t3*.py tests/test_chat_model_config.py tests/test_t0_table_chat.py tests/test_ai_smart_p1.py tests/test_ai_smart_p3.py tests/test_global_evaluation.py tests/test_frontend_state_payload.py` 和 `python scripts/check_frontend_js.py`。

GPT-6 Luna 小样使用同一个五人桌局面，主公给二号桃，二号说欠一条命，主公追问怎么还。四次调用均成功，合计输入 2120、输出 232 tokens。冷幽默答“还命这事，得看你收不收利息。”护短答“不说下次。你有危险，我先挡，这笔账今天就还。”采样后微调了接话提示。该样本只验证单轮差异。后续实局优先观察重复梗、答非所问、承诺与后续行动的关系。
