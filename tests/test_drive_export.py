import re

from affiliate.publish import drive_export


class FakeFiles:
    def __init__(self):
        self.items = []
        self.uploads = 0

    def list(self, q, **kw):
        name = re.search(r"name = '((?:[^'\\]|\\.)*)'", q).group(1).replace("\\'", "'")
        parent = re.search(r"'([^']+)' in parents", q).group(1)
        folder = "mimeType = " in q
        hits = [i for i in self.items if i["name"] == name and i["parent"] == parent and i["folder"] == folder]
        return _Exec({"files": [{"id": h["id"]} for h in hits]})

    def create(self, body, media_body=None, **kw):
        item = {
            "id": f"id{len(self.items)}", "name": body["name"], "parent": body["parents"][0],
            "folder": body.get("mimeType") == drive_export.FOLDER_MIME,
        }
        self.items.append(item)
        if media_body is not None:
            self.uploads += 1
        return _Exec({"id": item["id"]})


class _Exec:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class FakeService:
    def __init__(self):
        self._files = FakeFiles()

    def files(self):
        return self._files


def test_upload_pack_creates_folder_tree_and_is_idempotent(tmp_path, monkeypatch):
    service = FakeService()
    monkeypatch.setattr(drive_export, "_service", lambda: service)
    monkeypatch.setattr(drive_export, "MediaFileUpload", lambda path, resumable: path)
    video, text = tmp_path / "v1.mp4", tmp_path / "v1.txt"
    video.write_bytes(b"x")
    text.write_text("caption")

    link = drive_export.upload_pack("tiktok", "SKU-1", [video, text])
    folders = [i["name"] for i in service.files().items if i["folder"]]
    assert folders == [drive_export.ROOT_FOLDER, "tiktok", "SKU-1"]
    sku_folder = next(i["id"] for i in service.files().items if i["name"] == "SKU-1")
    assert link == f"https://drive.google.com/drive/folders/{sku_folder}"
    assert service.files().uploads == 2

    assert drive_export.upload_pack("tiktok", "SKU-1", [video, text]) == link
    assert service.files().uploads == 2
    assert len(service.files().items) == 5


def test_disabled_without_refresh_token(monkeypatch):
    monkeypatch.setattr(drive_export.settings, "drive_refresh_token", "")
    assert drive_export.enabled() is False
