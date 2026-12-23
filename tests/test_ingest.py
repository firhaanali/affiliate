from __future__ import annotations

from unittest.mock import MagicMock
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config.settings import settings
import db.session
from db.models import Base, Product, SourceType, Video, VideoStatus
from affiliate.celery_app import scan_drive
from affiliate.ingest.drive import DriveFile, download
from affiliate.ingest.scan import parse_skus, scan_folder


@pytest.fixture()
def db_session(monkeypatch):
    eng = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(eng)
    monkeypatch.setattr(
        db.session,
        "SessionLocal",
        sessionmaker(bind=eng, autoflush=False, expire_on_commit=False),
    )


def test_parse_skus_multiple_products():
    assert parse_skus("sepatu-01+kaoskaki-02.mp4") == ["SEPATU-01", "KAOSKAKI-02"]
    assert parse_skus("A-1+A-1.mp4") == ["A-1"]
    assert parse_skus("A-1.mp4") == ["A-1"]
    assert parse_skus("A-1+bad sku.mp4") is None
    assert parse_skus("+".join(f"S{i}" for i in range(6)) + ".mp4") is None


def test_parse_skus_single_product_cases():
    assert parse_skus("GMS-ALYA-01.mp4") == ["GMS-ALYA-01"]
    assert parse_skus("gms-alya-01.mp4") == ["GMS-ALYA-01"]
    assert parse_skus("  gms-alya-01.mp4  ") == ["GMS-ALYA-01"]
    assert parse_skus("GMS ALYA.mp4") is None
    assert parse_skus("A" * 65 + ".mp4") is None
    assert parse_skus("A" * 64 + ".mp4") == ["A" * 64]
    assert parse_skus(".mp4") is None
    assert parse_skus("") is None
    assert parse_skus("-GMS.mp4") is None
    assert parse_skus("_GMS.mp4") is None
    assert parse_skus("GMS_ALYA-01.MP4") == ["GMS_ALYA-01"]


def test_new_file_creates_one_video_and_dispatches(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "drive_final_folder_id", "folder_test")

    with db.session.get_session() as s:
        s.add(Product(sku="GMS-ALYA-01", name="Gamis Alya", price=189000))

    fake_file = DriveFile(
        id="drive_id_1",
        name="GMS-ALYA-01.mp4",
        md5="md5_checksum_1",
        size=1024,
    )
    monkeypatch.setattr("affiliate.ingest.drive.list_videos", lambda folder_id: [fake_file])

    def fake_download(file_id, dest):
        dest.write_bytes(b"sample video bytes")

    monkeypatch.setattr("affiliate.ingest.drive.download", fake_download)

    dispatched = []
    monkeypatch.setattr(
        "affiliate.ingest.scan.dispatch_next",
        lambda vid, status: dispatched.append((vid, status)),
    )

    count = scan_folder()
    assert count == 1

    with db.session.get_session() as s:
        videos = s.scalars(select(Video)).all()
        assert len(videos) == 1
        v = videos[0]
        assert v.drive_file_id == "drive_id_1"
        assert v.checksum == "md5_checksum_1"
        assert v.sku == "GMS-ALYA-01"
        assert v.file_name == "GMS-ALYA-01.mp4"
        assert v.source_type == SourceType.final
        assert v.status == VideoStatus.discovered
        vid = v.id

    expected_path = tmp_path / "incoming" / f"{vid}.mp4"
    assert expected_path.exists()
    assert expected_path.read_bytes() == b"sample video bytes"
    assert dispatched == [(vid, VideoStatus.discovered)]


def test_second_scan_creates_nothing(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "drive_final_folder_id", "folder_test")

    fake_file = DriveFile(
        id="drive_id_1",
        name="GMS-ALYA-01.mp4",
        md5="md5_checksum_1",
        size=1024,
    )
    monkeypatch.setattr("affiliate.ingest.drive.list_videos", lambda folder_id: [fake_file])
    monkeypatch.setattr(
        "affiliate.ingest.drive.download",
        lambda file_id, dest: dest.write_bytes(b"content"),
    )

    dispatched = []
    monkeypatch.setattr(
        "affiliate.ingest.scan.dispatch_next",
        lambda vid, status: dispatched.append((vid, status)),
    )

    first_count = scan_folder()
    assert first_count == 1
    assert len(dispatched) == 1

    second_count = scan_folder()
    assert second_count == 0
    assert len(dispatched) == 1

    with db.session.get_session() as s:
        assert len(s.scalars(select(Video)).all()) == 1


