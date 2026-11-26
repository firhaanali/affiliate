from __future__ import annotations

import subprocess
from pathlib import Path

from sebar.planner.schema import Audio, Look
from sebar.specs import BrandSpec, PlatformSpec

BGM_VOLUME = 0.35
TRUE_PEAK_DB = -1.5
LOUDNESS_RANGE = 11


def build_filter_graph(
    *,
    trim: tuple[float, float],
    spec: PlatformSpec,
    look: Look,
    audio: Audio,
    brand: BrandSpec,
    lut_path: str,
    has_bgm: bool,
    overlays: str | None = None,
) -> str:
    start, end = trim
    length = end - start
    w, h = spec.width, spec.height

    video = (
        f"[0:v]trim=start={start}:end={end},setpts=PTS-STARTPTS,"
        f"crop='min(iw,ih*{w}/{h})':'min(ih,iw*{h}/{w})',scale={w}:{h},setsar=1,split[base][graded];"
        f"[graded]lut3d=file='{lut_path}'[lut];"
        f"[base][lut]blend=all_expr='A*(1-{look.intensity})+B*{look.intensity}',format=yuv420p[{'vbase' if overlays else 'v'}]"
    )
    if overlays:
        video += f";{overlays}"

    speech = f"[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS"
    loudnorm = (
        f"loudnorm=I={brand.loudness_lufs}:TP={TRUE_PEAK_DB}:LRA={LOUDNESS_RANGE}"
    )
    if not has_bgm:
        audio_chain = f"{speech},{loudnorm}[a]"
    else:
        bgm = (
            f"[1:a]aloop=loop=-1:size=2147483647,atrim=duration={length},"
            f"asetpts=PTS-STARTPTS,volume={BGM_VOLUME}[bgm]"
        )
        if audio.duck_under_speech:
            audio_chain = (
                f"{speech},asplit[sc][speech];{bgm};"
                f"[bgm][sc]sidechaincompress=threshold=0.05:ratio=8:attack=20:release=400[ducked];"
                f"[speech][ducked]amix=inputs=2:duration=first:normalize=0,{loudnorm}[a]"
            )
        else:
            audio_chain = (
                f"{speech}[speech];{bgm};"
                f"[speech][bgm]amix=inputs=2:duration=first:normalize=0,{loudnorm}[a]"
            )
    return f"{video};{audio_chain}"


def build_command(
    *, src: Path, out: Path, graph: str, bgm: Path | None, fps: int = 30
) -> list[str]:
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src)]
    if bgm is not None:
        cmd += ["-i", str(bgm)]
    cmd += [
        "-filter_complex", graph,
        "-map", "[v]", "-map", "[a]",
        "-r", str(fps),
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart",
        str(out),
    ]
    return cmd


def render(
    *,
    src: Path,
    out: Path,
    trim: tuple[float, float],
    spec: PlatformSpec,
    look: Look,
    audio: Audio,
    brand: BrandSpec,
    lut: Path,
    bgm: Path | None = None,
    overlays: str | None = None,
) -> Path:
    graph = build_filter_graph(
        trim=trim, spec=spec, look=look, audio=audio, brand=brand,
        lut_path=str(lut), has_bgm=bgm is not None, overlays=overlays,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        build_command(src=src, out=out, graph=graph, bgm=bgm),
        check=True, capture_output=True, text=True,
    )
    return out
