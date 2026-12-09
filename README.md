# 三国杀酒馆（重磅：联机玩法已开启！）

想打三国杀，但凑不齐人？和规则ai玩，嫌它们不像人？填入你的key，选个武将，直接开始！席间聊天功能：体验边玩边和ai聊天的乐趣！（仅支持LLM模式）

（对游玩体验有疑虑？使用规则ai开始。注意：请在设置页中修改出牌时间，否则会因规则ai速度问题影响体验）

这是非官方个人项目。当前已升级五人局联机，尚处于源码实验阶段，使用限制见下文。

## 下载就能开玩（请确保您有一个浏览器，当然这是废话）

| 版本 | 下载 | 怎么打开 |
| --- | --- | --- |
| Windows x64（最新正式包） | [下载 ZIP](https://github.com/a01284614505-web/sanguosha_ai_person/releases/download/v0.1.1/SanguoshaTavern-win-x64.zip) | 完整解压，双击 `SanguoshaTavern.exe`；保留同目录文件 |
| Android 10+（最新正式包，ARM64） | [下载 APK](https://github.com/a01284614505-web/sanguosha_ai_person/releases/download/v0.1.0/SanguoshaTavern-android10-arm64.apk) | 下载安装；仅支持64位 |
| 从源码运行 | [启动命令](#从源码运行) | 用 Python 启动，再开浏览器 |

两个包都内置引擎，默认使用8888端口。不用另装 Python。Windows 解压后打开默认浏览器，关掉控制台会停止游戏服务；Android 正式版可与旧预览版同时安装，旧存档仍留在预览版。查看 [v0.1.1 发布说明](https://github.com/a01284614505-web/sanguosha_ai_person/releases/tag/v0.1.1)、[下载校验和](https://github.com/a01284614505-web/sanguosha_ai_person/releases/download/v0.1.1/SHA256SUMS.txt) 或 [旧预览版](https://github.com/a01284614505-web/sanguosha_ai_person/releases/tag/v0.1.0-preview.1)。这些正式下载包尚不包含下文的联机实验功能；本次联机测试版不作为正式发行，也没有创建新的 Release。

![三国杀酒馆单机正式版 · Windows / Android](docs/releases/release-cover.png)

## 游戏预览（仅为测试机参考，您有更多ui可以选择）

![五人身份局：四个 AI 座位、自己的手牌、装备区和出牌阶段](docs/screenshots/02-table.jpg)

*一局实际启动的规则 AI 对局：孙权在出牌阶段，其他四席的手牌和未亮身份保持隐藏。*

<details>
<summary>查看大厅截图</summary>

![游戏大厅：称呼、牌堆、将池和身份卡设置](docs/screenshots/01-lobby.jpg)

*开局前可以选牌堆、将池和身份卡。两张都是实际网页画面，用无立绘的测试环境拍摄。*

</details>

<details>
<summary>查看设置页截图</summary>

![新版设置页：常用设置、默认牌堆、自定义世界书与折叠的工具区](docs/screenshots/03-settings.jpg)

</details>

## 我可以玩什么？（注意这个是简略介绍）
- **五人身份局**：内置界限突破 27 将；可选标准 108 张、军争 53 张或合并 161 张牌堆。默认随机3张选将，也能开启自由选将（在这个模式下，您的胜利将不计入连胜）。
  （武将太少？支持导入json格式武将包，由引擎判定合法性）
- **两种 AI**：规则 AI 在本地作决定，适合不开网直接玩。配置模型以后，该座位可根据公开出牌、救援和可见牌迹推断局势，并选择引擎给出的合法操作。席间聊天也可以关闭；使用在线模型可能产生费用，具体消耗以对局为准。
- **对局工具**：可看战报、托管、暂停或续接对局；大厅可以看战绩、浏览图鉴和管理武将包。导入武将不代表导入的每项技能都可结算。
- *更多功能？获取体验！*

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
- **2026-12 · v0.1.0 正式版**：新版大厅、战报、设置和皮肤工具随 Windows 和安卓包（新版更新构建后推送）一起提供；两端换上专属应用图标。[发布说明](https://github.com/a01284614505-web/sanguosha_ai_person/releases/tag/v0.1.0)
- **2026-12 · 网页界面修复**：电脑版大厅布局优化、统一顶栏，战报侧栏可收起；修复设置页错乱问题。
- **2026-12 · 首个预览版与规则ai算法优化**：加入 Windows x64 与 Android 10+ 安装包；离线规则 AI 开始一起衡量「用哪张杀、打谁」，并在一血主公需要救援时比较出牌、青囊和留牌（以开发中提出的华佗残局为例）。[规则 AI 验收与复跑](RULE_AI.md)
- **2026-11 · Ui与LLM算法优化**：ui优化，加入席位可见牌迹；LLM算法预览版全面更新（详见具体文档）：手牌概率和华佗／吕布／郭嘉残局回放。另有默认关闭的单步结算实验，暂无整局胜率预测。[战术验算与残局](TACTICAL_EVIDENCE.md)
- **2026-10 · 对局与界面**：ui重构，重做牌桌和大厅，补上正式选将、行为账本、认知笔记、战报（对局日志）与皮肤页。[完整更新记录](CHANGELOG.md)

其他模式还没开放。真实模型能打多强、安卓版在不同设备上的兼容性问题，由于环境和预算有限，期待您的反馈。

## 从源码运行

需要 **Python 3.11+**。在仓库根目录执行：

```sh
python -m pip install -r requirements.txt
python game_server.py
```

打开 `http://localhost:8888`。源码启动使用 HTTP 8888 与 WebSocket 8889；不要把未做访问控制的测试服务直接暴露到公网。

## 联机测试（源码实验）

联机仅支持五人身份局，真人以外的空席默认由规则 AI 补齐，房主可选择使用同一大模型配置补位。当前验证了本机双浏览器的选将、发牌、聊天、单次结束出牌和断线重连；完整牌局、Android 真机或公网部署未验证。房主断线会关闭房间；其他玩家断线后则由设置好的托管 AI 托管，五分钟内可在原浏览器标签页重连并恢复席位，超时后退出真人席位、角色继续由规则 AI 控制。该实验功能暂时仅支持源码本地部署，公网部署的安全性请自行考量。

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

- **链接目录，非打包素材** 皮肤页的候选来自[无名杀固定的历史提交](https://github.com/libccy/noname/tree/c9f9424eff49d7f5deacbe5e3dad76c0c0fb6a03/image/skin)，需自行下载缓存。本仓库目录保存来源链接和文件校验值，不随安装包分发这些候选图片。预览、选择或主动点「一键下载全部皮肤」时，游戏才通过指定来源下载并缓存在当前游戏服务器；本地单机版就缓存在这台设备上。联网受限时可能下载失败，已选皮肤不会被批量下载替换。
- **自己导入。** 在武将的皮肤面板可上传本地 PNG、JPEG、WebP，也能粘贴公开的 GitHub 原图链接。链接导入会下载图片，只作为该档案的皮肤使用；请只导入你有权使用的图片。其他网站可先保存获准使用的图片，再从本地导入。
- **授权边界。** 上游根目录有 [GPL-3.0 文件](https://github.com/libccy/noname/blob/c9f9424eff49d7f5deacbe5e3dad76c0c0fb6a03/LICENSE)，以及一些贴吧资源。链接和缓存不等于取得授权，也不意味着图片可以商用或再分发。角色和素材的相关权利归其各自权利人；本项目与官方无关。
- **随包的默认立绘、牌图和音频。** 仓库里的默认立绘、42 张牌面插画（部分由gpt-image-2-5绘制）和音效是项目自带资源，逐项授权没有核清；v0.1.1 起 Windows 安装包重新包含它们，否则牌桌只剩文字兜底（实在太丑了）。它们和只提供下载链接的候选皮肤分开管理：候选皮肤按需下载，默认资源随包分发，仅用于本机离线游玩，不提供导出或再分发，请自行负责。
