"""Record a Linux camera microphone, transcribe with Qwen, and synthesize speech."""

import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave

from lerobot.voice.backend import DEFAULT_BACKEND_URL, Conversation

ASR_URL = (
    "https://llm-f9r7idf9omepz6cl.cn-beijing.maas.aliyuncs.com"
    "/api/v1/services/aigc/multimodal-generation/generation"
)
TTS_URL = "wss://llm-f9r7idf9omepz6cl.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference"


def require_key(name: str) -> str:
    key = os.environ.get(name) or os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        raise ValueError(f"请设置环境变量 {name}（或 DASHSCOPE_API_KEY）")
    return key


def record_audio(path: Path, device: str, seconds: int) -> None:
    """Capture mono PCM WAV through ALSA's conversion-capable plug device."""
    if seconds < 1:
        raise ValueError("录音时长必须至少为 1 秒")
    if not shutil.which("arecord"):
        raise RuntimeError("缺少 arecord，请安装 alsa-utils")
    subprocess.run(
        ["arecord", "-D", device, "-t", "wav", "-f", "S16_LE", "-r", "16000",
         "-c", "1", "-d", str(seconds), str(path)],
        check=True,
        timeout=seconds + 15,
    )


def listen_audio(path: Path, device: str) -> None:
    """Wait for speech, then finish after one second of silence."""
    from collections import deque
    import webrtcvad

    vad = webrtcvad.Vad(2)
    frame_bytes = 960  # 30 ms, 16 kHz, signed 16-bit mono PCM.
    pre_roll = deque(maxlen=10)
    frames = []
    started = False
    quiet = 0
    process = subprocess.Popen(
        ["arecord", "-q", "-D", device, "-t", "raw", "-f", "S16_LE", "-r", "16000", "-c", "1"],
        stdout=subprocess.PIPE,
    )
    try:
        while True:
            frame = process.stdout.read(frame_bytes)
            if len(frame) != frame_bytes:
                raise RuntimeError("麦克风音频流中断")
            speech = vad.is_speech(frame, 16000)
            if not started:
                pre_roll.append((frame, speech))
                if sum(flag for _, flag in pre_roll) >= 5:
                    started = True
                    frames.extend(data for data, _ in pre_roll)
                    print("检测到说话，正在收音……", file=sys.stderr, flush=True)
                continue
            frames.append(frame)
            quiet = 0 if speech else quiet + 1
            if quiet >= 34 or len(frames) >= 2000:
                break
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b"".join(frames))


def transcribe(path: Path, api_key: str) -> str:
    """Send a 16 kHz mono PCM WAV as an inline audio data URL."""
    with wave.open(str(path), "rb") as recording:
        if (recording.getnchannels(), recording.getsampwidth(), recording.getframerate()) != (1, 2, 16000):
            raise ValueError("音频必须为 16000 Hz、单声道、16-bit PCM WAV")
        if recording.getnframes() == 0:
            raise ValueError("录音为空")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    payload = {
        "model": "qwen-audio-3.1-asr-flash",
        "input": {"messages": [{"role": "user", "content": [
            {"type": "input_audio", "input_audio": {"data": f"data:audio/wav;base64,{encoded}"}}
        ]}]},
        "parameters": {"format": "wav", "sample_rate": "16000"},
    }
    request = urllib.request.Request(
        ASR_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
                 "X-DashScope-SSE": "disable"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"ASR 请求失败：HTTP {exc.code}") from None
    output = result.get("output", {}) if isinstance(result, dict) else {}
    text = output.get("text") if isinstance(output, dict) else None
    if not isinstance(text, str):
        text = result.get("text") if isinstance(result, dict) else None
    if not isinstance(text, str):
        try:
            content = output["choices"][0]["message"]["content"]
            text = content if isinstance(content, str) else "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        except (KeyError, IndexError, TypeError):
            raise RuntimeError("ASR 响应缺少 text 或 output.text，且没有消息内容") from None
    if not text.strip():
        raise RuntimeError("未识别到文字，请检查麦克风和录音音量")
    return text.strip()


