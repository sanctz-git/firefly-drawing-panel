萤火工作台 1.3.1 Public Portable（Windows x64）

下载本版 12 个 Portable 附件，保留原名，放入非 C 盘的 NTFS 或 exFAT 新目录。目录全长不超过 72 个字符，可含中文和空格。对照可信发布页核验 SHA256SUMS-public.txt 及所列文件，不要解开应用 ZIP。请先阅读 PUBLIC-NOTICE.md、OpenRAIL.md 全文和上游条款。仅在符合条件并同意时输入 YES。下载源固定，未提供镜像切换。

已有旧版安装或兼容的 ComfyUI
先启动已信任的旧服务，双击 Update-Public.cmd，输入旧 FireflyPublic 或 ComfyUI_windows_portable 的完整路径。原版默认端口 18188，普通便携环境为 8188。只在新目录安装工作台，复用原解释器和运行中的服务。不迁移历史，不覆盖旧数据，也不复制模型。新任务仍使用原服务的输入、输出和队列，请勿同时在两版重复提交。旧目录须保留。只支持清单匹配的解释器和可核对绝对 main.py 路径的本机服务，其他环境请使用 Lite。

需要全新独立环境
需要支持 CUDA 13 的 NVIDIA 驱动及 Windows 自带 tar.exe、curl.exe，建议 8 GiB 以上显存。全新联网安装建议空余 60 GiB。已有全部缓存时至少预留 36 GiB 供解包和最终安装。
1. 可先双击 Verify-Public.cmd，按提示填写 v1.3.0 原始分卷目录，离线检查应用、声明与 13 卷。不要手工拼卷。
2. 双击 Install-Public.cmd，按提示填写分卷目录及四个组件所在的原 .public-cache-1.3.0 目录。没有可直接回车。安装器还会检查当前目录的分卷和 .public-cache-1.3.1 缓存。缺少时显示待下载地址和大小。模型只从本项目 v1.3.0 Release 补齐，上游组件总计约 1.93 GiB。
3. 断网后用相同参数重试。下载进度保存在新版缓存的 .download 文件。损坏的缓存隔离为 .bad-随机串，指定的外部文件保持原样。校验失败请检查空间和来源，不要跳过校验。退出后可移走本次失败的 setup-随机串 临时目录。
4. 成功后自动启动，以后使用新 FireflyPublic 内 Start_Portable.cmd。完整安装可离线运行，端口 18188，输出在 ComfyUI/output/Firefly，历史在 Workbench 下。端口占用时请核对原服务。Ctrl+C 退出。只更新应用时须先启动旧服务。

安装器不会覆盖已有 FireflyPublic。请勿公开安装目录、下载缓存、日志、历史和私人图片。