def test_same_md5_under_different_drive_id_is_skipped(
    db_session, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "drive_final_folder_id", "folder_test")
    monkeypatch.setattr(settings, "drive_done_folder_id", "")

    file1 = DriveFile(id="drive_1", name="ORIGINAL.mp4", md5="md5_duplicate", size=500)
    file2 = DriveFile(id="drive_2", name="REUPLOAD.mp4", md5="md5_duplicate", size=500)

    monkeypatch.setattr(
        "affiliate.ingest.drive.list_videos", lambda folder_id: [file1, file2]
    )
    monkeypatch.setattr(
        "affiliate.ingest.drive.download",
        lambda file_id, dest: dest.write_bytes(b"video"),
    )
    monkeypatch.setattr("affiliate.ingest.scan.dispatch_next", lambda vid, st: True)

    count = scan_folder()
    assert count == 1

    with db.session.get_session() as s:
        videos = s.scalars(select(Video)).all()
        assert len(videos) == 1
        assert videos[0].drive_file_id == "drive_1"


def test_failed_download_leaves_no_video_and_no_part_file(
    db_session, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "drive_final_folder_id", "folder_test")

    file_fail = DriveFile(id="f_fail", name="FAIL.mp4", md5="md5_fail", size=100)
    file_ok = DriveFile(id="f_ok", name="OK.mp4", md5="md5_ok", size=200)

    monkeypatch.setattr(
        "affiliate.ingest.drive.list_videos", lambda folder_id: [file_fail, file_ok]
    )

    def simulated_download(file_id, dest):
        part = dest.with_suffix(dest.suffix + ".part")
        part.write_bytes(b"partial content")
        if file_id == "f_fail":
            part.unlink()
            raise IOError("connection reset mid-download")
        part.replace(dest)

    monkeypatch.setattr("affiliate.ingest.drive.download", simulated_download)
    dispatched = []
    monkeypatch.setattr(
        "affiliate.ingest.scan.dispatch_next",
        lambda vid, st: dispatched.append((vid, st)),
    )

    with pytest.raises(RuntimeError, match="1 failure"):
        scan_folder()

    incoming_dir = tmp_path / "incoming"
    part_files = list(incoming_dir.glob("*.part"))
    assert part_files == []

    with db.session.get_session() as s:
        videos = s.scalars(select(Video)).all()
        assert len(videos) == 1
        assert videos[0].drive_file_id == "f_ok"
        ok_id = videos[0].id

    assert (incoming_dir / f"{ok_id}.mp4").exists()
    assert dispatched == [(ok_id, VideoStatus.discovered)]


def test_part_is_never_visible_at_final_path(tmp_path, monkeypatch):
    dest = tmp_path / "incoming" / "output.mp4"
    part = dest.with_suffix(".mp4.part")

    mock_service = MagicMock()
    monkeypatch.setattr("affiliate.ingest.drive.get_drive_service", lambda: mock_service)

    class FakeDownloader:
        def __init__(self, fd):
            self.fd = fd
            self.step = 0

        def next_chunk(self):
            self.step += 1
            self.fd.write(b"chunk")
            assert not dest.exists()
            assert part.exists()
            return MagicMock(), (self.step >= 2)

    monkeypatch.setattr(
        "affiliate.ingest.drive.MediaIoBaseDownload",
        lambda fd, req: FakeDownloader(fd),
    )

    download("file_abc", dest)

    assert dest.exists()
    assert not part.exists()
    assert dest.read_bytes() == b"chunkchunk"

    dest_fail = tmp_path / "incoming" / "output_fail.mp4"
    part_fail = dest_fail.with_suffix(".mp4.part")

    class FailingDownloader:
        def __init__(self, fd):
            self.fd = fd

        def next_chunk(self):
            self.fd.write(b"corrupt")
            raise RuntimeError("disk full")

    monkeypatch.setattr(
        "affiliate.ingest.drive.MediaIoBaseDownload",
        lambda fd, req: FailingDownloader(fd),
    )

    with pytest.raises(RuntimeError, match="disk full"):
        download("file_fail", dest_fail)

    assert not dest_fail.exists()
    assert not part_fail.exists()


def test_scan_drive_celery_task(monkeypatch):
    monkeypatch.setattr("affiliate.ingest.scan.scan_folder", lambda: 3)
    assert scan_drive() == 3


def test_sku_missing_still_ingests(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "drive_final_folder_id", "folder_test")

    fake_file = DriveFile(
        id="d_no_sku",
        name="not_a_valid_sku!.mp4",
        md5="md5_no_sku",
        size=1024,
    )
    monkeypatch.setattr("affiliate.ingest.drive.list_videos", lambda folder_id: [fake_file])
    monkeypatch.setattr(
        "affiliate.ingest.drive.download", lambda fid, dest: dest.write_bytes(b"ok")
    )
    monkeypatch.setattr("affiliate.ingest.scan.dispatch_next", lambda vid, st: True)

    count = scan_folder()
    assert count == 1

    with db.session.get_session() as s:
        v = s.scalars(select(Video)).one()
        assert v.sku is None
        assert v.file_name == "not_a_valid_sku!.mp4"
        assert v.status == VideoStatus.discovered


