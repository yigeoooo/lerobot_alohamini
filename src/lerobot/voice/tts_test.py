"""Standalone TTS playback check: python -m lerobot.voice.tts_test."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from lerobot.voice.pipeline import require_key, synthesize


def main():
    parser = argparse.ArgumentParser(description="阿里文字转语音独立测试，合成后立即播放")
    parser.add_argument("--text", default="你好，我是 Alohamini。这是语音合成测试。")
    args = parser.parse_args()
    if not args.text.strip():
        parser.error("文字不能为空")
    player = "/usr/bin/ffplay" if Path("/usr/bin/ffplay").is_file() else shutil.which("ffplay")
    if not player:
        parser.error("未找到 ffplay，请安装 ffmpeg")
    try:
        key = require_key("DASHSCOPE_TTS_API_KEY")
        with tempfile.TemporaryDirectory(prefix="lerobot-tts-test-") as directory:
            audio = Path(directory) / "speech.mp3"
            print(f"合成文字：{args.text}", flush=True)
            synthesize(args.text, audio, key)
            print(f"收到音频：{audio.stat().st_size} 字节，开始播放……", flush=True)
            subprocess.run(
                [player, "-nodisp", "-autoexit", "-loglevel", "info", str(audio)],
                env={**os.environ, "SDL_AUDIODRIVER": "pulseaudio"}, check=True,
            )
            print("播放进程已结束，临时音频自动清理。", flush=True)
    except KeyboardInterrupt:
        print("\n测试已停止。")
    except Exception as exc:
        parser.exit(1, f"TTS 测试失败（{type(exc).__name__}）：{exc}\n")


if __name__ == "__main__":
    main()
