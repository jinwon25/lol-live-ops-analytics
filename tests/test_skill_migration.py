import json
import tempfile
import unittest
from pathlib import Path

from scripts.migrate_public_skills import git_blob_hash, migrate


class SkillMigrationTests(unittest.TestCase):
    def fixture(self, root):
        source = root / 'local'
        (source / 'sample').mkdir(parents=True)
        data = b'---\nname: sample\n---\n'
        (source / 'sample' / 'SKILL.md').write_bytes(data)
        manifest = {
            'sources': [{'name': 'sample'}],
            'files': [{'path': 'sample/SKILL.md', 'git_blob_sha': git_blob_hash(data)}],
        }
        (source / 'installed-manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        return source

    def test_copy_is_verified_before_source_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = self.fixture(root)
            destination = root / 'global'
            self.assertEqual(migrate(source, destination, cleanup=True), ['sample'])
            self.assertTrue((destination / 'sample/SKILL.md').is_file())
            self.assertTrue((destination / 'game-public-skills-manifest.json').is_file())
            self.assertFalse(source.exists())

    def test_existing_conflict_does_not_overwrite_or_remove_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = self.fixture(root)
            destination = root / 'global'
            (destination / 'sample').mkdir(parents=True)
            (destination / 'sample/SKILL.md').write_text('user-owned', encoding='utf-8')
            with self.assertRaises(ValueError):
                migrate(source, destination, cleanup=True)
            self.assertEqual((destination / 'sample/SKILL.md').read_text(), 'user-owned')
            self.assertTrue((source / 'sample/SKILL.md').exists())

    def test_dry_run_and_unknown_local_files_preserve_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = self.fixture(root)
            destination = root / 'global'
            migrate(source, destination, cleanup=True, dry_run=True)
            self.assertFalse(destination.exists())
            (source / 'sample/user-note.txt').write_text('preserve', encoding='utf-8')
            with self.assertRaises(ValueError):
                migrate(source, destination, cleanup=True)
            self.assertTrue((source / 'sample/user-note.txt').exists())
            self.assertFalse(destination.exists())