def test_music_folder_videos_are_marked_without_narration(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "drive_final_folder_id", "folder_final")
    monkeypatch.setattr(settings, "drive_music_folder_id", "folder_music")
    files = {
        "folder_final": DriveFile(id="d1", name="GMS-ALYA-01.mp4", md5="m1", size=1),
        "folder_music": DriveFile(id="d2", name="GMS-ALYA-02.mp4", md5="m2", size=1),
    }
    monkeypatch.setattr("affiliate.ingest.drive.list_videos", lambda folder_id: [files[folder_id]])
    monkeypatch.setattr("affiliate.ingest.drive.download", lambda file_id, dest: dest.write_bytes(b"x"))
    monkeypatch.setattr("affiliate.ingest.scan.dispatch_next", lambda vid, status: True)

    assert scan_folder() == 2
    with db.session.get_session() as s:
        by_file = {v.file_name: v.has_narration for v in s.scalars(select(Video))}
    assert by_file == {"GMS-ALYA-01.mp4": True, "GMS-ALYA-02.mp4": False}


def test_multi_product_file_stores_primary_and_extra_skus(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "drive_final_folder_id", "folder_test")
    with db.session.get_session() as s:
        s.add_all([Product(sku="SEPATU-01", name="Sepatu"), Product(sku="KAOSKAKI-02", name="Kaos Kaki")])
    fake_file = DriveFile(id="d2", name="sepatu-01+kaoskaki-02.mp4", md5="m2", size=1)
    monkeypatch.setattr("affiliate.ingest.drive.list_videos", lambda folder_id: [fake_file])
    monkeypatch.setattr("affiliate.ingest.drive.download", lambda file_id, dest: dest.write_bytes(b"v"))
    monkeypatch.setattr("affiliate.ingest.scan.dispatch_next", lambda vid, status: None)
    assert scan_folder() == 1
    with db.session.get_session() as s:
        v = s.scalars(select(Video)).one()
        assert (v.sku, v.extra_skus) == ("SEPATU-01", ["KAOSKAKI-02"])


def _scan_one(tmp_path, monkeypatch, name, products):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "drive_final_folder_id", "folder_test")
    with db.session.get_session() as s:
        s.add_all(products)
    fake_file = DriveFile(id="d9", name=name, md5="m9", size=1)
    monkeypatch.setattr("affiliate.ingest.drive.list_videos", lambda folder_id: [fake_file])
    monkeypatch.setattr("affiliate.ingest.drive.download", lambda file_id, dest: dest.write_bytes(b"v"))
    monkeypatch.setattr("affiliate.ingest.scan.dispatch_next", lambda vid, status: None)
    assert scan_folder() == 1
    with db.session.get_session() as s:
        return s.scalars(select(Video)).one()


def test_product_is_guessed_from_a_natural_file_name(db_session, tmp_path, monkeypatch):
    video = _scan_one(tmp_path, monkeypatch, "Refi set rock.mp4",
                      [Product(sku="REFI", name="Refi One Set"), Product(sku="LUNA", name="Luna Dress")])
    assert (video.sku, video.extra_skus) == ("REFI", [])
    assert video.pre_edited is True


def test_unknown_sku_name_falls_back_to_the_guess(db_session, tmp_path, monkeypatch):
    video = _scan_one(tmp_path, monkeypatch, "refi-set.mp4", [Product(sku="REFI", name="Refi One Set")])
    assert video.sku == "REFI"


def test_unrecognised_file_waits_for_a_product_and_follows_the_edited_setting(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "drive_pre_edited", False)
    video = _scan_one(tmp_path, monkeypatch, "IMG_2041.mp4", [Product(sku="REFI", name="Refi One Set")])
    assert video.sku is None and video.pre_edited is False


def test_duplicate_copy_is_moved_to_the_done_folder(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "drive_final_folder_id", "folder_test")
    monkeypatch.setattr(settings, "drive_done_folder_id", "folder_done")
    with db.session.get_session() as s:
        s.add(Video(drive_file_id="first", checksum="same", source_type=SourceType.final,
                    file_name="a.mp4", status=VideoStatus.completed))
    copies = [DriveFile(id="first", name="a.mp4", md5="same", size=1), DriveFile(id="copy", name="a (1).mp4", md5="same", size=1)]
    monkeypatch.setattr("affiliate.ingest.drive.list_videos", lambda folder_id: copies)
    moved = []
    monkeypatch.setattr("affiliate.ingest.drive.move_file", lambda file_id, folder: moved.append((file_id, folder)))
    assert scan_folder() == 0
    assert moved == [("copy", "folder_done")]
