"""KR 솔로랭크 아브실골(IRON~GOLD) 최근 경기 표본을 BFS 연쇄 확장으로 수집하고 집계를 검증한다."""

import json
import os
import subprocess
from pathlib import Path

import pendulum
from airflow.sdk import dag, task


@dag(schedule=None, start_date=pendulum.datetime(2026, 11, 1, tz='UTC'), catchup=False)
def riot_recent_matches():
    @task
    def sync_catalogue():
        subprocess.run([os.environ['SERVICE_PYTHON'], 'scripts/sync_catalogue.py'], check=True)

    @task
    def collect_matches(logical_date=None):
        # 같은 4시간 구간의 재실행은 같은 조회 기간 [end-14일, end)를 쓴다.
        # 기존 current_meta.json은 삭제하지 않아 패치 전환 시 collect_riot_meta.py가 meta_history.json으로 자동 아카이브한다.
        moment = (logical_date or pendulum.now('UTC')).in_timezone('UTC')
        end = moment.start_of('day').add(hours=moment.hour // 4 * 4)
        subprocess.run(
            [
                os.environ['SERVICE_PYTHON'],
                'scripts/collect_riot_meta.py',
                '--tiers',
                'IRON',
                'BRONZE',
                'SILVER',
                'GOLD',
                '--rotate-divisions',
                '--seeds',
                '24',
                '--per-seed',
                '15',
                '--pages',
                '2',
                '--days',
                '14',
                # 패치 전체 기간 누적 상한. 실행당 비용은 --max-calls(개인/개발 키 100회/2분 기준 약 10분)로 제한한다.
                '--matches',
                '20000',
                '--max-calls',
                '480',
                '--bfs-expansion',
                '--adaptive-rate',
                '--end',
                end.isoformat(),
            ],
            check=True,
        )

    @task
    def validate_report():
        catalogue = json.loads(Path('service/data/catalogue.json').read_text(encoding='utf-8'))
        expected_patch = '.'.join(str(catalogue['version']).split('.')[:2])
        status_path = Path('.local/last-collection-status.json')
        if status_path.is_file():
            last_status = json.loads(status_path.read_text(encoding='utf-8'))
            if last_status.get('stopped'):
                raise ValueError(f"수집 중단: {last_status['stopped']}")
            if (
                last_status.get('patch') == expected_patch
                and int(last_status.get('games', 0)) == 0
                and int(last_status.get('calls_this_run', 0)) > 0
                and int(last_status.get('excluded_this_run', 0)) > 0
            ):
                # 패치 직후(점검 직후) 신규 패치 완료 경기가 아직 0건이면 기존 집계를 보존하고 다음 주기에 재수집한다.
                print(
                    f'신규 패치({expected_patch}) 완료 경기 0건(이전 패치 제외 {last_status["excluded_this_run"]}건) — 다음 주기에 재수집합니다.'
                )
                return
        report = json.loads(Path('service/data/current_meta.json').read_text(encoding='utf-8'))
        if (
            report['collection']['stopped']
            or not report['games']
            or report['participants'] != 10 * report['games']
            or report['scope']['patch'] != expected_patch
        ):
            raise ValueError('수집 중단, 패치 불일치, 또는 경기·참여자 수 불일치')

    sync_catalogue() >> collect_matches() >> validate_report()


riot_recent_matches_dag = riot_recent_matches()
