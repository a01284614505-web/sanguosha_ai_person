# 三国杀酒馆

一个可以自己开桌的三国杀身份局。你选武将，和四个 AI 打一局：主公、忠臣、两个反贼和一个内奸，除主公外，开局不亮身份。**不用注册，不填模型 Key 也能玩。** 如果想让某个座位用语言模型，可以单独给那一席配置。

这是非官方个人项目。目前做实的是单人五人局，还没有开放好友联机房间。

## 下载试玩

| 版本 | 下载 | 怎么打开 |
| --- | --- | --- |
| Windows x64 | [下载 ZIP](https://github.com/a01284614505-web/sanguosha_ai_person/releases/download/v0.1.0-preview.1/SanguoshaTavern-win-x64.zip) | 完整解压，双击 `SanguoshaTavern.exe`；保留同目录文件 |
| Android 10+（ARM64） | [下载 APK](https://github.com/a01284614505-web/sanguosha_ai_person/releases/download/v0.1.0-preview.1/SanguoshaTavern-android10-arm64-test.apk) | 下载安装；不支持 32 位设备 |
| 从源码运行 | [启动命令](#从源码运行) | 用 Python 启动，再开浏览器 |

两个安装包都内置引擎，不用另装 Python。Windows 使用默认浏览器，关掉控制台就会停服；Android 使用内置 WebView。要验证下载或查看测试签名的说明，见 [v0.1.0-preview.1 发布页](https://github.com/a01284614505-web/sanguosha_ai_person/releases/tag/v0.1.0-preview.1)。

## 游戏截图

![五人身份局：四个 AI 座位、自己的手牌、装备区和出牌阶段](docs/screenshots/02-table.jpg)

*一局实际启动的规则 AI 对局：孙权在出牌阶段，其他四席的手牌和未亮身份保持隐藏。*

<details>
<summary>查看大厅截图</summary>

![游戏大厅：称呼、牌堆、将池和身份卡设置](docs/screenshots/01-lobby.jpg)

*开局前可以选牌堆、将池和身份卡。两张图均来自实际运行的网页，没有使用概念图。*

</details>

## 现在能玩到什么

- **五人身份局**：内置界限突破 27 将；可选标准 108 张、军争 53 张或合并 161 张牌堆。默认正式选将，也能开自由选将。
- **两种 AI**：规则 AI 在本地作决定，适合不开网直接玩。配置模型以后，该座位可根据公开出牌、救援和可见牌迹推断局势，并选择引擎给出的合法操作。席间聊天也可以关闭；使用在线模型可能产生费用。
- **对局工具**：可看战报、托管、暂停或续接对局；大厅可以看战绩、浏览图鉴和管理武将包。导入武将不代表导入的每项技能都可结算。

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

前端是原生 HTML、CSS 和 JavaScript；牌局状态与技能结算由服务端维护。Windows 用 PyInstaller 随 EXE 打包，Android 用 Chaquopy 内置 Python。两端复用同一份引擎和网页；安装版只监听本机，存档不写进安装资源目录。

## 最近更新

- **2026-12 · 首个预览版**：加入 Windows x64 与 Android 10+ 安装包；离线规则 AI 开始一起衡量「用哪张杀、打谁」，并在一血主公需要救援时比较出牌、青囊和留牌。[规则 AI 验收与复跑](RULE_AI.md)
- **2026-11 · 战术验算**：加入席位可见牌迹、手牌概率和华佗／吕布／郭嘉残局回放。另有默认关闭的单步结算实验，不是整局胜率预测。[战术验算与残局](TACTICAL_EVIDENCE.md)
- **2026-10 · 对局与界面**：重做牌桌和大厅，补上正式选将、行为账本、认知笔记、战报与皮肤页。[完整更新记录](CHANGELOG.md)

其他模式虽有部分规则或原型，暂未作为成熟玩法开放；真实模型的整局强度和 Android 不同设备上的渲染表现仍待进一步验证。

## 从源码运行

需要 **Python 3.11+**。在仓库根目录执行：

```sh
python -m pip install -r requirements.txt
python game_server.py
```

打开 `http://localhost:8888`。源码启动使用 HTTP 8888 与 WebSocket 8889；不要把未做访问控制的测试服务直接暴露到公网。

跑回归测试：

```sh
python -m pip install -r requirements-dev.txt
python scripts/verify_project.py
```

更多资料：[常用命令](COMMANDS.md) · [详细架构](ARCHITECTURE.md) · [技能 DSL](SKILL_DSL.md) · [安装包构建](packaging/README.md) · [开发路线图](ROADMAP.md)

## 关于素材

本项目用于个人学习和娱乐，与官方游戏无关。三国杀相关角色、卡牌、牌图和音频的权利归其各自权利人；本项目不另行授予第三方素材许可。
