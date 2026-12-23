from __future__ import annotations

import subprocess
from pathlib import Path

from affiliate.planner.schema import Audio, Look
from affiliate.specs import BrandSpec, PlatformSpec

BGM_VOLUME = 0.35
TRUE_PEAK_DB = -1.5
LOUDNESS_RANGE = 11
CUT_FADE_S = 0.01


def crop_filter(spec: PlatformSpec) -> str:
    w, h = spec.width, spec.height
    return f"crop='min(iw,ih*{w}/{h})':'min(ih,iw*{h}/{w})',scale={w}:{h},setsar=1"


def build_filter_graph(
    *,
    segments: list[tuple[float, float]],
    spec: PlatformSpec,
    look: Look,
    audio: Audio,
    brand: BrandSpec,
    lut_path: str,
    has_bgm: bool,
    overlays: str | None = None,
    grade: bool = True,
    keep_audio: bool = True,
) -> str:
    length = sum(end - start for start, end in segments)
    k = len(segments)

    parts = [
        "[0:v]split=" + str(k) + "".join(f"[vs{i}]" for i in range(k)),
        "[0:a]asplit=" + str(k) + "".join(f"[as{i}]" for i in range(k)),
    ]
    for i, (start, end) in enumerate(segments):
        fade_out = round(end - start - CUT_FADE_S, 3)
        parts.append(f"[vs{i}]trim=start={start}:end={end},setpts=PTS-STARTPTS[v{i}]")
        parts.append(
            f"[as{i}]atrim=start={start}:end={end},asetpts=PTS-STARTPTS,"
            f"afade=t=in:d={CUT_FADE_S},afade=t=out:st={fade_out}:d={CUT_FADE_S}[a{i}]"
        )
    parts.append("".join(f"[v{i}][a{i}]" for i in range(k)) + f"concat=n={k}:v=1:a=1[vcat][acat]")

    graded_out = "vbase" if overlays else "v"
    if grade:
        video = (
            ";".join(parts) + ";"
            f"[vcat]{crop_filter(spec)},split[base][graded];"
            f"[graded]lut3d=file='{lut_path}'[lut];"
            f"[base][lut]blend=all_expr='A*(1-{look.intensity})+B*{look.intensity}',format=yuv420p[{graded_out}]"
        )
    else:
        video = ";".join(parts) + f";[vcat]{crop_filter(spec)},format=yuv420p[{graded_out}]"
    if overlays:
        video += f";{overlays}"

    speech = "[acat]anull"
    loudnorm = (
        f"loudnorm=I={brand.loudness_lufs}:TP={TRUE_PEAK_DB}:LRA={LOUDNESS_RANGE}"
    )
    if not keep_audio:
        audio_chain = f"[acat]anullsink;anullsrc=r=48000:cl=stereo,atrim=duration={length}[a]"
    elif not has_bgm:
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
    segments: list[tuple[float, float]],
    spec: PlatformSpec,
    look: Look,
    audio: Audio,
    brand: BrandSpec,
    lut: Path,
    bgm: Path | None = None,
    overlays: str | None = None,
    grade: bool = True,
    keep_audio: bool = True,
) -> Path:
    graph = build_filter_graph(
        segments=segments, spec=spec, look=look, audio=audio, brand=brand,
        lut_path=str(lut), has_bgm=bgm is not None and keep_audio, overlays=overlays,
        grade=grade, keep_audio=keep_audio,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        build_command(src=src, out=out, graph=graph, bgm=bgm if keep_audio else None),
        check=True, capture_output=True, text=True,
    )
    return out
