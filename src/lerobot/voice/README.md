# 树莓派语音问答运行指南

流程：前摄像头麦克风录音 → 阿里 ASR 转文字 → 知识库后端回答 → 阿里 TTS 合成 MP3 → 可选播放。

启动后持续录音问答并自动播放。默认录音设备为 `plughw:CARD=amcameraforward,DEV=0`，默认后端为 `http://8.156.42.130:5000/api/v1`。

## 1. 在当前电脑复制代码到树莓派

在当前电脑终端执行以下命令，按提示输入树莓派 SSH 密码：

```bash
ssh pi5@192.168.10.136 'mkdir -p ~/lerobot_alohamini/src/lerobot'
scp -r /home/yigeoooo/project/lerobot_alohamini/src/lerobot/voice \
  pi5@192.168.10.136:~/lerobot_alohamini/src/lerobot/
ssh pi5@192.168.10.136
```

后续命令均在登录后的树莓派终端执行。仅复制语音模块即可，无需安装完整 LeRobot。代码更新后，重新执行上面的 `scp` 命令同步。

## 2. 激活 Conda 环境并安装依赖

使用已有的 Conda 环境（将 `你的环境名` 替换为实际名称，可用 `conda env list` 查看）：

```bash
cd ~/lerobot_alohamini
conda activate lerobot_alohamini
python -m pip install dashscope webrtcvad-wheels
```

如果提示缺少 arecord 或 ffplay，安装对应系统依赖：

```bash
sudo apt-get update
sudo apt-get install -y alsa-utils ffmpeg
```

如果需要新建独立环境，可先执行 `conda create -n voice python=3.12 pip -y`，再执行 `conda activate voice` 和 `python -m pip install dashscope webrtcvad-wheels`。每次重新登录树莓派后，先激活选定的 Conda 环境，再配置下面的环境变量并运行程序。

其中 `arecord` 用于录音，`ffplay` 用于播放。

## 3. 配置阿里密钥和机器人序列号

在同一个终端中执行。输入密钥时不会显示字符，输入完成后按回车：

```bash
read -rsp 'ASR API Key: ' DASHSCOPE_ASR_API_KEY; echo
export DASHSCOPE_ASR_API_KEY
read -rsp 'TTS API Key: ' DASHSCOPE_TTS_API_KEY; echo
export DASHSCOPE_TTS_API_KEY

export KNOWLEDGE_ROBOT_SERIAL='替换为后端已注册且绑定知识库的机器人序列号'
```

ASR 和 TTS 分别使用各自的密钥。机器人必须已在后端注册、启用并绑定知识库；序列号不是树莓派的 SSH 用户名或 IP 地址。

以上环境变量仅在当前终端会话有效。重新登录后，需要重新执行本节配置。两项密钥未分别设置时，程序会回退读取 `DASHSCOPE_API_KEY`。

## 4. 开启持续语音问答

```bash
cd ~/lerobot_alohamini
python -m lerobot.voice
```

默认持续等待说话，通过 WebRTC VAD 检测人声；检测到说话后收集音频，约 1 秒没有人声时提交识别、请求知识库回答并自动播放。单段最多 60 秒。按 **Ctrl+C** 退出。

终端打印识别输入和回答，不保留输出文件。等待期间静音不会提交请求。请求处理和播放期间暂停收音，播完重新监听；不支持打断播报。噪声可能触发人声检测，停顿超过约 1 秒会结束本轮。

如需回退固定时长模式，可用 `python -m lerobot.voice --seconds 10`。

单轮识别或网络失败会打印错误，等待 2 秒后继续录音。同一次程序运行中的提问共用一个后端会话，支持上下文追问；重启程序后首次提问创建新会话。会话 ID 仅保存在内存中。

树莓派检查时只检测到 HDMI 播放设备，需要连接支持音频的 HDMI 显示器或配置其他扬声器。程序需要 `ffplay`。

## 常用选项

```bash
# 查看麦克风
python -m lerobot.voice --list-devices
# 切换麦克风（下面也是默认设备）
python -m lerobot.voice --device 'plughw:CARD=amcameraforward,DEV=0'
# 使用已有 16 kHz、单声道、16-bit PCM WAV，仅执行一轮并播放
python -m lerobot.voice --input-wav input.wav
# 查看全部参数
python -m lerobot.voice --help
```

后端根地址可通过 `KNOWLEDGE_API_URL` 或 `--backend-url` 覆盖，机器人序列号可通过 `--robot-serial` 覆盖。默认调用 `/robot/query`，重试时复用 request_id。

已验证树莓派前摄像头麦克风录音及后端网络连通性；完整云端识别、问答和扬声器播放仍需实际联调。

## 单独测试文字转语音

只需配置 `DASHSCOPE_TTS_API_KEY`，不需要 ASR 密钥、机器人序列号或麦克风。

```bash
conda activate lerobot_alohamini
cd ~/lerobot_alohamini
python -m lerobot.voice.tts_test
# 指定测试文字
python -m lerobot.voice.tts_test --text '你好，这是音箱播放测试。'
```

脚本调用与语音问答相同的 TTS 函数，打印音频字节数和播放器诊断信息。优先使用系统 `/usr/bin/ffplay`，强制 PulseAudio 输出（已通过蜂鸣声测试）。播放完成自动删除临时音频，不保留输出文件。进程成功退出不等同于确认实际听到声音。

## 音箱音量

```bash
wpctl get-volume @DEFAULT_AUDIO_SINK@
wpctl set-mute @DEFAULT_AUDIO_SINK@ 0
wpctl set-volume @DEFAULT_AUDIO_SINK@ 1.0
# 仍偏小时可尝试 150%，出现破音请调回 1.0
wpctl set-volume @DEFAULT_AUDIO_SINK@ 1.5
```

同时检查显示器菜单的耳机输出音量和音箱旋钮。USB 只供电时，声音经 HDMI、显示器耳机口传入音箱。

首轮调用 `/robot/query`，后续调用 `/robot/conversations/query` 并携带 conversation_id 和 expected_last_turn_no。网络结果不确定时保留原请求，下一轮优先恢复它，不另建会话；该轮新录音不会提交，终端会提示。
