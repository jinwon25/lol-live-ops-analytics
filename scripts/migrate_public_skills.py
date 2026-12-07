"""검증된 프로젝트 스킬을 전역으로 복사한 후 선택적으로 로컬 사본을 정리한다."""

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[1] / '.agents' / 'skills'
MANIFEST_NAME = 'installed-manifest.json'


def git_blob_hash(data: bytes) -> str:
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def skill_entries(entries: list[dict], name: str) -> list[dict]:
    prefix = name + '/'
    return [{**entry, 'path': entry['path'][len(prefix) :]} for entry in entries if entry['path'].startswith(prefix)]


def verify_tree(root: Path, entries: list[dict], *, exact: bool = False) -> None:
    expected = set()
    for entry in entries:
        relative = Path(entry['path'])
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('매니페스트에 허용되지 않은 경로가 있습니다.')
        file = root / relative
        if not file.resolve().is_relative_to(root.resolve()) or file.is_symlink():
            raise ValueError('스킬 파일이 설치 경로 밖을 가리킵니다.')
        if not file.is_file() or git_blob_hash(file.read_bytes()) != entry['git_blob_sha']:
            raise ValueError(f'파일 무결성 확인 실패: {relative}')
        expected.add(relative.as_posix())
    if exact:
        actual = set()
        for file in root.rglob('*'):
            if file.is_symlink():
                raise ValueError('심볼릭 링크가 있는 로컬 사본은 자동 정리하지 않습니다.')
            if file.is_file():
                actual.add(file.relative_to(root).as_posix())
        if actual != expected:
            raise ValueError('별도 파일이 추가된 로컬 사본은 자동 정리하지 않습니다.')


def migrate(source: Path, destination: Path, *, cleanup: bool = False, dry_run: bool = False) -> list[str]:
    source = source.resolve()
    destination = destination.resolve()
    if destination == source or destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError('전역 설치 경로와 원본 경로가 겹칩니다.')
    manifest = json.loads((source / MANIFEST_NAME).read_text(encoding='utf-8'))
    names = [item['name'] for item in manifest['sources']]
    if len(set(names)) != len(names) or any(Path(name).name != name or name in {'.', '..'} for name in names):
        raise ValueError('잘못된 스킬 이름입니다.')
    entries = manifest['files']
    for name in names:
        selected = skill_entries(entries, name)
        if not any(entry['path'] == 'SKILL.md' for entry in selected):
            raise ValueError(f'SKILL.md 누락: {name}')
        verify_tree(source / name, selected, exact=cleanup)
        if (destination / name).exists():
            verify_tree(destination / name, selected)
    if dry_run:
        return names
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.game-skills-', dir=destination) as staging:
        staging_root = Path(staging)
        if staging_root.resolve().parent != destination:
            raise ValueError('임시 설치 경로 확인 실패')
        for name in names:
            target = destination / name
            if target.exists():
                continue
            shutil.copytree(source / name, staging_root / name)
            selected = skill_entries(entries, name)
            verify_tree(staging_root / name, selected)
            (staging_root / name).rename(target)
    verify_tree(destination, entries)
    receipt = destination / 'game-public-skills-manifest.json'
    receipt_data = {**manifest, 'scope': 'global'}
    if receipt.exists() and json.loads(receipt.read_text(encoding='utf-8')) != receipt_data:
        raise ValueError('기존 전역 설치 기록을 덮어쓰지 않았습니다. 로컬 사본은 유지했습니다.')
    receipt.write_text(json.dumps(receipt_data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if cleanup:
        for name in names:
            target = source / name
            if target.is_symlink() or target.resolve().parent != source:
                raise ValueError('로컬 정리 경로 확인 실패')
            selected = skill_entries(entries, name)
            verify_tree(target, selected, exact=True)
            shutil.rmtree(target)
        (source / MANIFEST_NAME).unlink()
        if not any(source.iterdir()):
            source.rmdir()
    return names


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_destination = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex'))) / 'skills'
    parser.add_argument('--dest', type=Path, default=default_destination)
    parser.add_argument('--cleanup-local', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    try:
        names = migrate(SOURCE_ROOT, args.dest, cleanup=args.cleanup_local, dry_run=args.dry_run)
    except (OSError, ValueError, KeyError) as error:
        print(f'이관 중단: {error}')
        return 1
    print(('검증 완료 (변경 없음): ' if args.dry_run else '전역 이관 확인: ') + ', '.join(names))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
