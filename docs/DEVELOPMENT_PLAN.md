# 下一阶段跨平台协作开发计划

基线：main @ d973691635a3fc4916646f050dfe90d14637430c（已核对源码、提交及现有测试）。本文件为可领取的短期施工台账，长期路线仍见 ROADMAP.md。本提交只制定计划，不宣称新功能完成。

## 1. 基线与目标

- 40d4584/4f7ce83 已合并和发布 Windows x64 与 Android 10+ ARM64 preview.1；实际发布说明仅确认 Windows 两回合、Android 构建签名架构检查，不能当作手机实机完整局通过。
- d973691 已修改大厅、战报侧栏、设置主题、皮肤入口及批量缓存、公开 GitHub 图链导入；有 ui_layout_check.cjs、test_skin_links.py、test_skin_api.py。后续任务是验证、补漏并让两个安装包包含这些改动，不重新设计已完成功能。
- game_server.py 的 GameServer.viewers 是 game_id→单个 ws，do_create/do_resume 和 _viewer_player_id 仍是单人适配；test_multiplayer_viewpoints.py 已覆盖引擎视角/输入约束，不等于真实多人联网完成。
- 离线 AI 已有杀/目标组合和主公救援资源保留；local_tactical_simulation.compare 是有界单步抽样比较、默认关闭，并非整局胜率或多步规划。保留 Python 引擎及 LLM 主线，不把算法重构当作发布前置。
- 规则版本为十周年电脑端界限突破；未核实的逐技规则不能用其他版本代替。优先五人身份局稳定，兼顾已有八人/2v2/斗地主。

难度：S=局部修补/文档，M=单模块及回归，L=多模块/状态机，XL=跨协议/算法实验，需要拆分审查。优先级 P0=下一包必需，P1=核心下一阶段，P2=后续。状态初始为待领取（已有实现标明验收性质）。

## 2. 前端工作流（FE）

| ID | 优先级/难度 | 工作包与范围 | 完成条件 | 依赖 |
|---|---|---|---|---|
| FE-01 | P0/M | 大厅/导航/设置回归：index.html、lobby.js、pages.css、sgs.css、settings.html、settings_page.js、global_settings.js、sgs_common.js | 1366×768、1920×1080 无无意义大块空白，首屏可开局；日志/皮肤/设置往返入口及主题持久化；旧设置项不丢失 | 基线 |
| FE-02 | P0/L | 牌桌双端：game.html、game.css、table_m4.css、table_v3.css、game_main.js、chat_panel.js | 桌面侧栏/战报切换不改变皮肤、不重置选牌；手机竖屏四对手围桌、横屏及八人不遮挡手牌/确认区；旋屏不中断请求；保留武将信息与 AI 配置入口 | 基线 |
| FE-03 | P0/M | 皮肤资产管理：skins.html、skins_gallery.js、skins.css、skin_sync.js、hero_search.js | 已有一键下载可预览数量/体积、确认网络失败提示、缓存跳过、显示失败/重试；单项图链导入与中英文模糊搜索保留正式 ID；离线显示已缓存图片 | BE-01 合同 |
| FE-04 | P1/L | 联机大厅、房号/邀请、席位类型、准备/开局、房间状态、断线提示：先新建 room 页面及 room_client.js，避免抢改 lobby.js | 两个人各用独立浏览器加入同一桌、余位由规则/配置 AI 补齐；房间状态及时同步；加入/退出错误有可读提示 | BE-02/03 协议 |
| FE-05 | P1/L | 联机牌桌视角：复用 game_main.js/ws_client.js/现有选将、响应面板 | 每个玩家只见本人的手牌、身份和待操作；旁观/托管/重连状态清晰；房主与普通席位权限不同；不自行推导可出牌 | FE-02、BE-03/04 |
| FE-06 | P2/M | 局内反馈与动效、文案、无障碍：牌面、受伤/阵亡、动画速度及低性能模式 | 不影响响应倒计时或动作确认；战报清楚、拆牌明示、日志不刷屏；低端 Android 操作不卡顿 | FE-02 |

FE-01 与 FE-02 不同时修改公共样式 sgs.css；FE-03 若需改公共导航，由 FE-01 合并。FE-04 独立文件先行，FE-05 等 FE-02 合入再触碰 game_main.js。测试脚本由 QA 单独维护。

