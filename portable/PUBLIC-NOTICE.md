# 萤火工作台 1.3.1 Public Portable · 本地优先

Windows x64，需要支持 CUDA 13 的 NVIDIA 驱动。Lite 1.3.1 供已有运行环境的用户使用。本版只发布应用和安装器。完整安装需 v1.3.0 的 13 个模型卷及约 1.93 GiB 上游组件。优先核对已有文件，缺少部分联网下载。只更新应用时复用已信任的旧服务。初始化完成后双击 FireflyPublic 内 Start_Portable.cmd 即可离线运行。

## 随包内容和约束

- 萤火工作台和安装脚本采用项目 MIT，Copyright (c) 2026 sanctz-git。原文见 LICENSE。此授权只覆盖项目自身代码。
- Stability AI SDXL Base 1.0、OnomaAI Illustrious XL v1.0 及本地 SDXL Inpainting 0.1 组合模型适用 CreativeML Open RAIL++-M。随附 OpenRAIL.md 全文，包含第 5 段和附件 A。其全部使用限制是本发行版模型使用和分发协议的强制条款。使用者须遵守，转发者须保留许可、原始归属和修改说明，向后续使用者告知并以可执行条款传递限制。不同意请勿使用或分发这些模型。
- 前两个模型权重保持原样。专用重绘文件由萤火工作台本地组合，将 Diffusers 团队 SDXL Inpainting 0.1 FP16 UNet 映射到 ComfyUI 键名，使用 SDXL Base 的 CLIP 与 VAE，无权重运算。保留来源及同名 NOTICE。请阅读随附模型卡的研究用途说明。
- BiRefNet 采用 Comfy-Org 对 ZhengPeng7/BiRefNet 的重封装，权重未改。MIT，Copyright (c) 2024 ZhengPeng，见 BiRefNet-LICENSE。四份模型卡、来源和实际文件摘要分别保存在应用包 ThirdParty 和 Public-Portable.json。

## 由用户从上游下载的文件

- [ComfyUI Windows NVIDIA v0.50.0](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.50.0)，含嵌入式 Python 3.13.14 和 GPU 组件。适用 [ComfyUI GPLv3](https://github.com/Comfy-Org/ComfyUI/blob/v0.50.0/LICENSE)、[Python 许可](https://docs.python.org/3/license.html) 和各依赖条款。
- [Argos 中译英 1.9](https://github.com/argosopentech/argospm-index) 仅在本机提取推理文件、README 和元数据。保留 OPUS-MT 作者 Jörg Tiedemann、Santhosh Thottingal 归属及[原模型 CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。不将 Argos 软件许可视为转换包的转授权。
- PyPI 的 [CTranslate2 4.9.5](https://pypi.org/project/ctranslate2/4.9.5/) 主项目 MIT，[SentencePiece 0.2.2](https://pypi.org/project/sentencepiece/0.2.2/) 主项目 Apache-2.0。仅安装所列 Windows x64 CPython 3.13 wheel。
- 上述依赖中的 [CUDA](https://docs.nvidia.com/cuda/archive/13.0.0/eula/index.html)、[cuDNN](https://developer.download.nvidia.com/compute/cudnn/redist/cudnn/LICENSE.txt)、[Intel 运行库](https://www.intel.com/content/www/us/en/developer/articles/license/end-user-license-agreement.html)、[FFmpeg 及编解码器](https://ffmpeg.org/legal.html) 等组件按上游各自条款使用。请自行核对适用资格和限制。缓存、解包目录和安装结果仅供本机使用，切勿作为本项目的公开附件。
