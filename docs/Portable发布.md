# 1.3.0 Portable 本地交付与发布计划

当前只做本地验收，不创建标签、Release 或远程附件。轻量版仍使用原 ZIP。Portable 的构建入口与轻量版 package_release.py 分离，两个下载选项各自可用。

| 下载选项 | 适合场景 | 内容 |
| --- | --- | --- |
| FireflyWorkbench-1.3.0.zip | 已有 ComfyUI 环境 | 1,306,610 字节，SHA-256 为 `726d3e54bca87e78f359f32a4734dcbbdcc839892d53f3e5d40b1375cb907961` |
| Portable 本地候选 | Windows x64、NVIDIA、空白数据盘目录 | [分卷与摘要](Portable-1.3.0/Portable.json) 和 [附件校验表](Portable-1.3.0/SHA256SUMS.txt) |

## 使用方式

1. 在 NTFS 或 exFAT 非 C 盘使用短路径，下载目录全长不超过 76 字符。建议下载前至少留出 56 GiB，完整下载后再解包至少留出 31 GiB。驱动须支持 CUDA 13。推荐 8 GiB 以上显存，实际峰值受分辨率、节点和并行程序影响。
2. 将清单、脚本和 17 个卷放在同一目录。先对照可信提交中的 SHA256SUMS.txt 核对 Install.ps1 和 CMD。清单本身的 SHA-256 由安装器固定。只检查卷可双击 Verify.cmd，解包用 Install.cmd。PS 脚本通过系统 PowerShell 5.1 运行，执行策略仅限当次进程。无需另装 7-Zip、Python、Git 或 ComfyUI。
3. 安装器检查磁盘、逐卷验 SHA-256、解出独立 ZIP 并按清单顺序流式拼接模型，再通过内置 Python 检查安装清单。全部通过后才将临时目录改名为 FireflyPortable。中断留下的 tmp-随机串 只含本次未完成的解包文件。重试前可移走，不要用它启动。已存在 FireflyPortable 时拒绝覆盖。
4. 阅读 [模型许可与第三方说明](../portable/第三方说明.md) 和随附许可，双击 Start_Portable.cmd。程序仅绑定回环地址，ComfyUI 用 18188，工作台由系统分配端口。没有外部模型目录配置，不复用其他服务。Ctrl+C 退出工作台并终止本次启动的后端。搬移时先退出，再移动完整安装目录。应用缓存和临时文件写到数据盘，操作系统、驱动和浏览器仍自行管理其缓存。
5. 下载助手 Download.cmd 预设 GitHub Release 的 v1.3.0 路径，只有发布后可用。若标签不同须重建脚本和校验表。支持 HTTPS 跳转和 curl 续传 .download，已完整的分卷仅复核。错误卷须先移走再补，离线安装不会发起下载。

## 可复核构建

构建需 Windows 自带 tar.exe、Git 工作树和 x64 Python 3.13，可用同一官方原包在空白目录解出的解释器。构建和验收分别有压缩、解包和核验副本，全流程建议预留 110 GiB 以上临时空间。所有输出目录须预先不存在。

1. 见 [输入清单](Portable-1.3.0/inputs.json)。按对应 URL 获取官方归档、SDXL Base、Illustrious、BiRefNet、FP16 重绘 UNet。将其余许可、源码、翻译模型和 wheel 按清单键名存入工作树下的 .portable。不得用现成安装目录替代官方 7z。原始轻量 ZIP 和经过验证的本地单文件重绘权重单独保留。未提供单文件的上游直链，该文件为本地转换结果。
2. 在工作树根运行以下命令。各路径变量分别指向上述解释器、官方 7z、含 checkpoints 与 background_removal 的模型目录、原始 UNet 文件、原轻量 ZIP。原图、历史和旧安装 Python 环境均不参与构建。

```powershell
$env:TMP = $env:TEMP = (Resolve-Path .portable).Path
& $py -I -B -X utf8 portable/pack.py .portable/volumes $archive $models $unet
& $py -I -B -X utf8 portable/finish.py .portable/volumes '.portable/萤火 发行' $light
& $py -I -B -S -X utf8 -m unittest discover -s tests -v
node --test tests/optimizer.cjs tests/canvas.cjs
& $py -I -B -X utf8 portable/test_portable.py
```

3. pack.py 在全新临时目录解出已锁定的官方归档，用随包 ComfyUI 键映射核对全部重绘张量。运行时只选定核心路径、官方嵌入式解释器和官方包中的依赖。模型仅按四个准确文件名和完整摘要读取。工作台仅从已核验轻量包提取指定文件，另取受控的翻译修复和启动文件。finish.py 锁定两个中间清单和对应卷，避免复用被改写的构建缓存。若重新压缩因 Python、zlib 或上游差异不匹配，先逐文件比对，再审查并更新固定值。
4. 在另一个全新目录复制成品，运行 Install.cmd。验收使用下列命令，目标须未启动过。测试会真实生成 4 张图片并关闭本次测试进程树。不要将测试运行目录或任何 .portable 缓存作为附件。

```powershell
$homeDir = '.portable/独立 验收/FireflyPortable'
& "$homeDir/python_embeded/python.exe" -I -B -X utf8 portable/live.py $homeDir
```

## 发布前必须关闭的事项

- 保留项目根 MIT、各组件原文、模型卡、修改声明和对应源码。SDXL 系列按 [Open RAIL++-M](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/blob/main/LICENSE.md) 第 5 段和附件 A 传递约束。核对 [Illustrious 的指定许可](https://huggingface.co/OnomaAIResearch/Illustrious-XL-v1.0/blob/main/README.md)、[专用重绘模型卡](https://huggingface.co/diffusers/stable-diffusion-xl-1.0-inpainting-0.1)、[BiRefNet 重封装来源](https://huggingface.co/Comfy-Org/BiRefNet)。
- 当前本地版含 Argos 1.9。原包明示 OPUS 原模型 CC BY 4.0，[Argos 软件许可](https://github.com/argosopentech/argos-translate/blob/master/LICENSE) 不能单独证明所有转换数据的再分发许可。没有补齐授权时，公开包必须移除该数据，改为由用户从上游下载并校验，重新构建和验收。此时要说明离线使用前需下载选装文件。
- 核实 [CUDA 13.0 SDK 再分发清单](https://docs.nvidia.com/cuda/archive/13.0.0/eula/index.html)、cuDNN、Intel OpenMP 等实际 DLL 与下游条款。补齐 PyAV 附带的 FFmpeg 编解码库所需对应源码、构建细节与版权文件。核对 ComfyUI、前端及动态显存库的 GPL 对应源码可获得性。未确认的二进制组件不公开转发。
- 许可处理后重新生成并独立检查所有摘要、安装和 GPU 样例。按新清单逐一选择公开附件。保持轻量 ZIP 和 Portable 两种入口，保留历史发布。等待明确发布指示，避免在 Release、PR、Git LFS 或普通 Git 对象中提前上传分卷或权重。
