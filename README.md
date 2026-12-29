# 萤火绘图台 · Firefly Drawing Panel 1.1.0

面向 Windows 的中文 ComfyUI 本地面板。选择预设、模型和画面描述即可生成单张 PNG。非 ComfyUI 官方项目，使用 Python 3.9+ 标准库与原生网页，无需 pip 或前端构建。

![萤火绘图台初版界面](docs/preview.png)

> 图为 1.0.0 模拟连接时的界面。1.1.0 增加了模型下拉框、隐私设置和历史复用。「月下流萤」是内置矢量插画。

## 第一次使用

1. 解压整个 `FireflyDrawingPanel` 到本机可写目录，例如 `G:\ComfyUI\FireflyDrawingPanel`。不要直接在 ZIP 里运行。
2. 启动自己的 [ComfyUI](https://github.com/Comfy-Org/ComfyUI)，默认地址为 `127.0.0.1:8188`。保留服务窗口，无需开放局域网。面板不会启动、修改或关闭 ComfyUI。
3. 双击 [Start_Firefly.cmd](Start_Firefly.cmd)。优先查找相邻的 Windows 便携版及常见安装位置，找不到时尝试现有的 `py -3` 和 `python`。手动启动可在此目录运行 `python -I -B -S panel.py`。
4. 在自动打开的页面点右上角连接状态，核对安装位置、解释器、端口、输出目录和节点。选模型及预设，按「开始绘图」。如未自动打开浏览器，复制面板窗口里的本机网址。再次双击同一副本会打开已运行的面板。
5. 生成后点图片放大，或点「打开输出目录」。默认原图由 ComfyUI 保存到输出根目录的 `Firefly` 子目录。退出面板可在其窗口按 Ctrl+C。

详见 [中文快速指南](快速指南.txt) 和 [更新记录](CHANGELOG.md)。

## 预设与模型

| 预设 | 默认尺寸 | 所需模型 |
| --- | --- | --- |
| 竖版插画 | 1024 × 1536 | 自带 CLIP、VAE 的兼容 checkpoint |
| 桌面壁纸 | 1536 × 960 | 同上 |
| Q 版透明 | 1024 × 1024 | 同上，另需背景移除模型及抠图节点 |

- 优先选用已安装的 `Illustrious-XL-v1.0.safetensors` 和 `birefnet.safetensors`，也可从本机 API 返回的列表选择其他模型。推荐完整 SDXL 类 checkpoint。文件名和端口信息无法证明模型架构或权重完整性。
- 提交前从 `object_info` 重新核对模型、节点输入输出及采样器选项。普通预设使用 CheckpointLoaderSimple、CLIPTextEncode、EmptyLatentImage、KSampler、VAEDecode 和 SaveImage。透明预设另需 LoadBackgroundRemovalModel、RemoveBackground、InvertMask、JoinImageWithAlpha。只缺抠图依赖时，仍可用普通预设。
- 已保存的模型从列表消失后，需要手动重新选择。面板不会下载模型或安装节点。模型及许可证请参考原始来源，如 [Illustrious XL](https://huggingface.co/OnomaAIResearch/Illustrious-XL-v1.0) 和 [BiRefNet](https://huggingface.co/Comfy-Org/BiRefNet)。

## 自定义安装与输出

通常无需配置。可在 `Start_Firefly.cmd` 旁创建 UTF-8 文件 `.firefly-local.json`，只填写需要的字段。示例使用正斜杠，重启面板生效。

```json
{
  "root": "G:/ComfyUI/ComfyUI_windows_portable",
  "output": "G:/ComfyUI/ComfyUI_windows_portable/ComfyUI/output",
  "port": 8188
}
```

- `root` 是便携版根目录或包含 `main.py` 和 `folder_paths.py` 的 ComfyUI 目录。配置仅用于识别安装和定位输出。程序只访问本机回环地址，`port` 为本机 ComfyUI 的端口号。
- `output` 填 ComfyUI 实际输出根目录的绝对路径，不加 `Firefly`。服务报告的绝对 `--output-directory`、`--base-directory` 优先。如服务只报告相对路径，请手动核对。要将原图放在 G 盘，需确保 **ComfyUI 自己** 使用 G 盘输出目录。这里的设置只帮助面板定位，不会移动文件或改写服务启动参数。
- 便携 Python 不在常见位置时，可在本项目目录打开命令提示符，执行以下两行。设置只影响当前命令窗口，JSON 和网页不能指定要执行的程序。

```bat
set "FIREFLY_PYTHON=G:\ComfyUI\ComfyUI_windows_portable\python_embeded\python.exe"
Start_Firefly.cmd
```

「另存原图」会额外复制一份 PNG。请在弹窗选择 G 盘。浏览器不支持选择文件位置时，先核对其下载设置。只需原图时，直接打开输出目录即可。

## 任务与隐私

- 同一面板目录一次跟踪一项任务。提交前记录请求编号，重复请求复用已有任务。旧版接口在只读检查阶段探测。连接中断时有限次重连，只查询已有任务，不重发绘图请求。
- 刷新或重开页面可恢复跟踪。开启本地记录时，退出再启动同一目录的面板也能恢复未完成任务。若 ComfyUI 已重启、换端口、历史消失或旧版没有返回任务编号，恢复可能失败。请核对队列、历史和输出后再「停止跟踪」。该操作不会取消任何任务。超过一小时暂停自动查询。
- 默认将上次有效草稿、任务标识和最近 12 次成功记录以**明文**存入面板目录的 `.firefly-data/state.json`，包含正反向提示词、模型、尺寸和种子。预览按需从原图读取，未复制 PNG。文件移走或服务离线时仍可复用参数。
- 「清除记录」重置草稿和历史。「隐私设置 → 关闭并清除」还会停止持久保存，偏好保留，任务和历史仅留在当前面板进程内。开启保存时清除会话历史并保存当前草稿。操作前请等待任务结束。共用电脑请关闭其他面板标签页，注意有文件读取权限的其他用户也能看到本地记录。
- 清除面板记录不会删除原图、PNG 元数据、ComfyUI 的历史或浏览器副本。分享前自行检查这些内容。面板无遥测、无外部接口。只在本机使用，不要将端口转发到公网。
- 1.0.0 没有持久化记录，升级不会导入旧浏览器内存里的任务或扫描已有图片。先让旧任务结束，保留旧目录，在新目录启动。遇到损坏或未知版本的记录会暂停保存、保留原文件并提示。先备份和核实队列，再清除或开启保存。

## 测试与打包

```sh
python -I -B -S -X utf8 -m unittest discover -s tests -v
python -I -B -S package_release.py
```

测试只使用本机临时目录、模拟回环服务与合成图片，不连接实际 ComfyUI，不使用 GPU。Windows 另测试 CMD 入口。GitHub Actions 配置了 Windows、Linux 与 Python 3.9、3.13 的测试矩阵，另用 Node 做脚本语法检查。Node 仅用于开发检查。

打包脚本只收录指定的公开文件，在项目目录生成 `FireflyDrawingPanel-1.1.0.zip`，不会覆盖已有同名文件。不要将包含本机数据的工作目录整体打包。

## 许可证

项目源码和原创演示素材采用 [MIT](LICENSE)。ComfyUI、外部模型和依赖由各自项目授权，未包含在本包中。
