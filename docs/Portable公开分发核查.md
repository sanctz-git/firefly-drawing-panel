# Portable 公开分发审查（2026-12-31）

本地完整版分卷 26 个文件，23,990,845,580 字节，已完成本机完整启动和四项真实生成。保留 `.portable/萤火 发行` 及既有本地构建与验收结果；**不得将其上传为公开附件**。

## 审查结论

- Argos Translate 软件许可为 MIT/CC0，但 [模型索引](https://github.com/argosopentech/argospm-index) 提供独立数据包，未查到中译英 1.9 转换包明确允许第三方完整再分发的条款。仅有原 OPUS 权重的 CC BY 许可不足以推定转换包及所有附带内容。公开包不含 .argosmodel 或其提取的 zh_en 目录；首次由用户从索引所列上游 URL 获取，固定版本、长度及 SHA-256，保留原包 README、元数据和适用许可。
- [CUDA 13.0 EULA](https://docs.nvidia.com/cuda/archive/13.0.0/eula/index.html) 及 [cuDNN EULA](https://developer.download.nvidia.com/compute/cudnn/redist/cudnn/LICENSE.txt) 对可再分发文件及集成方式有条件。实际运行时含 cublas、cudart、cuDNN、cuFFT、CUPTI、nvperf、nvRTC、Intel OpenMP 等；CTranslate2 另有 cuDNN 和 Intel DLL。只检查 PyTorch/CT2 主项目许可证不能覆盖这些二进制。公开版不打包任何原运行时或 CT2 wheel；用户从 [ComfyUI v0.50.0 官方 Release](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.50.0) 下载完整官方 NVIDIA 便携归档，从 PyPI 下载固定 CT2 和 SentencePiece wheel。安装前显示适用条款，由具备资格的最终用户决定是否接受；不自动代表用户接受任何许可。
- [FFmpeg 官方许可说明](https://ffmpeg.org/legal.html) 要求根据实际构建和附带库落实对应源码及许可条件。本地 PyAV 19.0.2 的 av.libs 实际含 libx264、libx265、libdav1d、libvpx、libopus、libvmaf、libwebp 等 DLL。已有 FFmpeg/PyAV 原源码不能单独证明每个实际二进制的完整对应源码及许可条件均履行。公开版跟随官方 ComfyUI 原归档由用户直取，不另外重分发 PyAV/FFmpeg DLL。
- 四个已核实来源的绘图权重可按各自条款处理：SDXL Base、Illustrious XL v1.0、专用 SDXL Inpainting 组合权重须传递 [Open RAIL++-M 全文](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/blob/main/LICENSE.md)、第 5 段及附件 A 使用限制、原作者归属和修改说明；BiRefNet 以 [官方重封装模型卡](https://huggingface.co/Comfy-Org/BiRefNet) 和 MIT 许可为准。公开附件不把第三方模型标记成项目 MIT。此为技术审查，不是法律意见或绝对许可保证。

## Public Portable 目标

使用既有 `docs/Portable-1.3.0/inputs.json` 的锁定 URL/SHA-256；ComfyUI 原归档 1,970,315,900 字节，Argos 74,481,402 字节，另按实际官方 wheel 清单记录准确长度。保留 13 个绘图模型分卷（各 <2 GiB）与精简应用包、新 Public-Portable 清单和下载/安装入口。首次联网自动下载官方运行时及翻译依赖、断点续传、SHA-256 校验、隔离解包后直接启动；后续完全离线。清楚区分 Lite / Portable（首次联网初始化），不声称首次安装完全离线。不得复制本机历史、缓存、账号、私人数据或整个现有运行目录。第三方输入文件只在本地缓存，不得作为 GitHub Release 附件。构建、验收、完整性校验后才可另行发布；保留本地完整版不动。
