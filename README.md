# 三国杀酒馆（和LLM来局三国杀吧）

**和 AI 牌友打一局三国杀，就像和朋友同桌。**

四位 AI 牌友陪你开一局五人身份局。牌桌上，既要看谁先出手、谁在关键时刻伸手救人，也可以聊聊刚才那一手，试探彼此的立场。

想边打边聊，可以为指定席位接入LLM。AI 牌友会根据自己能看到的牌迹判断局势，也能参与席间对话。想直接开打，本地规则 AI 无需联网或配置 API Key。

![三国杀酒馆宣传图：五方交锋](docs/releases/promo-five-seats.jpg)

*《三国杀酒馆》为非官方个人项目。Windows 与 Android 安装包提供单机模式；五人联机目前仅在源码版开放实验。*

## 下载游戏

| 平台与版本 | 下载 | 安装与启动 |
| --- | --- | --- |
| Windows x64（最新正式包） | [下载 ZIP](https://github.com/a01284614505-web/sanguosha_ai_person/releases/download/v0.1.1/SanguoshaTavern-win-x64.zip) | 完整解压后启动 `SanguoshaTavern.exe`，请保留同目录文件 |
| Android 10+（最新正式包，ARM64） | [下载 APK](https://github.com/a01284614505-web/sanguosha_ai_person/releases/download/v0.1.0/SanguoshaTavern-android10-arm64.apk) | 下载安装，仅支持 ARM64 设备 |
| Android 10+（ARM64 测试版） | [新版发布说明和 APK](https://github.com/a01284614505-web/sanguosha_ai_person/releases/tag/v0.1.2-preview.1) | 可与正式版并存，使用独立存档；仅支持单机 |
| 从源码运行 | [启动命令](#从源码运行) | 用 Python 启动，再开浏览器 |

安装包内置游戏引擎，无需另装 Python。Windows 版启动后会打开默认浏览器，关闭控制台将结束本地游戏服务。Android 测试版不会覆盖正式版，也不会迁移正式版存档，无需卸载原版。

<details>
<summary>查看宣传图：一人开席</summary>

![三国杀酒馆宣传图：一人开席](docs/releases/promo-one-table.jpg)

</details>

## 游戏实拍

以下为电脑端大厅及两种牌桌配色的实机画面。「界面主题」支持浅色、深色及跟随系统；「牌桌背景」可独立切换，也可调整背景亮度。

![五人身份局大厅：选牌堆、将池和 AI 牌友](docs/screenshots/01-lobby.jpg)

![五人身份局实拍：青绿牌桌](docs/screenshots/02-table.jpg)

<details>
<summary>查看棕金牌桌实拍</summary>

![五人身份局实拍：棕金牌桌](docs/screenshots/04-table-alt.jpg)

</details>

<details>
<summary>查看设置页截图</summary>

![新版设置页：常用设置、默认牌堆、自定义世界书与折叠的工具区](docs/screenshots/03-settings.jpg)

</details>

## 游戏特色

- **能对弈，也能聊牌的 AI 牌友。** 本地规则 AI 可离线对弈。接入语言模型的席位可结合公开出牌、救援行为和可见牌迹判断局势，再从引擎提供的合法操作中选择。席间聊天可独立关闭；在线模型可能产生调用费用。
- **五人身份局。** 内置 27 名界限突破武将，支持标准（108 张）、军争（53 张）及合并（161 张）牌堆。默认从三名随机武将中选择，也可开启自由选将；自由选将不计入连胜纪录。
- **从对局到复盘。** 支持战报、托管、暂停和续局，可在大厅查看战绩、浏览图鉴或管理武将包。支持导入 JSON 武将包，由引擎校验；导入成功不代表包内所有技能均可结算。

## 架构

```text
浏览器 / Android WebView
    │ HTTP：界面、档案、图鉴等接口
    │ WebSocket：出牌指令、响应请求、牌局事件
    ▼
game_server.py
    ▼
Python 游戏引擎 (game_engine/)
    ├─ 规则、技能、合法操作、结算和存档
    ├─ 本地规则 AI：从合法菜单中选操作和目标
    └─ 可选语言模型：基于可见信息推断，仍由引擎校验结果
```

前端是原生 HTML、CSS 和 JavaScript；牌局状态与技能结算由服务端维护。Windows 用 PyInstaller 随 EXE 打包，Android 用 Chaquopy 内置 Python。两端复用同一份引擎和网页；安装版只监听本机，存档不会写进安装资源目录。

## 最近更新

- **2026-12-10 · README 更新**：更新大厅与两种牌桌配色实拍，保留设置页展示，并公开「神王降临」立绘预告。此项仅更新文档。
- **2026-12-10 · 安卓 v0.1.2-preview.1**：发布可与正式版并存的单机测试包，恢复默认牌桌素材，加入武将批量导入与无名杀 ZIP 静态预览，并修复「离间」。[发布说明](docs/releases/v0.1.2-preview.1.md)
- **2026-12-08 至 2026-12-09 · 五人联机（源码实验）**：开放自建服务器、同服公开房列表、房间密码与断线代打。空位默认由规则 AI 补齐，房主也可指定模型。安装包暂不支持连接远程房间。[联机合并记录](https://github.com/a01284614505-web/sanguosha_ai_person/pull/40) · [房间列表和模型补位](https://github.com/a01284614505-web/sanguosha_ai_person/commit/1140ddb3ae7ebdf3b56069d71fa966cbe207b945)
- **2026-12-06 · Windows v0.1.1**：恢复安装包内的默认武将立绘、牌面插画与音效。[发布说明](docs/releases/v0.1.1.md)
- **2026-12-06 · v0.1.0 正式版**：发布 Windows 与 Android 正式安装包，包含新版大厅、战报侧栏、设置页和皮肤工具，并启用专属应用图标。[发布说明](https://github.com/a01284614505-web/sanguosha_ai_person/releases/tag/v0.1.0)
- **2026-12-06 · 网页界面修复**：优化桌面端大厅布局，统一顶栏，新增战报侧栏折叠，并修复设置页布局异常。
- **2026-12-06 · 首个预览版与规则 AI 优化**：首次提供 Windows x64 与 Android 10+ 安装包。规则 AI 联合评估「杀」与出牌目标，并可在一血主公需要救援时权衡出牌、青囊与保留救援牌。[规则 AI 验收与复跑](RULE_AI.md)
- **2026-11-24 · 界面与模型战术更新**：加入席位可见牌迹、手牌概率估计及华佗、吕布、郭嘉残局回放。单步结算实验默认关闭，不用于预测整局胜率。[战术验算与残局](TACTICAL_EVIDENCE.md)
- **2026-10-23 至 2026-10-25 · 对局与界面**：重制牌桌与大厅，加入正式选将、行为账本、认知笔记、战报与皮肤页。[完整更新记录](CHANGELOG.md)

欢迎反馈模型对弈表现及不同 Android 设备上的兼容性问题。

## 皮肤前瞻：「神王降临」

「神王降临」预告立绘公开。待八人局等玩法完成后，该系列计划作为内置备选皮肤推出，与原有皮肤并存。当前安装包暂未收录。

<img src="docs/releases/god-king-teaser.jpg" alt="神王降临皮肤预告" width="400">

## 从源码运行

需要 **Python 3.11+**。在仓库根目录执行：

```sh
python -m pip install -r requirements.txt
python game_server.py
```

打开 `http://localhost:8888`。源码启动使用 HTTP 8888 与 WebSocket 8889；不要把未做访问控制的测试服务直接暴露到公网。

## 联机测试（源码实验）

联机仅支持五人身份局，真人以外的空席默认由规则 AI 补齐，房主可选择使用同一大模型配置补位。当前验证了本机双浏览器的选将、发牌、聊天、单次结束出牌和断线重连；完整牌局、Android 真机或公网部署未验证。房主断线会关闭房间；其他玩家断线后由规则 AI 代打，五分钟内可在原浏览器标签页重连并恢复席位，超时后退出真人席位、角色继续由规则 AI 控制。该实验功能暂时仅支持源码本地部署，公网部署的安全性请自行考量。

在安装 Python 3.11+ 的电脑上运行独立房间服务：

```powershell
python -m pip install -r requirements.txt
python multiplayer_server.py
```

在同一台电脑的两个独立浏览器窗口打开 `http://127.0.0.1:8888/`，一人创建房间并把房间号告诉另一人；另一人加入并准备后，由房主开局。要在可信局域网试用，可运行 `python multiplayer_server.py --host 0.0.0.0`，其他玩家打开 `http://房主局域网IP:8888/` 并输入房间号。页面使用 TCP 8888，WebSocket 使用 TCP 8889；具体网络和防火墙需允许访问。请在运行窗口按 Ctrl+C 停止服务。

局域网服务没有账户认证、连接限速或公网防护，不要直接暴露到互联网。公网使用还需要 HTTPS/WSS 代理、访问控制与防滥用措施，并经过多客户端验证。当前 Android 包的 WebView 只允许本机地址，不能直接用作远程联机客户端。详细步骤和限制见[联机测试说明](docs/联机测试说明.md)。

跑回归测试：

```sh
python -m pip install -r requirements-dev.txt
python scripts/verify_project.py
```

更多资料：[常用命令](COMMANDS.md) · [详细架构](ARCHITECTURE.md) · [技能 DSL](SKILL_DSL.md) · [安装包构建](packaging/README.md) · [开发路线图](ROADMAP.md)

## 皮肤来源和授权

- **链接目录。** 皮肤页的候选来自[无名杀固定的历史提交](https://github.com/libccy/noname/tree/c9f9424eff49d7f5deacbe5e3dad76c0c0fb6a03/image/skin)，需自行下载缓存。本仓库目录保存来源链接和文件校验值，不随安装包分发这些候选图片。预览、选择或主动点「一键下载全部皮肤」时，游戏才通过指定来源下载并缓存在当前游戏服务器；本地单机版就缓存在这台设备上。联网受限时可能下载失败，已选皮肤不会被批量下载替换。
- **自定义导入。** 在武将的皮肤面板可上传本地 PNG、JPEG、WebP，也能粘贴公开的 GitHub 原图链接。链接导入会下载图片，只作为该档案的皮肤使用；请只导入你有权使用的图片。其他网站可先保存获准使用的图片，再从本地导入。
- **授权边界。** 上游根目录有 [GPL-3.0 文件](https://github.com/libccy/noname/blob/c9f9424eff49d7f5deacbe5e3dad76c0c0fb6a03/LICENSE)，以及一些贴吧资源。链接和缓存不等于取得授权，也不意味着图片可以商用或再分发。角色和素材的相关权利归其各自权利人；本项目与官方无关。
- **随包的默认立绘、牌图和音频。** 仓库里的默认立绘、42 张牌面插画（部分由 gpt-image-2-5 绘制）和音效是项目自带资源，逐项授权没有核清；Windows v0.1.1 与 Android v0.1.2-preview.1 恢复随包提供这些资源，用于替代纯文字占位。它们和只提供下载链接的候选皮肤分开管理：候选皮肤按需下载，默认资源随包分发，仅用于本机离线游玩，不提供导出或再分发。
