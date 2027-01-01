# Public Portable 1.3.1 安装与分卷复用

Lite 为单个 ZIP。Portable 另有 12 个附件，包含应用包、清单、PowerShell、三个 CMD、五份说明及许可和 SHA256SUMS-public.txt。两种方式任选其一。请保留 [v1.3.0 正式版](https://github.com/sanctz-git/firefly-drawing-panel/releases/tag/v1.3.0) 的原始附件。

## 版本和来源

| 内容 | 版本 | 处理 |
| --- | --- | --- |
| 应用、安装和验证入口、声明、清单与摘要 | 1.3.1 | 重新生成小文件，应用包命名为 `Firefly-Public-1.3.1-app.zip`。发布白名单排除所有模型卷和运行缓存 |
| 四个模型、13 个原始分卷 | 1.3.0 | 保持文件名、长度、顺序、目标名、逐卷 SHA-256 和完整模型 SHA-256。共 21,258,662,380 字节，新增模型附件 0 个 |
| ComfyUI 和翻译组件 | 1.3.0 清单内锁定的上游版本 | 保留独立来源、许可确认和校验，仅缺失时联网 |

在源码目录执行 `python -I -B portable/reuse_plan.py` 输出 JSON 锁定清单。脚本只读取仓库内的元数据，核对 1.3.0 公开清单、附件白名单与原始分卷锁。它不访问网络、安装目录或权重。旧公开清单 SHA-256 为 `09d06e44717d5e6a00e528f1867eb450ea3b9688b4a12a83e271486527c09fb6`。任一模型的内容、分卷、目标或顺序发生变化时中止整套复用，单独审查变更。

## 安装

下载本版全部 12 个 Portable 附件，在非 C 盘 NTFS 或 exFAT 新目录核对摘要。路径不超过 72 字符。请先阅读 PUBLIC-README.txt、PUBLIC-NOTICE.md、OpenRAIL.md 与上游条款。仅符合条件且同意时输入 YES。未确认不会解包或下载。双击 CMD 安装成功后自动启动，以后运行新 FireflyPublic 下的 Start_Portable.cmd。

- 已有受信任的旧 FireflyPublic 或兼容的 ComfyUI_windows_portable 时，先启动原服务，双击 Update-Public.cmd 指定原目录。新工作台单独保存配置和历史，借用旧解释器、服务和可用的翻译包。端口默认分别为 18188 和 8188。启动时检查服务 main.py 绝对路径。旧服务继续管理模型、队列、输入和输出。不要搬走旧目录或同时在两版重复操作。不兼容的环境可用 Lite。
- 需要独立环境时，双击 Install-Public.cmd，填原始分卷目录及上游组件缓存目录。也可留空。先验外部来源，再查当前目录中的卷和新版缓存。逐卷检查长度与 SHA-256。只向 .public-cache-1.3.1 下载缺损项，保留 .download 进度，隔离坏缓存。按原顺序直接流式组装最终模型，不暂存整套分卷副本。新装需要最终权重空间，完整缓存时至少预留 36 GiB，无缓存建议 60 GiB。
- Verify-Public.cmd 可离线核对应用、说明与模型卷。校验失败、路径含联接点、目标已存在或磁盘不足时请按提示修复。请勿跳过校验。失败退出后可移走本次新建的 setup-随机串。不要公开任何工作目录、缓存、配置或生成内容。

### PowerShell 进阶用法

以下在附件目录运行，路径按实际情况替换。直接运行脚本只安装或核验，不自动启动。只补卷时也会先确认许可。断线后用相同参数重试。

```powershell
.\Public-Portable.ps1 -VerifyOnly -PartsDir 'D:\原分卷' -UpstreamDir 'D:\旧组件'
.\Public-Portable.ps1 -Offline -PartsDir 'D:\原分卷' -UpstreamDir 'D:\旧组件'
.\Public-Portable.ps1 -FetchPart Firefly-1.3.0-birefnet.part01
.\Public-Portable.ps1 -ReuseRoot 'D:\旧版\FireflyPublic' -ReusePort 18188
```

## 维护者复核

使用 GitHub releases/tags/v1.3.0 的 API 响应执行 `python -I -B portable/reuse_plan.py --release-json release.json`。比对正式发布状态、25 个附件的名称、长度、摘要、上传状态和固定 URL。构建前按 components.py 锁定的摘要备齐许可及模型卡文本，用 package_release.py 制作 Lite 并核对 public_build.py 中的 LIGHT_HASH。运行 `python -I -B portable/public_build.py 新附件目录 Lite路径 --build`，去掉 --build 再独立审计。请勿使用本地完整版打包脚本。
