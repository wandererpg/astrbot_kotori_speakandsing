# Voice Studio × AstrBot + NapCat AI 语音与点歌翻唱全链路方案

> **本地一体化桌面工作台（Voice Studio） × 云端轻量 QQ Bot（AstrBot + NapCat Docker） × 本地 GPU 算力（8GB 显卡友好）**
>
> 一套面向个人与多角色部署的 AI 角色语音合成与点歌翻唱完整工程方案（内置神户小鸟 V2 声线预设与森系玻璃拟态界面）：集成 **Voice Studio 无黑框本地中控台**、**内嵌 AstrBot & NapCat 管理面板**、**GPT-SoVITS v5dev 48 kHz 实时语音合成**、**RVC v2 48 kHz 翻唱与向导式模型训练**、**本地曲库智能秒传 + 云端发完即删副本**、**云端存储/日志一键安全清理** 与 **新用户 3 分钟自助绑定服务器向导**。

---

## 零、Voice Studio 一体化本地桌面软件（推荐入口）

提供 **Windows 绿色免安装版 `VoiceStudio.exe`**（前往 [GitHub Releases](https://github.com/wandererpg/astrbot_kotori_speakandsing/releases) 下载 `VoiceStudio-v2.0.0-win64.zip` 解压后直接双击运行，自带系统托盘、独立桌面窗口、单实例防多开与「安全退出中控台」按钮，**无需本机预装 Node.js 或手动配置网页环境**）；开发者也可双击源码根目录的 `Start_Voice_Studio.vbs` 启动，或通过 `python kotori_studio/build_exe.py` 从源码自行重新构建 EXE。

> 待机 0 VRAM，打开即可一站式管理全部本地算力与云端容器：

1. **新用户零门槛绑定自己的服务器**：首次在全新机器启动时，软件自动弹出「绑定我的云服务器」向导，支持**一键生成免密 Ed25519 SSH 密钥**、**测试连接并自动探测 AstrBot/NapCat Docker 容器名**、一键复制云端 `GatewayPorts` 与防火墙规则，配置仅保存于本机 `studio_data/server_config.json`（已被 `.gitignore` 严格隔离，绝不上传 GitHub）。
2. **内嵌集成 AstrBot 与 NapCat 面板**：SSH 双向隧道自动加密转发 `127.0.0.1:16185 -> 6185 (AstrBot)` 与 `127.0.0.1:16099 -> 6099 (NapCat)`，无需在云服务器公网暴露管理端口，即可直接在软件内操作两个后台，并支持一键复制 NapCat 登录 Token 与查看容器日志。
3. **实时音频监控 & 真实歌名成品库**：实时捕获 9880 说话音频与 7860 翻唱进度；自动将网易云/B站编号解析为**真实歌名与歌手**（支持行内改名与 5 秒免重跑 RVC 重混）；支持**本地曲库优先秒传**（相同曲目免下载、免分离、免推理直接上传）与**云端发完即删服务器副本**（大幅节省云服务器空间）。
4. **云端磁盘与日志安全清理**：一键扫描云端 `/tmp/gradio` 临时副本、TTS 缓存、AstrBot 临时图片、NapCat 日志缓存、Docker `*-json.log` 与 `journalctl` 归档日志，勾选后安全清理（绝不触碰配置、数据库与 QQ 登录态）。
5. **双模态向导式模型训练室（说话 + 唱歌全闭环）**：
   - **GPT-SoVITS v5 说话语音原生训练室**：支持原始干声上传 / 可选 UVR5 去伴奏提纯 → 32kHz 智能静音切片 → Faster-Whisper / FunASR 自动打标 → **带试听与星标参考音的表格化台词校对编辑器** → 8GB 显存守卫下全自动 `1a/1b/1c` 特征提取 + `SoVITS v5 LoRA` + `GPT S1` 双阶段微调与实时 Loss 曲线 → **一键注册为新角色声线并热切换生效**。
   - **RVC v2 歌唱音色向导式训练室**：支持「① 素材准备与智能体检（或 TTS 自动建库） → ② 三套场景预设一键配参 → ③ 8GB 显存守卫与实时 Loss 盯盘 → ④ 一键上架 7860 与同步云端」全闭环。

---

## 一、核心技术特性

1. **中文回复 + 纯假名日文角色语音（双气泡体验）**
   - QQ 聊天秒回中文文字，后台异步通过 LLM 翻译为**零汉字纯平假名 + 片假名日文台词**（彻底避免 Open JTalk 汉字错读，并支持在 Voice Studio「角色与词典」中热编辑词表与一键同步云端）。
   - 调用本地 **GPT-SoVITS v5dev（48 kHz，CUDA Graph + FlashAttention）**，按语义自动匹配多情绪参考干声（`daily` / `gentle` / `playful` / `tease`），紧跟中文消息下方发出日语语音；云端发送成功后立即清除服务器本地临时音频副本。
   - 自动过滤报错堆栈与 `/rvc` 点歌菜单提示，避免朗读系统提示；兼容 `astrbot_plugin_splitter` / `angel_heart` / `group_chat_plus` 等多插件生态（内置 12 秒去重）。

2. **QQ 群/私聊点歌 AI 翻唱（网易云音乐 + B 站视频/BV 号）**
   - 在 QQ 内发送 `/rvc 歌名` 或 `/rvcb 关键词/BV号` 即可全自动完成：**本地成品曲库智能检索（命中直接秒传） → 多源音频下载 → 3-Pass BS-RoFormer 人声分离 → 48 kHz RVC v2 推理 → 防削波 48 kHz 192k 混音压制 MP3 → 零 Base64 Docker 内网流式上传 QQ 文件 → 自动清理云端临时副本**。
   - 内置双音色预设（默认提供神户小鸟 V2 声线，也可在训练室上架任意自定义角色模型）：
     - `Kotori_V2_Pro.pth`（高还原，`index_rate=0.70, protect=0.38`）
     - `Kotori_V2_Soft.pth`（自然抒情，`index_rate=0.55, protect=0.42`）
   - 默认使用录音室级 **3-Pass `MSST BS-Roformer`（BS-RoFormer Viperx 1297 + DeEchoDeReverb + HP5 主唱/和声分离）**，配合 `ceiling=0.78` 防削波母带限幅与 `48 kHz 192 kbps -q:a 0` LAME 压制，彻底消除伴奏泄漏与爆音雪花噪点。

3. **8 GB 显存双服务安全共存架构**
   - `9880` 端口（GPT-SoVITS v5dev）常驻显存（~4.4 GB）保证聊天语音秒级响应。
   - `7860` 端口（RVC 翻唱 API）**待机 0 显存**：人声分离与 RVC 推理分别在独立的 Conda 子进程中顺序执行，进程退出即 100% 释放 CUDA 显存，并配全局 GPU 互斥锁与 BS-RoFormer 显存不足自动降级保护，8 GB RTX 4060 Laptop 边聊天边翻唱稳定不 OOM。

4. **安全、零依赖的免密 SSH 反向隧道**
   - 无需 Tailscale、ZeroTier 或公网开放本地推理端口；针对国内云服务器直连海外组网受限场景，直接使用 OpenSSH `ed25519` 密钥免密反向转发 + PowerShell 守护进程（断线 5 秒自动重连）。
   - 远端端口仅绑定云服务器 Docker 私有网桥 `172.17.0.1`，配合 `ufw` 仅放行 `172.16.0.0/12` 容器内网，公网完全不可访问。

---

## 二、系统架构

```mermaid
flowchart LR
    User["QQ 用户 / 群聊"] <--> NapCat["云端 NapCat (OneBot v11)"]
    NapCat <--> AstrBot["云端 AstrBot Docker 容器"]

    subgraph Cloud["云服务器 (仅内网开放 172.17.0.1)"]
        AstrBot -->|"POST /tts (纯假名日文)"| T9880["172.17.0.1:9880"]
        AstrBot -->|"Gradio /show_model & /convert"| T7860["172.17.0.1:7860"]
    end

    T9880 <==>|"SSH 反向隧道 (ed25519 免密 + 自动重连)"| L9880["本机 127.0.0.1:9880"]
    T7860 <==>|"SSH 反向隧道 (ed25519 免密 + 自动重连)"| L7860["本机 127.0.0.1:7860"]

    subgraph LocalPC["本地 Windows PC (RTX 4060 8GB)"]
        L9880 --> TTS["run_kotori_tts_api.py<br/>GPT-SoVITS v5dev 48kHz (常驻)"]
        L7860 --> RVCAPI["run_kotori_rvc_api.py<br/>Gradio 4.44.1 (待机 0 显存)"]
        RVCAPI -->|"1. 下载"| DL["rvc_audio_source.py<br/>网易云多源 / B站 DASH"]
        RVCAPI -->|"2. 子进程分离"| UVR["GPTSoVits 环境<br/>VR-HP5 / 3-Pass BS-RoFormer"]
        RVCAPI -->|"3. 子进程变声"| Applio["ApplioRVC 环境<br/>Kotori_RVC_v2_48k (RMVPE)"]
        RVCAPI -->|"4. 48kHz 混音"| Mix["HPF + 压缩 + 混响 + 软限幅 → MP3"]
    end
```

---

## 三、项目打包目录结构

本工作流整理为标准化目录 `Kotori-QQBot-Voice-Suite/`，并提供两份打包归档：
- **`Kotori-QQBot-Voice-Suite_CodeAndDocs.zip`**（~1.5 MB）：轻量完整版，包含全部源码、启动脚本、脱敏配置模板、云端补丁、上游补丁、官方文档与 4 条官方参考音频（可直接托管到 Git 仓库或迁移到新机器）。
- **`Kotori-QQBot-Voice-Suite_ModelsAndCovers.zip`**（~390 MB）：模型权重与翻唱成品备份包，包含自训练小鸟 48 kHz RVC v2 权重/索引、小鸟 V2 v5dev TTS 权重以及成品翻唱 MP3。

```text
Kotori-QQBot-Voice-Suite/
├── README.md                                  # 本项目总说明与部署使用手册
├── docs/
│   └── Kotori_Bot_Prompt_Guide.md             # 神户小鸟考据资料、语气规范、TTS友好版A/B提示词与12组范例
├── launchers/                                 # Windows 一键启动脚本（复制到工作区根目录使用）
│   ├── start_all_kotori_bot.bat               # 【推荐】一键拉起 9880 TTS + 7860 RVC + 免密 SSH 隧道
│   ├── start_kotori_tts_api.bat               # 单独启动 9880 小鸟语音 API
│   ├── start_kotori_rvc_api.bat               # 单独启动 7860 小鸟翻唱 API
│   ├── start_ssh_tunnel.bat                   # 单独启动断线重连 SSH 隧道
│   ├── start_tts_fast_kotori.bat              # 本地 GPT-SoVITS v5 快速推理 WebUI (9872)
│   ├── start_webui_kotori.bat                 # 本地 GPT-SoVITS 主控 WebUI (9874)
│   └── start_applio_kotori.bat                # 本地 Applio RVC WebUI
├── scripts/                                   # 本地核心后端与音频流水线脚本
│   ├── run_kotori_tts_api.py                  # 9880 端口 GPT-SoVITS v5dev API 封装（自动情绪映射/锁速/假名纠偏）
│   ├── run_kotori_rvc_api.py                  # 7860 端口 RVC 翻唱 Gradio API（兼容 astrbot_plugin_rvc_svc）
│   ├── rvc_audio_source.py                    # 网易云 6 源自动容灾 + B站 DASH/DURL 音频下载器
│   ├── separate_song_fast.py                  # 极速 2-Pass 分离：HP5 主唱 + DeEchoDeReverb
│   ├── separate_song_pro.py                   # 录音室 3-Pass 分离：BS-RoFormer + DeEchoDeReverb + HP5 主唱/和声
│   ├── mix_cover_pro.py                       # 48 kHz 专业混音母带脚本（离线翻唱复用）
│   ├── generate_kotori_rvc_dataset.py         # 用小鸟 v5dev 自动合成 48 kHz RVC 训练集的脚本
│   └── ssh_tunnel_watchdog.ps1                # OpenSSH 反向隧道自动重连守护脚本
├── configs/                                   # 脱敏配置模板（不含任何真实 IP、密钥或密码）
│   ├── tunnel_config.ini.example              # SSH 隧道配置模板
│   ├── tts_infer.yaml                         # GPT-SoVITS v5dev 小鸟 V2 推理配置
│   ├── astrbot_plugin_GPT_SoVITS_config.example.json  # AstrBot TTS 插件推荐配置
│   └── astrbot_plugin_rvc_svc_config.example.json     # AstrBot RVC 点歌插件推荐配置
├── cloud_patches/                             # 云端服务器与 AstrBot 容器补丁
│   ├── astrbot_plugin_GPT_SoVITS/main.py      # 中文保底 + 纯假名日文语音 + 报错/点歌菜单过滤补丁
│   ├── astrbot_plugin_rvc_svc/main.py         # OneBot 立体声 MP3 文件直发补丁（避免 QQ 60s 语音超时掉线）
│   ├── setup_cloud_server.sh                  # 云服务器 sshd GatewayPorts + 公钥 + ufw 内网白名单一键脚本
│   └── deploy_cloud_patches.sh                # 一键将定制 main.py 备份并部署进 AstrBot 容器
├── upstream_patches/
│   └── gpt_sovits_v5_and_pt27.patch           # 上游 RVC-Boss/GPT-SoVITS 补丁（补齐 v5dev 选项 + PyTorch 2.7 兼容）
└── references/
    └── kotori_references/                     # 4 条官方干声参考音频（daily/gentle/playful/tease）及精确日文台本
```

---

## 四、从零部署与复现指南

### 1. 硬件与基础依赖
- **本地 PC**：Windows 10/11 + NVIDIA GPU（推荐 ≥ 8 GB 显存，实测 RTX 4060 Laptop 8GB）、Anaconda/Miniconda、Git、`ffmpeg` / `ffprobe`（加入系统 `PATH`）、Windows 自带 OpenSSH 客户端。
- **云服务器**：已部署 Docker 版 **AstrBot（v4.x） + NapCat（OneBot v11）**，具备 SSH 权限。

### 2. 本地双 Conda 环境搭建（强制隔离防依赖冲突）

本工作流将 **GPT-SoVITS v5** 与 **Applio RVC v2** 拆分为两个独立 Conda 环境（两者对 `numpy` / `transformers` / `gradio` 版本要求不同）：

```powershell
# 1) 克隆主仓库（默认工作目录假设为 <项目根目录>）
cd <项目根目录>
git clone https://github.com/RVC-Boss/GPT-SoVITS.git
git clone https://github.com/xyer2233-svg/Rewrite-Kotori-GPT-SoVITS-v5.git
git clone https://github.com/IAHispano/Applio.git Applio-RVC

# 2) 创建 GPTSoVits 环境（Python 3.12 + PyTorch 2.7.1 cu128 + FlashAttention 2.8.3 + Gradio 4.44.1）
conda create -n GPTSoVits python=3.12 -y
conda activate GPTSoVits
cd <项目根目录>\GPT-SoVITS
pip install torch==2.7.1 torchaudio==2.7.1 --index-url https://download.pytorch.org/whl/cu128
pip install -r extra-req.txt --no-deps
pip install -r requirements_py312_win_cu128_overseas.txt
# 应用上游补丁（添加 v5dev/v5turbo 选项 + 修复 PyTorch 2.7 UVR5 torch.load weights_only=False）
git apply <项目根目录>\Kotori-QQBot-Voice-Suite\upstream_patches\gpt_sovits_v5_and_pt27.patch

# 3) 创建 ApplioRVC 环境（Python 3.12 + PyTorch cu128 + RMVPE + ContentVec）
conda create -n ApplioRVC python=3.12 -y
conda activate ApplioRVC
cd <项目根目录>\Applio-RVC
pip install -r requirements.txt
python core.py prerequisites --pretraineds-hifigan --models --no-exe
```

> **为什么 7860 翻唱 API 运行在 `GPTSoVits` 环境（Gradio 4.44.1）而非 `ApplioRVC`（Gradio 6.x）？**
> 经实测，Gradio 4.44.1 服务端同时兼容 `gradio_client 1.x` 和 `2.x`；而 Gradio 6.x 会导致部分 `gradio_client 1.x` 报错。由 `GPTSoVits` 环境承载 Gradio 服务端、再通过子进程分别调用 `GPTSoVits`（UVR5）和 `ApplioRVC`（RVC 推理），既保证协议 100% 兼容，又能让显存随子进程退出彻底清零。

### 3. 模型权重就位
- **底模（自行按上游仓库说明下载，不包含在压缩包内）**：
  - `GPT-SoVITS/GPT_SoVITS/pretrained_models/`：`gsv-v5-pretrained/{s2Gv5dev.pth,s2Gv5turbo.pth,vocoder.pth}`、`gsv-v4-pretrained/vocoder.pth`、`chinese-hubert-base`、`chinese-roberta-wwm-ext-large`、`s1v3.ckpt`、`sv/pretrained_eres2netv2w24s4ep4.ckpt`
  - `GPT-SoVITS/tools/uvr5/uvr5_weights/`：`model_bs_roformer_ep_317_sdr_12.9755.{ckpt,yaml}`、`VR-DeEchoDeReverb.pth`、`HP5_only_main_vocal.pth`
- **小鸟专属模型与参考音频（可直接从 `ModelsAndCovers` 包或 `Rewrite-Kotori-GPT-SoVITS-v5` Releases 解压）**：
  - `GPT-SoVITS/GPT_weights_v5dev/kotori_v2_v5-e15.ckpt`
  - `GPT-SoVITS/SoVITS_weights_v5dev/kotori_v2_v5_e4_s152_l32.pth`
  - `GPT-SoVITS/kotori_references/`（4 条 `.wav` + `.ja.txt`）
  - `GPT-SoVITS/GPT_SoVITS/configs/tts_infer.yaml`（复制自本包 `configs/tts_infer.yaml`）
  - `Kotori_RVC_v2_Model/Kotori_RVC_v2_48k_250e_9250s.pth` 与 `Kotori_RVC_v2_Model/Kotori_RVC_v2_48k.index`

### 4. 配置 SSH 免密反向隧道
1. 在本地 PowerShell 生成专用无口令密钥（用于自动重连）：
   ```powershell
   ssh-keygen -t ed25519 -N '""' -C "kotori-rtx4060-tunnel" -f "$env:USERPROFILE\.ssh\voice_studio_ed25519"
   Get-Content "$env:USERPROFILE\.ssh\voice_studio_ed25519.pub"
   ```
2. 复制 `configs/tunnel_config.ini.example` 为工作区根目录的 `tunnel_config.ini`，填入云服务器 IP、`SERVER_USER` 和 `SSH_KEY` 路径。
3. 将 `cloud_patches/setup_cloud_server.sh` 上传到云服务器并执行（把上面输出的公钥作为第一个参数传入）：
   ```bash
   bash setup_cloud_server.sh "ssh-ed25519 AAAA... kotori-rtx4060-tunnel"
   ```
4. 在本地验证免密连通：
   ```powershell
   ssh -i "$env:USERPROFILE\.ssh\voice_studio_ed25519" -o BatchMode=yes root@你的服务器IP "echo OK"
   ```

### 5. 云端 AstrBot 插件安装与配置
1. **安装两款插件**（在 AstrBot 面板 → 插件市场，或通过 GitHub 链接安装）：
   - TTS 语音插件：**Zhalstar 的 `astrbot_plugin_GPT_SoVITS`**（注意勿与旧版 `astrbot_plugin_GPT-SoVITS` 混装）
   - RVC 点歌插件：**`CCYellowStar2/astrbot_plugin_rvc_svc`**
2. **导入配置**：
   - TTS 插件参考 `configs/astrbot_plugin_GPT_SoVITS_config.example.json`：
     - `client.base_url = http://172.17.0.1:9880`，`timeout = 60`
     - `auto.only_llm_result = false`，`tts_prob = 1.0`，`max_msg_len = 300`
     - `default_params.ref_audio_path = daily`（本机服务端会自动剥离 `/AstrBot/` 前缀并强制匹配准确日文参考台词）
   - RVC 点歌插件参考 `configs/astrbot_plugin_rvc_svc_config.example.json`：
     - `rvc_base_url = http://172.17.0.1:7860/`（**末尾必须带 `/`**）
     - `default_api = netease`（**强烈建议用直连官方接口 `netease`**，第三方镜像 `163api.qijieya.cn` 易 502）
     - `separator_model = VR-HP5 (默认)`，`inference_timeout = 300`，`music_card = false`（无 `ark_key` 时直发语音）
     - `rvc_models_keywords` 添加：
       - `Kotori_V2_Pro.pth|||神户小鸟(高还原)`
       - `Kotori_V2_Soft.pth|||神户小鸟(自然抒情)`
3. **部署云端插件定制补丁（纯假名日文双气泡 + 翻唱 MP3 文件直发）**：
   ```bash
   bash cloud_patches/deploy_cloud_patches.sh <你的AstrBot容器名>
   ```
   - `astrbot_plugin_GPT_SoVITS/main.py`：保留中文回复 + 后台自动译成零汉字纯假名日文小鸟语音 + 跳过报错和点歌菜单提示。
   - `astrbot_plugin_rvc_svc/main.py`：OneBot（NapCat）下将整首翻唱以 **48 kHz 立体声 MP3 文件**（`upload_private_file` / `upload_group_file`）直接发送，彻底规避 QQ 60 秒语音气泡超时与 NapCat 卡死掉线问题。
4. **导入神户小鸟人设（可选）**：
   - 打开 `docs/Kotori_Bot_Prompt_Guide.md`，将 **版本 A（TTS 友好版）** 粘贴到 AstrBot 面板 → 人格管理中新建「神户小鸟」。

---

## 五、日常使用说明

### 1. 一键启动本地算力与隧道
双击 **`start_all_kotori_bot.bat`**，会自动拉起 3 个最小化窗口（已启动的端口会自动跳过）：
1. **Kotori TTS API (`127.0.0.1:9880`)** — 启动时会做一次 CUDA Graph 预热（约 15 秒），看到 `Startup warmup OK` 即可用。
2. **Kotori RVC Singing API (`127.0.0.1:7860`)** — 2 秒启动，待机 0 显存；也可直接浏览器打开 `http://127.0.0.1:7860` 进行本地可视化翻唱。
3. **Kotori SSH Tunnel** — 免密建立 `9880` + `7860` 反向隧道，网络波动时每 5 秒自动无感重连。

### 2. QQ 语音聊天指令
- **日常自动对话**：直接与 Bot 聊天，Bot 会立刻发出中文文字，数秒后紧跟一条纯假名翻译生成的日文小鸟语音。
- **手动指定念台词**：`/说 <任意中文或日文>`。
- **4 种情绪参考音色**（服务端已自动映射中文/英文别名）：
  - `daily`（日常/平静）、`gentle`（温柔/安慰）、`playful`（开心/元气）、`tease`（调皮/傲娇）。

### 3. QQ 点歌翻唱指令

| 指令 | 说明 | 示例 |
|------|------|------|
| `/rvc <歌名> [升降调] [msst\|hp] [大混响]` | 网易云搜歌 → 回序号 → 选模型 → 小鸟翻唱 | `/rvc 届かない恋` |
| `/rvc <歌名> msst` | 本次临时启用 3-Pass `BS-RoFormer` 精细分离 | `/rvc アルジャーノン msst` |
| `/rvc <歌名> <数字> 大混响` | 升降调（`-12 ~ 12`）+ 演唱会级混响/回声 | `/rvc 起风了 2 大混响` |
| `/rvcb <关键词或BV号> [...]` | B 站搜索（发封面长图选集）或直贴 BV 号翻唱 | `/rvcb BV1xxxxxxxxx` |
| `/刷新rvc模型` | 向 `Kotori_RVC_v2_Model/` 新增 `.pth` 后刷新列表 | `/刷新rvc模型` |
| `/分离模型列表` / `/设置分离模型 <序号>` | 查看或切换默认分离模式（管理员） | `/设置分离模型 2` |

选模型时的内置选项：
- `1`：**神户小鸟(高还原)** — `index_rate=0.75`，清晰还原小鸟声线，推荐大多数歌曲首选。
- `2`：**神户小鸟(自然抒情)** — `index_rate=0.60`，减少高音/长音机械感，适合抒情慢歌。

### 4. 离线高品质翻唱与 RVC 重训（进阶）
- **单曲 3-Pass 离线制作**：
  1. `<Conda目录>\envs\GPTSoVits\python.exe scripts\separate_song_pro.py <原曲路径> <输出目录>`
  2. `<Conda目录>\envs\ApplioRVC\python.exe Applio-RVC\core.py infer --input-path <输出目录>\01_original_lead_dry.wav --output-path <输出目录>\03_kotori_lead.wav --pth-path Kotori_RVC_v2_Model\Kotori_RVC_v2_48k_250e_9250s.pth --index-path Kotori_RVC_v2_Model\Kotori_RVC_v2_48k.index --pitch 0 --index-rate 0.75 --protect 0.33 --f0-method rmvpe --export-format WAV`
  3. `<Conda目录>\envs\GPTSoVits\python.exe scripts\mix_cover_pro.py <输出目录> <歌名> <版本标记> <输出目录>\03_kotori_lead.wav 0.30`
- **用小鸟 v5 生成 RVC 训练集**：运行 `scripts\generate_kotori_rvc_dataset.py`（自动生成 99 条多情绪 48 kHz 干声，总计约 10.4 分钟，可直接喂给 Applio 训练 48 kHz RVC v2 模型）。
- **从源码自行打包 `VoiceStudio.exe`**：
  ```powershell
  # 推荐使用干净虚拟环境，避免将 PyTorch/CUDA 打包进桌面端（成品约 55~75 MB）
  python -m venv .build_venv_studio
  .\.build_venv_studio\Scripts\pip install fastapi "uvicorn[standard]" websockets python-multipart psutil pyyaml requests numpy scipy soundfile soxr gradio_client pillow pystray pyinstaller
  .\.build_venv_studio\Scripts\python kotori_studio\build_exe.py
  # 产物生成在 dist_exe\VoiceStudio\VoiceStudio.exe
  ```

---

## 六、关键调参经验与常见问题（FAQ）

1. **为什么 TTS 语速必须锁死 `speed_factor=1.00` 且参考文本必须与音频完全一致？**
   - GPT-SoVITS v5dev 调整语速容易引入金属电音，`run_kotori_tts_api.py` 已在服务端强制锁定 `speed_factor=1.0`、日文 `cfg_rate=0.85` / 中文 `cfg_rate=0.78`、`text_split_method=cut2`，并忽略插件残留的中文参考文本，强制绑定官方日文原句。
2. **为什么日文语音必须转成纯平/片假名？**
   - 日语前端 Open JTalk 容易把人名和冷门汉字读错（如 `神戸` 误读成 `こうべ` 而非 `かんべ`，`瑚太朗` 误读成 `ゴタイアキラ`）。`cloud_patches/astrbot_plugin_GPT_SoVITS/main.py` 内置双保险：LLM 提示词强制零汉字输出 + 汉字残留自动二次改写 + 确定性专有名词词表（本机 `run_kotori_tts_api.py` 也有同款兜底词表）。
3. **发送 `/rvc` 报错 `Expecting value: line 1 column 1 (char 0)` 怎么办？**
   - 这是 `default_api=netease_nodejs` 对应的第三方公开接口返回 `502` 或空响应所致。请确认 `astrbot_plugin_rvc_svc` 配置中的 `default_api` 已设为 **`netease`**。
4. **如何验证云端容器到本机的两个端口都通了？**
   ```bash
   # 测试 9880 TTS
   docker exec <AstrBot容器名> python3 -c "import urllib.request; print(urllib.request.urlopen('http://172.17.0.1:9880/health', timeout=5).read().decode())"
   # 测试 7860 RVC
   docker exec <AstrBot容器名> python3 -c "from gradio_client import Client; c=Client('http://172.17.0.1:7860/', verbose=False); print(c.predict(api_name='/show_model'))"
   ```
5. **低配云服务器注意事项**
   - 若同时启用了 `LivingMemory` 等记忆插件，请尽量直接在 QQ 端测试，避免用 AstrBot Web Chat 连续压测导致小内存/双核服务器 CPU 飙满。
6. **路径适配说明**
   - 若将本项目迁移到非 `<项目根目录>` 路径或不同的 Anaconda 安装目录，批量替换 `launchers/*.bat` 及 `scripts/run_kotori_*.py`、`scripts/separate_song_*.py`、`scripts/ssh_tunnel_watchdog.ps1` 中的根目录和 Python 解释器路径即可。

---

## 七、致谢与声明

- [RVC-Boss/GPT-SoVITS](https://github.com/RVC-Boss/GPT-SoVITS) — GPT-SoVITS v5 语音合成框架
- [xyer2233-svg/Rewrite-Kotori-GPT-SoVITS-v5](https://github.com/xyer2233-svg/Rewrite-Kotori-GPT-SoVITS-v5) — 神户小鸟 v5 模型与参考干声
- [IAHispano/Applio](https://github.com/IAHispano/Applio) — RVC v2 翻唱训练与推理框架
- [Soulter/AstrBot](https://github.com/Soulter/AstrBot) — 跨平台聊天机器人框架
- [Zhalstar/astrbot_plugin_GPT_SoVITS](https://github.com/Zhalstar/astrbot_plugin_GPT_SoVITS) & [CCYellowStar2/astrbot_plugin_rvc_svc](https://github.com/CCYellowStar2/astrbot_plugin_rvc_svc) — AstrBot TTS 与 RVC 点歌插件

> ⚠️ **免责声明**：本项目仅供个人学习、技术研究与二次元爱好者交流使用。请尊重声优与原作品版权，严禁将生成的语音或翻唱音频用于任何商业用途、冒充他人或违法违规场景。
