# Android 离线测试版

Android 10（API 29）及以上，ARM64。WebView 展示本机网页；应用内置 Python 引擎，离线规则 AI 不要求模型 Key。不适配 32 位播放器。暂不面向应用商店分发。

构建需 JDK 17、Gradle 8.11.1、Python 3.12、Android SDK 35 和 build-tools 35.0.0。执行 `gradle -p packaging/android :app:assembleDebug`。产物在 `packaging/android/app/build/outputs/apk/debug/app-debug.apk`。模拟器构建额外加 `-PsanguoshaAbi=x86_64`。

验收：打开飞行模式后进大厅，不填 Key 打一整局；对局中切换横竖屏；把一局中断、强制停止并重开，确认恢复。正式版用独立应用 ID 和固定回环端口 HTTP 28888 / WS 28889，可与旧预览同时运行，不共享存档。存档在应用目录，不在安装资源中。新测试版使用 org.sanguosha.tavern.release.preview 和回环端口 38888 / 38889，能与正式版并存且不共享存档。测试证书不是正式签名，不保证不同测试构建之间能覆盖安装。卸载会删除本机存档。
