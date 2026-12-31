萤火工作台 1.3.0 Public Portable（Windows x64，首次需要联网）

已有运行环境可选同版本 Lite。Public Portable 包含工作台、许可及 4 个绘图模型，不含 Python、ComfyUI、翻译权重或推理二进制。请先阅读 PUBLIC-NOTICE.md、OpenRAIL.md 和各上游条款。

1. 将全部附件放在同一非 C 盘 NTFS 或 exFAT 目录，可用中文及空格，目录全长不超过 72 字符。建议从空盘开始留出 58 GiB。需要支持 CUDA 13 的 NVIDIA 驱动和含 tar.exe、curl.exe 的 Windows。建议 8 GiB 以上显存。可先用 Verify-Public.cmd 离线验卷。请从可信发布页核对校验表和脚本。
2. 双击 Install-Public.cmd。阅读条款后，只有符合条件并同意才输入 YES。缺少的模型卷或应用包会从本项目 v1.3.0 Release 补齐（需正式发布后可用）。另从 4 个固定上游地址下载约 1.93 GiB。不要单独解包 ZIP 或手动拼卷。
3. 保留窗口，首次联网下载和解包可能需数分钟。中断后重新双击原安装器，继续使用 .download 进度和已核验缓存。长度或哈希不匹配的文件会隔离为 .bad-随机串，重新下载。若持续失败，请核对网络、磁盘、Windows 版本和上游是否仍提供锁定版本。不要跳过校验。退出后可移走本次未完成的 setup-随机串 临时目录。
4. 成功后自动启动。以后使用 FireflyPublic 目录中的 Start_Portable.cmd，可断网使用。安装器拒绝覆盖已有目录。端口 18188 仅监听本机，若冲突请先确认原程序。Ctrl+C 退出。输出在 ComfyUI/output/Firefly，工作台历史保存在 Workbench 下。移动时请退出后搬移完整 FireflyPublic 目录。
5. 本地缓存位于 .public-cache-1.3.0。安装后可移走缓存和原始分卷，不影响离线启动。安装目录、缓存、日志、样图和历史都不要上传。程序临时文件及模型保存在数据盘，系统、驱动与浏览器自行管理缓存。
