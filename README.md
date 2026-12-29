# 萤火绘图台 · Firefly Drawing Panel

一个简洁的中文 ComfyUI 本地绘图面板。为刚入门的用户提供少量高频选项，不必每次手动连接节点。非 ComfyUI 官方项目。

![萤火绘图台界面](docs/preview.png)

> 截图为模拟连接下的实际界面，内置矢量插画不是模型生成结果。

## 特点

- 插画、16:10 壁纸、Q 版透明 PNG 三套预设。
- 正反向提示词、快捷英文词、分辨率、步数、CFG 与种子。
- 本地连接诊断、队列状态、图片预览与原始 PNG 保存。
- 不访问外部 API，不上传提示词，不自动安装节点；只连接本机 ComfyUI。
- Python 标准库和原生网页，无需额外 Python 依赖。

## 使用方法

1. 安装并启动 [ComfyUI](https://github.com/Comfy-Org/ComfyUI)，监听 `127.0.0.1:8188`。
2. 准备模型：`Illustrious-XL-v1.0.safetensors` 放在 checkpoints，使用透明预设另需 `birefnet.safetensors` 放在 background_removal（使用 ComfyUI 自带的支持节点）。
   - [Illustrious XL 模型](https://huggingface.co/OnomaAIResearch/Illustrious-XL-v1.0)
   - [BiRefNet 模型](https://huggingface.co/Comfy-Org/BiRefNet)
3. 下载或克隆本仓库，解压到任意本地目录，例如 `G:\ComfyUI\FireflyDrawingPanel`。
4. Windows 双击 `Start_Firefly.cmd`。启动器优先尝试 G 盘便携 Python，也可使用系统 Python 3.9+。
   如果不使用 G 盘，在命令行进入项目目录并运行 `python -I -B -S panel.py`。
5. 等待面板打开，选择预设及提示词后点击「开始绘图」。

模型和 ComfyUI 不在本仓库内。Windows 的「打开输出目录」按钮默认指向 G 盘便携环境的 Firefly 输出子目录；其他安装位置可自行修改 `panel.py` 的 `OUTPUT` 常量。详见 [中文快速指南](快速指南.txt)。

## 开发与验证

```sh
python -I -B -S tests/test_panel.py
```

模拟接口与 Chromium 浏览器桌面、窄屏测试通过。项目开发环境为云端 Linux，Windows 启动器、实际 GPU 出图和资源管理器交互还需在本机验证。请勿将本地服务暴露到公网。生成任务、模型耗时与显存取决于 ComfyUI 环境。

## 许可证

项目自身的源码和随附原创演示素材采用 [MIT](LICENSE)。ComfyUI、外部绘图模型及相应依赖各自遵循原项目许可证，并未在本仓库中重新分发。