def synthesize(text: str, output: Path, api_key: str) -> None:
    """Synthesize MP3 with the dedicated TTS API key."""
    import dashscope
    from dashscope.audio.tts_v2 import AudioFormat, SpeechSynthesizer

    dashscope.base_websocket_api_url = TTS_URL
    dashscope.api_key = api_key
    synthesizer = SpeechSynthesizer(
        model="qwen-audio-3.1-tts-plus", voice="longanhuan_v3.1",
        format=AudioFormat.MP3_22050HZ_MONO_256KBPS,
    )
    audio = synthesizer.call(text)
    if not isinstance(audio, bytes) or not audio:
        raise RuntimeError("TTS 未返回音频")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(audio)


def main() -> None:
    parser = argparse.ArgumentParser(description="前摄像头麦克风 → 阿里 ASR → 文字 → 阿里 TTS")
    parser.add_argument("--list-devices", action="store_true", help="列出 ALSA 录音设备")
    parser.add_argument("--device", default="plughw:CARD=amcameraforward,DEV=0", help="摄像头麦克风 ALSA 名称，例如 plughw:CARD=Camera,DEV=0")
    parser.add_argument("--seconds", type=int, default=None, help="可选：切换为固定时长录音；默认自动检测说话")
    parser.add_argument("--input-wav", type=Path, help="使用已有 WAV，跳过录音")
    parser.add_argument("--backend-url", default=os.environ.get("KNOWLEDGE_API_URL", DEFAULT_BACKEND_URL))
    parser.add_argument("--robot-serial", default=os.environ.get("KNOWLEDGE_ROBOT_SERIAL", ""))
    args = parser.parse_args()
    try:
        if args.list_devices:
            subprocess.run(["arecord", "-l"], check=True)
            return
        if args.input_wav is None and not args.device:
            parser.error("请通过 --device 指定前摄像头麦克风，先用 --list-devices 查看")
        if args.seconds is not None and args.seconds < 1:
            parser.error("--seconds 必须至少为 1")
        if not args.robot_serial.strip():
            parser.error("请设置 KNOWLEDGE_ROBOT_SERIAL 或 --robot-serial")
        if args.input_wav is None and args.seconds is None:
            try:
                import webrtcvad  # noqa: F401
            except ImportError:
                raise RuntimeError("请先安装：python -m pip install webrtcvad-wheels") from None
        asr_key = require_key("DASHSCOPE_ASR_API_KEY")
        tts_key = require_key("DASHSCOPE_TTS_API_KEY")
        try:
            import dashscope  # noqa: F401
        except ImportError:
            raise RuntimeError("缺少 dashscope，请使用 uv run --with dashscope 执行") from None
        if not shutil.which("ffplay"):
            raise RuntimeError("播放需要 ffplay，请安装 ffmpeg")
        conversation = Conversation(args.robot_serial, args.backend_url)
        while True:
            try:
                with tempfile.TemporaryDirectory(prefix="lerobot-voice-") as directory:
                    path = args.input_wav or Path(directory) / "recording.wav"
                    if args.input_wav is None:
                        if args.seconds is None:
                            print("等待说话……", file=sys.stderr, flush=True)
                            listen_audio(path, args.device)
                        else:
                            print(f"开始录音（{args.seconds} 秒）……", file=sys.stderr, flush=True)
                            record_audio(path, args.device, args.seconds)
                    text = transcribe(path, asr_key)
                    print(f"输入：{text}", flush=True)
                    answer = conversation.ask(text)
                    print(f"输出：{answer}", flush=True)
                    audio_path = Path(directory) / "answer.mp3"
                    synthesize(answer, audio_path, tts_key)
                    subprocess.run(
                        ["/usr/bin/ffplay" if Path("/usr/bin/ffplay").is_file() else "ffplay", "-nodisp", "-autoexit", "-loglevel", "error", str(audio_path)],
                        env={**os.environ, "SDL_AUDIODRIVER": "pulseaudio"}, check=True,
                    )
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                print(f"本轮失败：{exc}", file=sys.stderr, flush=True)
                if args.input_wav:
                    raise
                time.sleep(2)
            if args.input_wav:
                break
    except KeyboardInterrupt:
        print("\n语音问答已停止。", file=sys.stderr)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"语音流程失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from None
