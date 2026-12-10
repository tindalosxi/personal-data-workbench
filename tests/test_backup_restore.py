"""用临时目录验证备份碰撞和恢复流程。"""
import datetime
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "scripts")]
import backup
import server


class BackupRestoreTest(unittest.TestCase):
    def test_backups_created_within_one_second_remain_restorable(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / "data"
            archive_dir = root / "backups"
            profile = data / "profile" / "demo.txt"
            profile.parent.mkdir(parents=True)
            config = data / "agent" / "config.json"
            config.parent.mkdir()
            config.write_text("{}", encoding="utf-8")
            (root / "scripts").mkdir()
            shutil.copy2(ROOT / "scripts" / "backup.py", root / "scripts")
            frozen_clock = SimpleNamespace(datetime=SimpleNamespace(
                now=lambda: datetime.datetime(2026, 12, 10, 12, 0)))
            with patch.multiple(backup, ROOT=root, DATA=data, DEST=archive_dir,
                                MANIFEST=archive_dir / ".manifest.json", datetime=frozen_clock):
                with patch.object(sys, "argv", ["backup.py", "--force"]):
                    profile.write_text("旧档案", encoding="utf-8")
                    self.assertEqual(backup.main(), 0)
                    old = next(archive_dir.glob("data-*.zip"))
                    profile.write_text("新档案", encoding="utf-8")
                    self.assertEqual(backup.main(), 0)
            self.assertEqual(len(list(archive_dir.glob("data-*.zip"))), 2)
            with zipfile.ZipFile(old) as archive:
                self.assertEqual(archive.read("data/profile/demo.txt").decode(), "旧档案")
                self.assertNotIn("data/agent/config.json", archive.namelist())

            with patch.multiple(server, ROOT=root, BACKUPS=archive_dir):
                broken = archive_dir / "data-20261210-120001.zip"
                broken.write_bytes(old.read_bytes()[:12])
                self.assertFalse(server._restore_backup(broken.name)["ok"])
                self.assertEqual(profile.read_text(encoding="utf-8"), "新档案")

                legacy = archive_dir / "data-20261210-115959.zip"
                shutil.copy2(old, legacy)
                names_before = set(archive_dir.glob("data-*.zip"))
                result = server._restore_backup(legacy.name)
                self.assertTrue(result["ok"], result)
                self.assertEqual(profile.read_text(encoding="utf-8"), "旧档案")
                self.assertEqual(config.read_text(encoding="utf-8"), "{}")
                safety, = set(archive_dir.glob("data-*.zip")) - names_before
                with zipfile.ZipFile(safety) as archive:
                    self.assertEqual(archive.read("data/profile/demo.txt").decode(), "新档案")

    def test_write_failure_rolls_back_already_replaced_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / "target"
            target.write_text("current", encoding="utf-8")
            new_file = root / "new"
            stage = root / "stage"
            stage.mkdir()
            drafts = [stage / str(i) for i in range(3)]
            for draft in drafts:
                draft.write_text("from archive", encoding="utf-8")
            replace = Path.replace

            def fail_last(path, destination):
                if path == drafts[-1]:
                    raise PermissionError("测试目标文件被占用")
                return replace(path, destination)

            with patch.object(Path, "replace", fail_last):
                with self.assertRaises(PermissionError):
                    server._apply_restored_files(
                        dict(zip([target, new_file, root / "locked"], drafts)), stage)

            self.assertEqual(target.read_text(encoding="utf-8"), "current")
            self.assertFalse(new_file.exists())


if __name__ == "__main__":
    unittest.main()
