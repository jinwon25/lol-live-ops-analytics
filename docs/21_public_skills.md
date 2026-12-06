# 공개 스킬 검토·전역 이관 안내 — 2026-11-15

스타 수가 많은 원저자 저장소에서 프로젝트에 맞는 스킬 다섯 개를 골라 원본 커밋에 고정했다. 스킬·참고 문서·보조 스크립트와 제공된 라이선스·고지를 포함한 **80개 파일의 Git blob 해시**를 확인했다. 처음 실행 환경에서는 쓰기 제한으로 전역 이관을 마치지 못했고, 2026-12-06에 쓰기 권한이 있는 환경에서 이관과 로컬 사본 정리를 마쳤다.

## 선택과 버전

| 로컬 스킬 | 원저자 저장소·확인 당시 스타 | 고정 커밋 | 적용 |
| --- | --- | --- | --- |
| `verification-before-completion` | [obra/superpowers](https://github.com/obra/superpowers) · 317,528 | `22f0b463e7a5e579904dd6211a520321035526f7` | 완료 전 실제 검증 |
| `webapp-testing` | [anthropics/skills](https://github.com/anthropics/skills) · 194,477 | `1780c5e5a552fd4d1c9d6a7b0cab26b0c2bef064` | 격리된 웹앱 테스트 |
| `ponytail` | [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) · 190,735 | `96608e078b2d5ea607c5c3b8b5a54d1c1fba6846` | 기존 구조 재사용·작은 변경 |
| `impeccable` | [pbakaus/impeccable](https://github.com/pbakaus/impeccable) · 110,051 | `1995764b4936f2bfbf4eb719cb37b384a45ceacb` | UI 보강·접근성·복구 흐름 |
| `web-design-guidelines` | [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) · 34,056 | `1a2c79d4e6c4a2283dc2c614b6538cbe1ed5ca62` | 웹 인터페이스 검사 |

스타 수는 2026-11-15에 GitHub 저장소 API에서 확인했다. 인기도를 선별 기준으로 사용했고, 스킬의 성능·안전성이 독립적으로 입증되었다는 뜻으로 사용하지 않는다. Ponytail·Superpowers의 MIT, Impeccable의 Apache-2.0·NOTICE, Anthropic 스킬의 Apache-2.0 파일을 보존했다. Vercel의 이 스킬 디렉터리와 루트에서 라이선스 파일은 확인되지 않아 임의로 MIT를 붙이지 않았다.

공식 설치 도우미의 CLI 옵션을 확인했다. 그 도우미의 네트워크 권한은 현재 실행 환경에서 사용할 수 없어 연결된 GitHub 도구로 원문을 받아 설치 파일을 구성했다. 훅·전역 설정·사용자 AGENTS 지침은 변경하지 않았고, 내려받은 보조 코드나 바이너리를 임의로 실행하지 않았다. Impeccable의 엔진 바이너리는 포함하지 않으며 최초 실행 시 공식 런처의 버전·체크섬 검증 경로를 사용한다. 네트워크가 제한되면 원본 스킬의 실행기 미지원 대체 절차를 따른다.

## 이관 경과

준비한 사본은 `D:\프로젝트\game\.agents\skills`에 두고, 매니페스트 `installed-manifest.json`에 출처·커밋·파일 해시를 기록했다. 이 디렉터리는 Git과 Docker 빌드에서 제외한다.

요청한 전역 위치는 `C:\Users\yun72_92xubzr\.codex\skills`다. 2026-11-15 실행 환경에서는 폴더를 만들려다 `PermissionError: WinError 5`가 발생했다. 사용자가 설치를 승인했어도 실행 환경의 파일 쓰기 권한은 따로 제한되어 있었다.

2026-12-06에 다른 실행 환경에서 dry-run 검증을 통과한 뒤 `--cleanup-local`로 이관했다. 다섯 스킬이 전역 위치에 설치되었고 스크립트의 전역 재검증을 통과했다. 그 뒤 로컬 사본과 매니페스트를 정리했다. 기존 전역 스킬 `humanize-korean`은 그대로 남아 있다.

## 이관 도구

[이관 스크립트](../scripts/migrate_public_skills.py)는 외부 네트워크 없이 준비된 파일을 복사한다. 먼저 원본을 검증하고, 기존 전역 폴더가 다르면 덮어쓰지 않는다. 임시 디렉터리에서 해시를 확인해 설치하고 전체 전역 파일을 다시 검증한다. `--cleanup-local`을 지정한 경우에만 그 뒤 이번 다섯 개의 로컬 사본과 매니페스트를 정리한다. 로컬 사본에 별도 파일·심볼릭 링크가 있으면 정리를 거부한다. 다른 전역 스킬이나 프로젝트 파일은 삭제하지 않는다.

프로젝트 루트에서 검증만 수행:

```powershell
python scripts/migrate_public_skills.py --dry-run --cleanup-local
```

이 검증은 파일 무결성과 충돌 검사이며 전역 쓰기 권한 확인은 아니다. 전역 폴더를 쓸 수 있는 실행 환경에서 이전과 정리:

```powershell
python scripts/migrate_public_skills.py --cleanup-local
```

기본 대상은 `CODEX_HOME/skills`이며 환경 변수가 없으면 현재 사용자의 `.codex/skills`다. 다른 명시적 전역 위치는 `--dest`로 지정한다. 완료되면 전역의 `game-public-skills-manifest.json`에 검증 기록을 남긴다. 다음 턴부터 설치된 스킬을 사용할 수 있으며 `$ponytail`, `$impeccable`, `$verification-before-completion`, `$webapp-testing`, `$web-design-guidelines`로 요청할 수 있다.

도구 자체는 임시 폴더에서 복사·검증 후 정리, 기존 전역 충돌 보존, dry-run 무변경, 별도 로컬 파일 보호를 검사했다. 실제 전역 이전은 2026-12-06에 완료했다.