## 3. 后端工作流（BE）

| ID | 优先级/难度 | 工作包与范围 | 完成条件 | 依赖 |
|---|---|---|---|---|
| BE-01 | P0/M | 皮肤缓存/导入稳健性：skin_store.py、skin_links.py、game_server.py 的皮肤 HTTP 处理 | 网络失败可恢复，不损坏已有缓存；校验内容、体积及支持的来源；缓存跨重启保留；不自动分发新增未确认授权资产 | 基线 |
| BE-02 | P1/L | 房间/席位领域模型，优先新建 room_registry.py；复用 seats.py、mode_registry.py、config_validator.py | 房间生命周期、独立真人/AI 席位、准备、房主授权、满员/重复加入/取消；明确有权限的服务端连接身份；单机创建不受影响 | 基线 |
| BE-03 | P1/XL | 多连接服务端适配，GameServer.do_create/do_resume/dispatch/_forward/_viewer_player_id/_client_state，protocol.py→gen_protocol_js.py | 对每连接独立投影和发消息；真人动作绑定自身席位，拒绝越权；不把私牌、角色或模型凭据发给他人；同桌两真人独立选将和响应；保持旧单人协议可用 | BE-02 |
| BE-04 | P1/L | 多人生命周期：重连、逐席托管/离开、观战、暂停、动画 ACK、历史/恢复；recovery.py、game_history.py、main_engine.py 与服务端 | 一人断线不踢掉其余玩家；原席位重连还原 pending request；保留五分钟离席约束（具体多人语义先在协议设计确认）；动画 ACK 有界、战绩幂等 | BE-03 |
| BE-05 | P0/L | 五人规则稳定专项：main_engine.py、card_system.py、rules_engine.py、skill_manager.py、phase_controller.py | 无懈取消/空选择、濒死、拆顺、洛神、装备、弃牌、托管正常/拒绝/边界测试；避免回归已通过的取消链；逐项注明同版本证据或待核，不凭经验修改 | 基线 |
| BE-06 | P1/L | DSL 导入与认证：skill_dsl.py、skill_parity_certification.py、hero_package_store.py、hero_trial.py | 锁定/限定/主动/触发语义一致，非法描述拒绝并可解释；导入试验不污染正式将池；中英文匹配与启禁、世界书同步 | BE-05 的规则合同 |

BE-01 仅占 game_server.py 皮肤 HTTP 段，BE-03 占 GameServer 类；任何公共文件的交叉修改须在 PR 指明，BE-04 顺序接续 BE-03。BE-05 与 BE-06 按共享技能接口合同分工；禁止同时重写主引擎。

## 4. AI 算法工作流（AI，独立于发布）

| ID | 优先级/难度 | 实施范围 | 验收 | 依赖 |
|---|---|---|---|---|
| AI-01 | P1/M | 保留 rule_turn_resources.py、ai_decision.py 现有组合/救援机制；收集固定残局与种子对照，生成可重复基准 | 现有 test_rule_slash_pairs.py/test_rule_turn_resources.py 不退化；记录胜率、选择正确率、耗时和失败样本 | 基线 |
| AI-02 | P1/XL | 数学估值与多步搜索：扩展 tactical_evidence.py、local_tactical_simulation.py，先独立实现候选分支、合法状态推进、期望和风险比；明确采样信息边界 | 与旧策略同种子对照；限制分支、时间、内存；不能看到未公开手牌/身份；区分行动收益与整局胜率；默认实验开关 | AI-01 |
| AI-03 | P1/XL | 对手模型和误导策略：behavior_ledger.py、cognitive_notes.py、public_situation.py、chat_director.py；推断对手如何判断自己，再选取可行的牌局/聊天策略 | 给出可追溯的公开证据、预测与实际反应的差异；消融比较误导与非误导；不把 AI 私有推理泄露给其他席位 | AI-01/02 |
| AI-04 | P2/L | Java 离线策略实验：先定义输入为脱敏视角+合法候选、输出动作 ID/评分/耗时；单独模块及 Python 适配接口 | 证明性能收益后再考虑集成；Java 不另造规则真相源；失败/超时回退现有 Python 规则 AI，Windows/Android 离线包不因缺 JVM 失效 | AI-01/02 |
| AI-05 | P1/M | 真实模型接入、上下文和用量验收：ai_decision.py、model_catalog.py、token_usage.py、相关测试 | 区分模拟/真实 Provider；限时、降级、模型配置持久化、分座隐私；API 失败仍可离线继续 | AI-01；与 AI-02 分文件 |

