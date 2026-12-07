#!/usr/bin/env python3
"""通用的小学错题 6 幕动画讲解视频构建工具。

流程：
1. 读取 scenes.json（每幕含 id、text 配音文案、subtitle 屏幕字幕）
2. 调用 edge-tts 为每幕合成自然中文配音，并用 ffprobe 计算精确起止时间轴
3. 将时间轴注入 scene.html（替换 __TIMELINE_JSON__），通过 Playwright 以固定帧率逐帧调用 window.renderAt(t)
4. 通过 ffmpeg image2pipe 直接封装为 1280x720 H.264 + AAC 通用 MP4（带 +faststart）
5. 自动导出每幕 1 张关键抽查帧到 --qa-dir，供视觉验收
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import subprocess
import sys
import tempfile
from playwright.sync_api import sync_playwright


def probe_duration(media_path: pathlib.Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        text=True,
    ).strip()
    return float(out)


def make_silence(path: pathlib.Path, seconds: float) -> None:
    subprocess.check_call(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono",
            "-t",
            f"{seconds:.3f}",
            str(path),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def synthesize_audio(
    scenes: list[dict],
    work_dir: pathlib.Path,
    voice: str,
    rate: str,
    lead_sec: float,
    gap_sec: float,
    tail_sec: float,
) -> tuple[pathlib.Path, dict]:
    audio_dir = work_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    sil_start = audio_dir / "sil_start.wav"
    sil_gap = audio_dir / "sil_gap.wav"
    sil_end = audio_dir / "sil_end.wav"
    make_silence(sil_start, lead_sec)
    make_silence(sil_gap, gap_sec)
    make_silence(sil_end, tail_sec)

    wav_parts: list[pathlib.Path] = [sil_start]
    timeline: list[dict] = []
    cursor = lead_sec

    for idx, sc in enumerate(scenes):
        sid = sc["id"]
        mp3 = audio_dir / f"{sid}.mp3"
        wav = audio_dir / f"{sid}.wav"
        subprocess.check_call(
            [
                "uvx",
                "--from",
                "edge-tts",
                "edge-tts",
                "--voice",
                voice,
                f"--rate={rate}",
                "--text",
                sc["text"],
                "--write-media",
                str(mp3),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.check_call(
            ["ffmpeg", "-y", "-i", str(mp3), "-ar", "44100", "-ac", "1", str(wav)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        dur = probe_duration(wav)
        is_last = idx == len(scenes) - 1
        end = cursor + dur + (tail_sec if is_last else gap_sec)
        timeline.append(
            {
                "id": sid,
                "start": round(cursor, 3),
                "speechEnd": round(cursor + dur, 3),
                "end": round(end, 3),
                "duration": round(dur, 3),
                "subtitle": sc["subtitle"],
            }
        )
        wav_parts.append(wav)
        wav_parts.append(sil_end if is_last else sil_gap)
        cursor = end

    concat_list = audio_dir / "concat.txt"
    concat_list.write_text("\n".join(f"file '{p}'" for p in wav_parts), encoding="utf-8")
    full_audio = work_dir / "full_audio.wav"
    subprocess.check_call(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(full_audio)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    total_dur = probe_duration(full_audio)
    meta = {"totalDuration": round(total_dur, 3), "scenes": timeline}
    (work_dir / "timeline.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return full_audio, meta


def render_video(
    scene_html: pathlib.Path,
    full_audio: pathlib.Path,
    meta: dict,
    out_mp4: pathlib.Path,
    work_dir: pathlib.Path,
    qa_dir: pathlib.Path | None,
    width: int,
    height: int,
    fps: int,
    crf: int,
) -> dict:
    tpl = scene_html.read_text(encoding="utf-8")
    if "__TIMELINE_JSON__" not in tpl:
        raise ValueError("scene.html 必须包含 __TIMELINE_JSON__ 占位符，供注入时间轴")
    bound_html = work_dir / "scene_bound.html"
    bound_html.write_text(tpl.replace("__TIMELINE_JSON__", json.dumps(meta, ensure_ascii=False)), encoding="utf-8")

    total_dur = float(meta["totalDuration"])
    total_frames = max(1, int(math.ceil(total_dur * fps)))

    qa_targets: dict[int, str] = {}
    if qa_dir is not None:
        qa_dir.mkdir(parents=True, exist_ok=True)
        for idx, sc in enumerate(meta["scenes"]):
            frac = float(sc.get("qaFrac", 0.72))
            t_sample = sc["start"] + sc["duration"] * frac
            qa_targets[min(total_frames - 1, int(round(t_sample * fps)))] = f"qa_{sc['id']}.jpg"

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-framerate",
        str(fps),
        "-i",
        "-",
        "-i",
        str(full_audio),
        "-vf",
        "format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(out_mp4),
    ]

    ff = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert ff.stdin is not None and ff.stderr is not None
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        page.goto(bound_html.as_uri(), wait_until="load")
        for frame in range(total_frames):
            t = frame / fps
            page.evaluate("window.renderAt", t)
            jpg = page.screenshot(type="jpeg", quality=92)
            if qa_dir is not None and frame in qa_targets:
                (qa_dir / qa_targets[frame]).write_bytes(jpg)
            ff.stdin.write(jpg)
        browser.close()

    ff.stdin.close()
    stderr_text = ff.stderr.read().decode("utf-8", errors="ignore")
    rc = ff.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg 封装失败（exit {rc}）：{stderr_text[-800:]}")

    out_mp4.chmod(0o644)
    return {
        "outMp4": str(out_mp4.resolve()),
        "sizeBytes": out_mp4.stat().st_size,
        "durationSec": round(probe_duration(out_mp4), 3),
        "frames": total_frames,
        "qaFrames": sorted(str((qa_dir / name).resolve()) for name in qa_targets.values()) if qa_dir else [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="构建小学错题分步动画讲解 MP4 视频")
    parser.add_argument("--script-json", required=True, help="场景配音与字幕 JSON 文件路径")
    parser.add_argument("--scene-html", required=True, help="带 __TIMELINE_JSON__ 与 window.renderAt(t) 的 HTML 动画页")
    parser.add_argument("--out-mp4", required=True, help="输出 MP4 文件路径")
    parser.add_argument("--work-dir", default="", help="中间工作目录（留空则使用临时目录）")
    parser.add_argument("--qa-dir", default="", help="关键抽查帧输出目录（强烈建议开启用于视觉质检）")
    parser.add_argument("--voice", default="zh-CN-XiaoyiNeural", help="edge-tts 中文音色（默认 zh-CN-XiaoyiNeural）")
    parser.add_argument("--rate", default="-5%", help="语速调整，如 -5%%（二年级）或 0%%（五年级）")
    parser.add_argument("--fps", type=int, default=20, help="渲染帧率（默认 20）")
    parser.add_argument("--width", type=int, default=1280, help="画布宽度（默认 1280）")
    parser.add_argument("--height", type=int, default=720, help="画布高度（默认 720）")
    parser.add_argument("--crf", type=int, default=22, help="H.264 压缩质量（默认 22）")
    parser.add_argument("--lead-sec", type=float, default=0.35, help="片头静默秒数")
    parser.add_argument("--gap-sec", type=float, default=0.45, help="幕间呼吸停顿秒数")
    parser.add_argument("--tail-sec", type=float, default=1.0, help="片尾留白秒数")
    parser.add_argument("--reuse-audio-dir", default="", help="复用已有 work-dir 内的 full_audio.wav 与 timeline.json，跳过 TTS 仅重渲染画面")
    args = parser.parse_args()

    scenes_data = json.loads(pathlib.Path(args.script_json).read_text(encoding="utf-8"))
    scenes = scenes_data["scenes"] if isinstance(scenes_data, dict) else scenes_data
    if not scenes:
        raise ValueError("scenes.json 不能为空")

    qa_dir = pathlib.Path(args.qa_dir) if args.qa_dir else None

    if args.work_dir:
        work_dir = pathlib.Path(args.work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        cleanup = None
    else:
        cleanup = tempfile.TemporaryDirectory(prefix="kids-lesson-video-")
        work_dir = pathlib.Path(cleanup.name)

    try:
        if args.reuse_audio_dir:
            reuse = pathlib.Path(args.reuse_audio_dir)
            full_audio = reuse / "full_audio.wav"
            meta = json.loads((reuse / "timeline.json").read_text(encoding="utf-8"))
        else:
            full_audio, meta = synthesize_audio(
                scenes=scenes,
                work_dir=work_dir,
                voice=args.voice,
                rate=args.rate,
                lead_sec=args.lead_sec,
                gap_sec=args.gap_sec,
                tail_sec=args.tail_sec,
            )
        result = render_video(
            scene_html=pathlib.Path(args.scene_html),
            full_audio=full_audio,
            meta=meta,
            out_mp4=pathlib.Path(args.out_mp4),
            work_dir=work_dir,
            qa_dir=qa_dir,
            width=args.width,
            height=args.height,
            fps=args.fps,
            crf=args.crf,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    finally:
        if cleanup is not None:
            cleanup.cleanup()


if __name__ == "__main__":
    sys.exit(main())
