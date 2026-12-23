# ruff: noqa: E402
from __future__ import annotations

import argparse
from collections import defaultdict, deque
import datetime as dt
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

repo_root = Path(__file__).resolve().parent.parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config.settings import settings
import db.session
from db.models import (
    Asset,
    AssetType,
    Base,
    EditPlan,
    Post,
    PostStatus,
    Product,
    Video,
    VideoStatus,
)
from db.session import get_session
import affiliate.analysis.transcribe
from affiliate.analysis.transcribe import TranscriptResult
from affiliate.approval import decide as decide_mod
from affiliate.approval import telegram
from affiliate.approval.decide import decide
from affiliate import celery_app
import affiliate.engine
from affiliate.engine import execute_step
from affiliate.handlers import analyze, plan, qc, render
from affiliate.handlers.render import probe_duration
from affiliate.ingest import drive, scan
from affiliate.ingest.drive import DriveFile
from affiliate.llm import adapter as llm_adapter
from affiliate.llm.adapter import LLMResponse
from affiliate.planner import generate as plan_gen
from affiliate.publish.runner import publish_due
from affiliate.publish.schedule import aware, schedule_approved
import affiliate.specs


def find_system_font() -> Path:
    candidates = [
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        Path("/Library/Fonts/Arial Bold.ttf"),
        Path("/System/Library/Fonts/Helvetica.ttc"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for c in candidates:
        if c.is_file():
            return c
    raise RuntimeError("No system TTF font found on this machine")


def run_dryrun_pipeline(
    num_videos: int = 10,
    verbose: bool = True,
    restore_session: bool = True,
) -> tuple[bool, dict[str, Any]]:
    if not settings.dry_run:
        raise RuntimeError("settings.dry_run must be True")

    t_total_start = time.time()
    tmp_dir = Path(tempfile.mkdtemp(prefix="affiliate_e2e_"))

    orig_media_dir = settings.media_dir
    orig_auto_publish = settings.auto_publish
    orig_drive_folder = settings.drive_final_folder_id
    orig_approvers = settings.telegram_approver_chat_ids
    orig_session_local = db.session.SessionLocal

    orig_list_videos = drive.list_videos
    orig_download = drive.download
    orig_move_file = drive.move_file

    orig_adapter_get_provider = llm_adapter.get_provider
    orig_plangen_get_provider = plan_gen.get_provider

    orig_analyze_transcribe = analyze.transcribe
    orig_describe_video = analyze.describe_video
    orig_pkg_transcribe = affiliate.analysis.transcribe.transcribe

    orig_send_video = telegram.send_video
    orig_send_message = telegram.send_message
    orig_edit_caption = telegram.edit_caption
    orig_answer_callback = telegram.answer_callback

    orig_dispatch_engine = affiliate.engine.dispatch_next
    orig_dispatch_scan = scan.dispatch_next
    orig_dispatch_decide = decide_mod.dispatch_next
    orig_run_step_delay = celery_app.run_step.delay

    orig_brand_specs = affiliate.specs.load_brand
    orig_brand_render = getattr(render, "load_brand", None)
    orig_brand_qc = getattr(qc, "load_brand", None)
    orig_brand_plan = getattr(plan, "load_brand", None)
    orig_brand_plangen = getattr(plan_gen, "load_brand", None)

    try:
        media_dir = tmp_dir / "media"
        media_dir.mkdir(parents=True)
        settings.media_dir = str(media_dir)
        settings.auto_publish = True
        settings.drive_final_folder_id = "test_final_folder_id"
        settings.telegram_approver_chat_ids = "12345"

        eng = create_engine(
            "sqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(eng)
        SessionLocal = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
        db.session.SessionLocal = SessionLocal

        system_font = find_system_font()
        real_brand = affiliate.specs.load_brand()
        brand_with_font = real_brand.model_copy(
            update={
                "font": str(system_font),
                "logo": str(tmp_dir / "nonexistent_logo.png"),
            }
        )
        for mod in (affiliate.specs, render, qc, plan, plan_gen):
            if hasattr(mod, "load_brand"):
                setattr(mod, "load_brand", lambda: brand_with_font)

        lut_path = tmp_dir / "id.cube"
        lut_rows = [
            f"{r} {g} {b}"
            for b in (0, 1)
            for g in (0, 1)
            for r in (0, 1)
        ]
        lut_path.write_text("LUT_3D_SIZE 2\n" + "\n".join(lut_rows) + "\n")

        with get_session() as s:
            s.add(
                Asset(
                    type=AssetType.lut,
                    tags=[brand_with_font.lut.name],
                    path=str(lut_path),
                )
            )
            for i in range(1, num_videos + 1):
                sku = f"SKU-{i:03d}"
                s.add(
                    Product(
                        sku=sku,
                        name=f"Gamis Syari {sku}",
                        price=150000 + i * 10000,
                        product_url=f"https://example.com/products/{sku}",
                    )
                )

        if verbose:
            print(f"Generating {num_videos} synthetic source videos...")
        synth_dir = tmp_dir / "synth_sources"
        synth_dir.mkdir(parents=True)
        drive_files_map: dict[str, tuple[Path, str, int]] = {}

        for i in range(1, num_videos + 1):
            sku = f"SKU-{i:03d}"
            fpath = synth_dir / f"{sku}.mp4"
            res = "1080x1920" if i % 2 == 1 else "1920x1080"
            dur = 16 + (i % 5)
            cmd = [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=size={res}:rate=30:duration={dur}",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:duration={dur}",
                "-shortest",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(fpath),
            ]
            subprocess.run(cmd, check=True)
            drive_files_map[sku] = (
                fpath,
                f"md5_{sku}_{i}",
                fpath.stat().st_size,
            )

        drive.list_videos = lambda folder_id=None: [
            DriveFile(
                id=f"drive_{sku}",
                name=f"{sku}.mp4",
                md5=info[1],
                size=info[2],
            )
            for sku, info in drive_files_map.items()
        ]
        drive.download = lambda file_id, dest: shutil.copyfile(
            drive_files_map[file_id.replace("drive_", "")][0], dest
        )
        drive.move_file = lambda file_id, to_folder_id: None

        class MockLLM:
            def complete(self, system: str, user: str) -> LLMResponse:
                p = {
                    "platforms": {
                        "youtube": {
                            "trim": [0.0, 3.0],
                            "title": "Gamis Syari Elegan",
                            "description": "Koleksi gamis adem dan nyaman.",
                            "hashtags": ["#gamis", "#ootd", "#syari"],
                        },
                        "instagram": {
                            "trim": [0.0, 15.0],
                            "caption": "Koleksi terbaru, bahan adem seharian.",
                            "hashtags": ["#gamis", "#ootd", "#syari"],
                        },
                        "shopee": {
                            "trim": [0.0, 10.0],
                            "caption": "Gamis adem, nyaman dipakai seharian.",
                            "hashtags": ["#gamis"],
                        },
                        "tiktok": {
                            "trim": [0.0, 10.0],
                            "caption": "Siapa yang suka gamis adem?",
                            "hashtags": ["#gamis", "#ootd", "#fyp"],
                            "sound_hint": "lagu santai tempo sedang",
                        },
                    },
                    "subtitles": {
                        "style": "brand-default",
                        "highlight": ["gamis", "adem"],
                    },
                    "overlays": [
                        {
                            "type": "hook",
                            "text": "Gamis terbaru!",
                            "start": 0.0,
                            "end": 1.0,
                        },
                        {
                            "type": "lower_third",
                            "start": 1.0,
                            "end": 2.5,
                        },
                        {
                            "type": "cta",
                            "start": -1.0,
                        },
                    ],
                    "audio": {"bgm_mood": "ceria", "duck_under_speech": True},
                    "look": {"lut": "neutral", "intensity": 0.3},
                    "ai_disclosure": {
                        "synthetic_voice": False,
                        "generated_visuals": False,
                    },
                }
                return LLMResponse(
                    text=json.dumps(p),
                    provider="mock",
                    model="mock-model",
                    input_tokens=100,
                    output_tokens=100,
                    cost_usd=0.001,
                )

        llm_adapter.get_provider = lambda: MockLLM()
        plan_gen.get_provider = lambda: MockLLM()

        def mock_transcribe(path: Path) -> TranscriptResult:
            dur = probe_duration(path)
            return TranscriptResult(
                language="id",
                srt="1\n00:00:00,500 --> 00:00:01,500\nGamis terbaru adem\n",
                words=[
                    {"word": w, "start": 0.5 + i * 0.3, "end": 0.75 + i * 0.3}
                    for i, w in enumerate("gamis terbaru ini adem dipakai seharian kak".split())
                ],
                duration_s=dur,
            )

        analyze.transcribe = mock_transcribe
        affiliate.analysis.transcribe.transcribe = mock_transcribe
        analyze.describe_video = lambda path, duration_s, product_names: {"ringkasan": "Model memakai gamis"}

        telegram.send_video = lambda *a, **k: None
        telegram.send_message = lambda *a, **k: None
        telegram.edit_caption = lambda *a, **k: None
        telegram.answer_callback = lambda *a, **k: None

        stage_times: dict[str, float] = defaultdict(float)
        queue: deque[tuple[int, str]] = deque()

        def mock_dispatch(vid: int, status: VideoStatus) -> bool:
            step = affiliate.engine._BY_STATUS.get(status)
            if step is not None:
                queue.append((vid, step.name))
                return True
            return False

        affiliate.engine.dispatch_next = mock_dispatch
        scan.dispatch_next = mock_dispatch
        decide_mod.dispatch_next = mock_dispatch
        celery_app.run_step.delay = lambda vid, step_name: queue.append(
            (vid, step_name)
        )

        if verbose:
            print("Stage 1: Ingesting videos via scan_folder...")
        t0 = time.time()
        scanned = scan.scan_folder()
        stage_times["ingest"] = time.time() - t0
        if scanned != num_videos:
            raise RuntimeError(
                f"Expected {num_videos} scanned videos, got {scanned}"
            )

        if verbose:
            print("Stage 2: Processing pipeline steps...")
        while queue:
            vid, step_name = queue.popleft()
            t_step = time.time()
            execute_step(vid, step_name)
            stage_times[step_name] += time.time() - t_step

        if verbose:
            print("Stage 3: Operator approval...")
        t0 = time.time()
        with get_session() as s:
            video_rows = s.scalars(select(Video).order_by(Video.id.asc())).all()
            for v in video_rows:
                if v.status != VideoStatus.awaiting_approval:
                    raise RuntimeError(
                        f"Video {v.id} is in status {v.status}, expected awaiting_approval"
                    )
                latest_ver = s.scalar(
                    select(EditPlan.version)
                    .where(EditPlan.video_id == v.id)
                    .order_by(EditPlan.version.desc())
                ) or 1
                res = decide(v.id, latest_ver, approved=True, decided_by="1")
                if res != "ok":
                    raise RuntimeError(
                        f"decide({v.id}) returned unexpected outcome {res!r}"
                    )
        stage_times["approval"] = time.time() - t0

        if verbose:
            print("Stage 4: Scheduling approved videos...")
        t0 = time.time()
        scheduled_count = schedule_approved()
        stage_times["schedule"] = time.time() - t0
        expected_posts = num_videos * 2
        if scheduled_count != expected_posts:
            raise RuntimeError(
                f"Expected {expected_posts} scheduled posts, got {scheduled_count}"
            )

        if verbose:
            print("Stage 5: Publishing due posts...")
        t0 = time.time()
        with get_session() as s:
            max_slot = s.scalar(
                select(func.max(Post.scheduled_at)).where(
                    Post.status == PostStatus.scheduled
                )
            )
        simulated_now = aware(max_slot) + dt.timedelta(minutes=5)

        total_published = 0
        while True:
            pub_n = publish_due(simulated_now)
            total_published += pub_n
            if pub_n == 0:
                break
        stage_times["publish"] = time.time() - t0

        from affiliate.publish import packs

        orig_pack_video, orig_pack_message, orig_pack_photo = packs.send_video, packs.send_message, packs.send_photo
        packs.send_video = packs.send_message = packs.send_photo = lambda *a, **k: None
        try:
            pack_count = packs.export_packs()
        finally:
            packs.send_video, packs.send_message, packs.send_photo = orig_pack_video, orig_pack_message, orig_pack_photo
        if pack_count != 2 * num_videos:
            raise RuntimeError(f"Expected {2 * num_videos} manual packs, got {pack_count}")

        stage_times["total"] = time.time() - t_total_start

        with get_session() as s:
            all_videos = s.scalars(select(Video).order_by(Video.id.asc())).all()
            video_results = []
            all_completed = True
            all_dryrun = True

            for v in all_videos:
                posts_for_v = s.scalars(
                    select(Post)
                    .where(Post.video_id == v.id)
                    .order_by(Post.platform.asc())
                ).all()

                post_summaries = []
                for p in posts_for_v:
                    post_summaries.append(
                        {
                            "platform": p.platform.value,
                            "status": p.status.value,
                            "external_id": p.external_id,
                        }
                    )
                    if p.external_id != "DRYRUN" or p.status != PostStatus.published:
                        all_dryrun = False

                if v.status != VideoStatus.completed:
                    all_completed = False

                video_results.append(
                    {
                        "id": v.id,
                        "sku": v.sku,
                        "status": v.status.value,
                        "posts": post_summaries,
                    }
                )

        success = all_completed and all_dryrun

        summary = {
            "videos": video_results,
            "stages": dict(stage_times),
            "all_completed": all_completed,
            "all_dryrun": all_dryrun,
            "simulated_now": simulated_now,
            "session_maker": SessionLocal,
        }

        if verbose:
            print_table(summary)

        return success, summary

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

        settings.media_dir = orig_media_dir
        settings.auto_publish = orig_auto_publish
        settings.drive_final_folder_id = orig_drive_folder
        settings.telegram_approver_chat_ids = orig_approvers
        if restore_session:
            db.session.SessionLocal = orig_session_local

        drive.list_videos = orig_list_videos
        drive.download = orig_download
        drive.move_file = orig_move_file

        llm_adapter.get_provider = orig_adapter_get_provider
        plan_gen.get_provider = orig_plangen_get_provider

        analyze.transcribe = orig_analyze_transcribe
        analyze.describe_video = orig_describe_video
        affiliate.analysis.transcribe.transcribe = orig_pkg_transcribe

        telegram.send_video = orig_send_video
        telegram.send_message = orig_send_message
        telegram.edit_caption = orig_edit_caption
        telegram.answer_callback = orig_answer_callback

        affiliate.engine.dispatch_next = orig_dispatch_engine
        scan.dispatch_next = orig_dispatch_scan
        decide_mod.dispatch_next = orig_dispatch_decide
        celery_app.run_step.delay = orig_run_step_delay

        affiliate.specs.load_brand = orig_brand_specs
        if orig_brand_render:
            render.load_brand = orig_brand_render
        if orig_brand_qc:
            qc.load_brand = orig_brand_qc
        if orig_brand_plan:
            plan.load_brand = orig_brand_plan
        if orig_brand_plangen:
            plan_gen.load_brand = orig_brand_plangen


def print_table(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 90)
    print(f"{'Video ID':<10} | {'SKU':<12} | {'Final Status':<15} | {'Posts (platform:status:ext_id)'}")
    print("-" * 90)
    for v in summary["videos"]:
        posts_str = ", ".join(
            f"{p['platform']}:{p['status']}:{p['external_id']}"
            for p in v["posts"]
        )
        print(f"{v['id']:<10} | {v['sku']:<12} | {v['status']:<15} | {posts_str}")
    print("=" * 90)

    stages = summary["stages"]
    print("\nElapsed Seconds per Stage:")
    for stage, sec in sorted(stages.items()):
        if stage != "total":
            print(f"  - {stage.capitalize():<12}: {sec:.2f} s")
    print(f"  - {'Total':<12}: {stages.get('total', 0.0):.2f} s\n")

    if summary["all_completed"] and summary["all_dryrun"]:
        print("[SUCCESS] All videos completed and all posts published with DRYRUN.")
    else:
        print("[FAILURE] Not all videos completed or some posts lack DRYRUN external_id.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run end-to-end DRY_RUN pipeline test."
    )
    parser.add_argument(
        "--videos",
        type=int,
        default=10,
        help="Number of videos to test (default: 10)",
    )
    args = parser.parse_args()

    success, _ = run_dryrun_pipeline(num_videos=args.videos, verbose=True)
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