## 5. 测试及发布（QA/REL）

| ID | 优先级/难度 | 范围 | 交付 |
|---|---|---|---|
| QA-01 | P0/M | 扩展 scripts/manual/ui_layout_check.cjs、browser_check.cjs；桌面、手机竖/横屏、5/8人、主题、皮肤、取消响应 | 浏览器截图、视口、控制台错误和状态断言；测试数据不依赖真实 Key |
| QA-02 | P0/L | tests/test_cancel_response.py、test_wuxie_chain.py、test_plan_a_rules.py、test_skin_api.py、test_skin_links.py、test_reconnect.py、全量 pytest | 完整局固定种子、非法操作与异常恢复；失败可复现；同版本规则证据单表 |
| QA-03 | P1/L | 独立两客户端联机测试，扩展 test_multiplayer_viewpoints.py，新增 room/重连测试 | 两真人+三 AI 完整五人局，断线/重连/离开/身份隔离/残局/并发响应，每个客户端分别核对 |
| REL-01 | P0/M | packaging/windows、packaging/android、.github/workflows/{windows-package,android-package,release-preview}.yml | FE-01/02/03、BE-01/05、QA-01/02 合并后用同一 Git SHA 构建 Windows ZIP/EXE 与 Android APK；验证包内 HTML/JS 是新版本、哈希、安装/覆盖、离线开局和完整局；Android 10 ARM64 真机报告，无法实测则显式标注 |
| REL-02 | P0/S | README.md、CHANGELOG.md、docs/releases/下一版本.md、docs/screenshots | 下载入口突出安装即玩，发布封面及真实截图，注明版本/SHA、更新、测试状态、系统要求与签名；说明上游链接提取和自定义导入的授权边界，遗留素材先记录不删除。发布封面避免使用未经确认的第三方素材 |
| REL-03 | P1/M | 联机发布配置与公网部署验收 | 本地安装仍默认仅本机监听；联机作为明确选择的功能，部署说明、连接权限、TLS、房间隔离与异常恢复验收 | 

## 6. 跨 Agent 领取与合并

1. 每个 Agent 先 pull 最新 main，读本计划和 AI_DEV_POLICY.md / ARCHITECTURE.md，创建分支 task/<ID>-<slug>；领取时在对应 PR 标题或 issue 写 ID、基线 SHA、负责人/平台、预计触及文件。不要占用别人的工作包。
2. 状态使用 待领取→进行中→待审查→已合入→已发布/已验收；PR 记录真实命令输出、变更文件、复现步骤、测试结论、未测事项、兼容影响。计划中的「完成条件」不是已完成证据。
3. 同一公共文件的修改提前协调，协议由 BE-03 统一维护，生成 protocol.js 不手写双份；引擎是唯一规则来源，服务器是消息适配，前端只展示合法动作。禁止未经同意破坏旧存档或重写历史。
4. 优先第一波并行 FE-01、FE-02、FE-03、BE-01、BE-05、AI-01、QA-01/02；REL-02 可先准备文字与封面但不能提前声称新包发布。第二波 BE-02→BE-03→BE-04，FE-04 可在合同冻结后先行、FE-05 接续；AI-02/03 独立推进。发布线不等待联机或 Java 实验。
5. 检查入口：python scripts/check_frontend_js.py；python -m pytest -q（先安装 requirements-dev.txt）；现有浏览器脚本按其环境要求执行；实际安装包用对应平台验证。每批次可独立回滚；只提交本 ID 相关文件，不提交密钥、缓存、个人存档和本地构建残留。

## 7. 发布门槛与完成定义

- Gate A：P0 修复验收通过，关键流程无阻塞；同源 Windows/Android 包、版本与 SHA 对齐。
- Gate B：新包发布说明、校验和、下载链接有效；设备未验证的项目显式标注；不可用旧包冒充本轮修复。
- Gate C：多人协议、独立视角与断线完整局通过；保留单机与旧存档兼容，才发布联机功能。
- Gate D：AI 新算法有基准、消融、预算及可回退机制，证明收益后才默认启用。
