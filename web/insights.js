'use strict';
(() => {
  let data=null, lowEloGuide=null, patchHistory=null, role='BOT', tierFilter='all', tierSort='score', selectedTierBand='ALL', draftOpponent='';
  const roleNames={TOP:'탑',JUNGLE:'정글',MID:'미드',BOT:'원딜',SUPPORT:'서포터'};
  const tierBandLabels={ALL:'전체 아브실골',IRON:'아이언',BRONZE:'브론즈',SILVER:'실버',GOLD:'골드'};

  function miniRuneImg(perkId) {
    const img = node('img', undefined, 'mini-meta-rune');
    img.src = `/assets/images/runes/${perkId}.png`;
    img.alt = '';
    img.width = 16;
    img.height = 16;
    img.decoding = 'async';
    img.addEventListener('error', () => { img.hidden = true; });
    return img;
  }
  function miniItemStrip(topItems) {
    if (!Array.isArray(topItems) || !topItems.length || !window.GameIcons?.itemStrip) return null;
    return window.GameIcons.itemStrip(topItems.slice(0, 3).map(x => x.item_id), true);
  }

  function formatDurationMinSec(sec) {
    if (!Number.isFinite(sec)) return '—';
    const m = Math.floor(sec / 60), s = Math.round(sec % 60);
    return `${m}분 ${String(s).padStart(2, '0')}초`;
  }
  function shortSlotLabel(raw) {
    if (!raw) return '상황 선택';
    if (raw.includes('주력 선픽')) return '주력 선픽';
    if (raw.includes('대안')) return '대안·보완';
    if (raw.includes('밴 경계')) return '밴 경계';
    return '상황 선택';
  }
  function difficultyBadge(diff) {
    const d = Number(diff);
    if (!Number.isFinite(d)) return { label: '—', level: 0, cls: '' };
    if (d <= 3) return { label: `쉬움 (${d})`, level: 1, cls: 'is-easy' };
    if (d <= 6) return { label: `보통 (${d})`, level: 2, cls: 'is-mid' };
    return { label: `숙련 (${d})`, level: 3, cls: 'is-hard' };
  }
  function renderLowEloRoleGuide() {
    const box=$('low-elo-role-guide');
    if (!box) return;
    box.replaceChildren();
    const pb=lowEloGuide?.available ? lowEloGuide.playbooks?.[role] : null;
    const allTierRows=lowEloGuide?.available ? (lowEloGuide.tiers_by_role?.[role] || []) : [];
    if (!pb || !allTierRows.length) { box.hidden=true; return; }
    box.hidden=false;

    // 1. KR 메타 핵심 요약 1줄 티커 (티어표를 첫 화면 위로 끌어올림)
    const tempo = lowEloGuide.tempo_and_flow?.kr_tempo;
    const flow40 = (lowEloGuide.tempo_and_flow?.gold_flow_checkpoints || []).find(p => p.phase_pct === 40);
    const sCount = allTierRows.filter(r => r.tier === 'S').length;
    const aCount = allTierRows.filter(r => r.tier === 'A').length;

    const snapBar = node('div', undefined, 'meta-summary-bar');
    const snapItems = [
      { label: 'KR 평균 시간', value: tempo ? formatDurationMinSec(tempo.s16_kr_median_duration_sec) : '약 29분' },
      { label: '11분 우세 승률', value: flow40 ? `${flow40.large_lead_win_pct.toFixed(1)}%` : '초반 주도권 핵심' },
      { label: `${pb.role_ko} 승리 공식`, value: pb.best_style ? `${pb.best_style} ${Number(pb.best_style_win_rate_pct).toFixed(1)}%` : pb.role_ko, accent: true },
      { label: `${pb.role_ko} 티어`, value: `S티어 ${sCount} · A티어 ${aCount} (총 ${allTierRows.length})` },
    ];
    snapItems.forEach(item => {
      const cell = node('span', undefined, `meta-summary-item${item.accent ? ' is-accent' : ''}`);
      cell.append(node('small', item.label), node('strong', item.value));
      snapBar.append(cell);
    });
    box.append(snapBar);

    // 1.5. 아브실골 4티어 엠블럼 리본 (공식 티어 엠블럼 + 실시간 표본 수 + 티어 필터)
    const tierBreakdown = lowEloGuide.sources?.live_meta_tier_breakdown || data?.tier_breakdown || {};
    const tierRibbon = node('div', undefined, 'tier-emblem-ribbon');
    tierRibbon.setAttribute('role', 'group');
    tierRibbon.setAttribute('aria-label', '아브실골 티어 구간 필터');
    ['ALL', 'IRON', 'BRONZE', 'SILVER', 'GOLD'].forEach(band => {
      const btn = node('button', undefined, `tier-band-btn is-tier-${band.toLowerCase()}${selectedTierBand === band ? ' is-active' : ''}`);
      btn.type = 'button';
      btn.setAttribute('aria-pressed', String(selectedTierBand === band));
      if (band !== 'ALL' && window.GameIcons?.tierEmblem) {
        const emb = window.GameIcons.tierEmblem(band);
        if (emb) {
          emb.classList.add('tier-band-emblem');
          btn.append(emb);
        }
      }
      const txtWrap = node('span', undefined, 'tier-band-text');
      const count = band === 'ALL'
        ? (lowEloGuide.sources?.live_meta_games || data?.games || 0)
        : (tierBreakdown[band]?.games || 0);
      txtWrap.append(
        node('strong', tierBandLabels[band]),
        node('small', count > 0 ? `${Number(count).toLocaleString()}경기` : '수집 대기', 'muted'),
      );
      btn.append(txtWrap);
      btn.addEventListener('click', () => {
        selectedTierBand = band;
        renderLowEloRoleGuide();
      });
      tierRibbon.append(btn);
    });
    box.append(tierRibbon);

    // 1.8. 아브실골 3초 밴픽 도우미 (고정 3챔프 풀 + 상대 선픽 대응)
    const poolSlots = pb.recommended_pool_blueprint?.slots || [];
    if (poolSlots.length) {
      const draftCard = node('section', undefined, 'draft-helper-card');
      draftCard.setAttribute('aria-label', `${pb.role_ko} 3챔프 고정 풀 밴픽 도우미`);
      const dHead = node('div', undefined, 'draft-helper-head');
      const dTitle = node('div', undefined, 'draft-helper-title');
      const posIco = window.GameIcons?.positionIcon?.(role, 'draft-role-icon');
      if (posIco) dTitle.append(posIco);
      const dTitleText = node('div');
      dTitleText.append(
        node('h3', `${pb.role_ko} 3초 밴픽 도우미`),
        node('p', '상대 선픽을 고르면 추천 3챔프 풀 중 상성·밴 부담·숙련도 기준 최적 픽을 바로 골라줍니다.', 'muted'),
      );
      dTitle.append(dTitleText);
      const oppWrap = node('label', undefined, 'draft-opp-control');
      oppWrap.append(node('span', '상대 선픽'));
      const oppSelect = node('select');
      oppSelect.setAttribute('aria-label', `${pb.role_ko} 상대 선픽 챔피언 선택`);
      const emptyOpt = node('option', '상대 미정 (전체 3챔프 풀)');
      emptyOpt.value = '';
      oppSelect.append(emptyOpt);
      [...allTierRows]
        .sort((a, b) => String(a.champion_ko || '').localeCompare(String(b.champion_ko || ''), 'ko'))
        .forEach(c => {
          const opt = node('option', c.champion_ko);
          opt.value = c.champion_id;
          oppSelect.append(opt);
        });
      const validIds = new Set(allTierRows.map(c => c.champion_id));
      if (!validIds.has(draftOpponent)) draftOpponent = '';
      oppSelect.value = draftOpponent;
      oppSelect.addEventListener('change', () => {
        draftOpponent = oppSelect.value;
        renderLowEloRoleGuide();
      });
      oppWrap.append(oppSelect);
      dHead.append(dTitle, oppWrap);
      draftCard.append(dHead);

      const scoredSlots = poolSlots
        .filter(s => s.champion_id !== draftOpponent)
        .map((slot, idx) => {
          const fullRow = allTierRows.find(r => r.champion_id === slot.champion_id);
          const allMu = [
            ...(fullRow?.live_matchups?.easiest || []),
            ...(fullRow?.live_matchups?.hardest || []),
          ];
          const mu = draftOpponent ? allMu.find(m => m.opponent_id === draftOpponent) : null;
          const banPenalty = slot.live_silver_ban_rate_pct != null && slot.live_silver_ban_rate_pct >= 15 ? -8 : 0;
          const muBoost = mu ? (Number(mu.win_rate) - 50) * 1.4 : 0;
          return {
            slot,
            mu,
            rankScore: (Number(slot.suitability_score) || 70) + muBoost + banPenalty - idx * 1.5,
          };
        })
        .sort((a, b) => b.rankScore - a.rankScore);

      const slotsRow = node('div', undefined, 'draft-slot-grid');
      scoredSlots.forEach((entry, idx) => {
        const s = entry.slot;
        const isBest = Boolean(draftOpponent) && idx === 0;
        const btn = node('button', undefined, `draft-slot-pill${isBest ? ' is-recommended' : ''}`);
        btn.type = 'button';
        btn.title = `${s.champion_ko} 상세 빌드·스킬 보기`;
        btn.append(championPortrait(s.champion_id));
        const info = node('span', undefined, 'draft-slot-info');
        const topLine = node('span', undefined, 'draft-slot-top');
        topLine.append(
          node('strong', s.champion_ko),
          node('span', isBest ? '추천 대응' : `${idx + 1}순위`, `draft-slot-badge${isBest ? ' is-gold' : ''}`),
        );
        const muText = entry.mu
          ? `상대 전적 ${Number(entry.mu.win_rate).toFixed(1)}% (${entry.mu.games}판)`
          : `${s.damage_profile} · KR 승률 ${Number(s.kr_win_rate_pct).toFixed(1)}% · 난이도 ${s.difficulty}`;
        info.append(topLine, node('small', muText, 'muted'));
        btn.append(info);
        btn.addEventListener('click', () => champion(s.champion_id));
        slotsRow.append(btn);
      });
      draftCard.append(slotsRow);
      if (draftOpponent && pb.phases?.[0]?.check) {
        draftCard.append(node('p', `초반 15분 핵심 체크: ${pb.phases[0].check}`, 'draft-tip-line muted'));
      }
      box.append(draftCard);
    }

    // 2. 4-Card 메타 스포트라이트 (지금 바로 확인할 4챔피언)
    const topPick = allTierRows[0];
    const risingPick = [...allTierRows]
      .filter(r => ['S', 'A', 'B'].includes(r.tier) && Number.isFinite(r.recent6_delta_pp))
      .sort((a, b) => b.recent6_delta_pp - a.recent6_delta_pp)[0];
    const topCaution = (pb.caution_champions || [])[0] || allTierRows.find(r => r.kr_trap_watch);
    const topBan = (pb.priority_ban_watch || [])[0];

    const spotGrid = node('div', undefined, 'meta-spotlight-grid');
    const spotDefs = [
      topPick && {
        kicker: '1티어 주력 선픽',
        mod: 'is-s',
        champId: topPick.champion_id,
        champKo: topPick.champion_ko,
        badge: `${topPick.tier}티어`,
        stat: `추천 ${Number(topPick.suitability_score).toFixed(1)}점 · 승률 ${Number(topPick.kr_win_rate_pct).toFixed(1)}%`,
        sub: `난이도 ${topPick.difficulty} · 실버 밴 ${topPick.live_silver_ban_rate_pct != null ? `${Number(topPick.live_silver_ban_rate_pct).toFixed(1)}%` : '—'}`,
      },
      risingPick && {
        kicker: '최근 6패치 상승세',
        mod: 'is-rise',
        champId: risingPick.champion_id,
        champKo: risingPick.champion_ko,
        badge: `${risingPick.recent6_delta_pp >= 0 ? '▲' : '▼'} ${risingPick.recent6_delta_pp >= 0 ? '+' : ''}${Number(risingPick.recent6_delta_pp).toFixed(1)}%p`,
        stat: `최근 승률 ${Number(risingPick.recent6_kr_win_rate_pct).toFixed(1)}% (시즌 ${Number(risingPick.kr_win_rate_pct).toFixed(1)}%)`,
        sub: `${risingPick.tier}티어 · 난이도 ${risingPick.difficulty} · 픽률 ${Number(risingPick.kr_pick_rate_pct).toFixed(1)}%`,
      },
      topCaution && {
        kicker: '인기 대비 저승률',
        mod: 'is-caution',
        champId: topCaution.champion_id,
        champKo: topCaution.champion_ko,
        badge: '주의',
        stat: `픽률 ${Number(topCaution.kr_pick_rate_pct).toFixed(1)}% · 승률 ${Number(topCaution.kr_win_rate_pct).toFixed(1)}%`,
        sub: `난이도 ${topCaution.difficulty} · 손이 많이 가는 저승률 픽`,
      },
      topBan && {
        kicker: '실버 우선 밴 후보',
        mod: 'is-ban',
        champId: topBan.champion_id,
        champKo: topBan.champion_ko,
        badge: `밴 ${Number(topBan.live_silver_ban_rate_pct).toFixed(1)}%`,
        stat: `KR 승률 ${Number(topBan.kr_win_rate_pct).toFixed(1)}% · 픽 ${Number(topBan.kr_pick_rate_pct).toFixed(1)}%`,
        sub: Number(topBan.kr_win_rate_pct) >= 50 ? '밴률이 높고 승률도 50% 이상' : '밴률은 높지만 승률은 50% 미만',
      },
    ].filter(Boolean);

    spotDefs.forEach(s => {
      const btn = node('button', undefined, `meta-spot-card ${s.mod}`);
      btn.type = 'button';
      btn.title = `${s.champKo} 도감·스킬 보기`;
      const top = node('div', undefined, 'meta-spot-top');
      top.append(node('small', s.kicker), node('span', s.badge, `spot-badge ${s.mod}`));
      const body = node('div', undefined, 'meta-spot-body');
      const txt = node('div', undefined, 'meta-spot-text');
      txt.append(node('strong', s.champKo), node('span', s.stat), node('small', s.sub, 'muted'));
      body.append(championPortrait(s.champId), txt);
      btn.append(top, body);
      btn.addEventListener('click', () => champion(s.champId));
      spotGrid.append(btn);
    });
    box.append(spotGrid);

    // 3. LOL.PS / OP.GG 스타일 전체 티어표
    const tierSection = node('div', undefined, 'tier-list-section');
    const tierHead = node('div', undefined, 'tier-list-head');
    const tierTitleWrap = node('div');
    tierTitleWrap.append(
      node('h3', `${pb.role_ko} 전체 티어 랭킹`),
      node('p', 'KR 시즌 16 22개 패치(97,000경기) 승률, 패치 꾸준함, 조작 난이도, 실버 밴률을 합산한 아브실골 추천 순위입니다.', 'muted'),
    );
    const sortWrap = node('label', undefined, 'tier-sort-control');
    sortWrap.append(node('span', '정렬'));
    const sortSelect = node('select');
    sortSelect.setAttribute('aria-label', '티어표 정렬 기준');
    [
      ['score', '티어·추천 점수 순'],
      ['win_rate', 'KR 승률 순'],
      ['trend', '최근 6패치 상승 순'],
      ['pick_rate', '픽률 순'],
      ['ban_rate', '실버 밴률 순'],
      ['difficulty', '입문 쉬운 순'],
    ].forEach(([val, lbl]) => {
      const opt = node('option', lbl);
      opt.value = val;
      sortSelect.append(opt);
    });
    sortSelect.value = tierSort;
    sortSelect.addEventListener('change', () => { tierSort = sortSelect.value; renderLowEloRoleGuide(); });
    sortWrap.append(sortSelect);
    tierHead.append(tierTitleWrap, sortWrap);
    tierSection.append(tierHead);

    // Quick Filter Pills
    const filterCounts = {
      all: allTierRows.length,
      sa: allTierRows.filter(r => r.tier === 'S' || r.tier === 'A').length,
      easy: allTierRows.filter(r => Number(r.difficulty) <= 3).length,
      lowban: allTierRows.filter(r => r.live_silver_ban_rate_pct == null || Number(r.live_silver_ban_rate_pct) < 10).length,
      rising: allTierRows.filter(r => Number(r.recent6_delta_pp) >= 1.5).length,
      caution: allTierRows.filter(r => r.kr_trap_watch).length,
    };
    const filterBar = node('div', undefined, 'tier-quick-filters');
    filterBar.setAttribute('role', 'group');
    filterBar.setAttribute('aria-label', '티어표 빠른 필터');
    [
      ['all', `전체 (${filterCounts.all})`],
      ['sa', `S·A 추천 (${filterCounts.sa})`],
      ['easy', `입문 쉬움 ≤3 (${filterCounts.easy})`],
      ['lowban', `저밴 선픽 (${filterCounts.lowban})`],
      ['rising', `최근 상승 ▲ (${filterCounts.rising})`],
      ['caution', `주의 픽 (${filterCounts.caution})`],
    ].forEach(([key, label]) => {
      const pill = node('button', label, `tier-filter-pill${tierFilter === key ? ' is-active' : ''}`);
      pill.type = 'button';
      pill.setAttribute('aria-pressed', String(tierFilter === key));
      pill.addEventListener('click', () => { tierFilter = key; renderLowEloRoleGuide(); });
      filterBar.append(pill);
    });
    tierSection.append(filterBar);

    // Filter + Search + Sort rows
    const q = ($('meta-search')?.value || '').trim().toLowerCase();
    let filtered = allTierRows.filter(r => {
      if (tierFilter === 'sa' && !(r.tier === 'S' || r.tier === 'A')) return false;
      if (tierFilter === 'easy' && !(Number(r.difficulty) <= 3)) return false;
      if (tierFilter === 'lowban' && !(r.live_silver_ban_rate_pct == null || Number(r.live_silver_ban_rate_pct) < 10)) return false;
      if (tierFilter === 'rising' && !(Number(r.recent6_delta_pp) >= 1.5)) return false;
      if (tierFilter === 'caution' && !r.kr_trap_watch) return false;
      if (q && !(String(r.champion_ko || '').toLowerCase().includes(q) || String(r.champion_id || '').toLowerCase().includes(q))) return false;
      return true;
    });
    const tierOrder = { S: 0, A: 1, B: 2, C: 3 };
    filtered = [...filtered].sort((a, b) => {
      if (tierSort === 'win_rate') return (b.kr_win_rate_pct ?? 0) - (a.kr_win_rate_pct ?? 0);
      if (tierSort === 'trend') return (b.recent6_delta_pp ?? -99) - (a.recent6_delta_pp ?? -99);
      if (tierSort === 'pick_rate') return (b.kr_pick_rate_pct ?? 0) - (a.kr_pick_rate_pct ?? 0);
      if (tierSort === 'ban_rate') return (b.live_silver_ban_rate_pct ?? -1) - (a.live_silver_ban_rate_pct ?? -1);
      if (tierSort === 'difficulty') return (a.difficulty ?? 99) - (b.difficulty ?? 99) || (b.suitability_score ?? 0) - (a.suitability_score ?? 0);
      return (tierOrder[a.tier] ?? 9) - (tierOrder[b.tier] ?? 9) || (b.suitability_score ?? 0) - (a.suitability_score ?? 0);
    });

    const tableWrap = node('div', undefined, 'table-scroll tier-table-scroll');
    tableWrap.tabIndex = 0;
    tableWrap.setAttribute('role', 'region');
    tableWrap.setAttribute('aria-label', `${pb.role_ko} 아브실골 티어표 · 좁은 화면에서 좌우 스크롤`);

    if (!filtered.length) {
      const otherHits = [];
      if (q && lowEloGuide?.tiers_by_role) {
        ['TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT'].forEach(otherRole => {
          if (otherRole === role) return;
          (lowEloGuide.tiers_by_role[otherRole] || []).forEach(r => {
            if (String(r.champion_ko || '').toLowerCase().includes(q) || String(r.champion_id || '').toLowerCase().includes(q)) {
              otherHits.push({ ...r, role: otherRole, role_ko: roleNames[otherRole] || otherRole });
            }
          });
        });
      }
      if (otherHits.length) {
        const crossBox = node('div', undefined, 'cross-role-matches');
        crossBox.append(node('p', `${pb.role_ko} 티어표에는 없지만, 다른 포지션에서 ${otherHits.length}건을 찾았습니다.`, 'muted'));
        const list = node('div', undefined, 'cross-role-list');
        otherHits.slice(0, 6).forEach(hit => {
          const item = node('div', undefined, 'cross-role-row');
          const info = node('div', undefined, 'cross-role-info');
          info.append(
            championPortrait(hit.champion_id),
            (() => {
              const txt = node('span', undefined, 'cross-role-text');
              txt.append(
                node('strong', `${hit.champion_ko} · ${hit.role_ko} ${hit.tier}티어`),
                node('small', `적합도 ${Number(hit.suitability_score).toFixed(1)} · KR 승률 ${Number(hit.kr_win_rate_pct).toFixed(1)}% · 난이도 ${hit.difficulty}`, 'muted'),
              );
              return txt;
            })(),
          );
          const acts = node('div', undefined, 'cross-role-actions');
          const switchBtn = node('button', `${hit.role_ko} 티어표로 전환`, 'secondary-btn');
          switchBtn.type = 'button';
          switchBtn.addEventListener('click', () => {
            tierFilter = 'all';
            openRoleTierList(hit.role);
          });
          const detailBtn = node('button', '도감 상세', 'text-button');
          detailBtn.type = 'button';
          detailBtn.addEventListener('click', () => champion(hit.champion_id));
          acts.append(switchBtn, detailBtn);
          item.append(info, acts);
          list.append(item);
        });
        crossBox.append(list);
        tableWrap.append(crossBox);
      } else {
        tableWrap.append(node('p', '선택한 필터·검색어에 맞는 챔피언이 없습니다. 다른 필터를 눌러 전체 티어표를 확인하세요.', 'empty-state'));
      }
    } else {
      const table = node('table', undefined, 'tier-list-table');
      table.append(node('caption', `${pb.role_ko} 아브실골 티어 랭킹 (${filtered.length}챔피언)`));
      const thead = node('thead'), hRow = node('tr');
      ['순위', '티어', '챔피언', '추천 점수', 'KR 승률 · 최근 추세', '픽률', '실버 밴률', '난이도', '추천 역할'].forEach(col => {
        const th = node('th', col);
        th.scope = 'col';
        hRow.append(th);
      });
      thead.append(hRow);
      table.append(thead);

      const tbody = node('tbody');
      filtered.forEach((r, idx) => {
        const tr = node('tr', undefined, r.kr_trap_watch ? 'is-trap-row' : r.tier === 'S' ? 'is-s-row' : undefined);
        // 1. 순위
        tr.append(node('td', String(idx + 1), 'tier-col-rank'));
        // 2. 티어 뱃지
        const tierTd = node('td', undefined, 'tier-col-badge');
        tierTd.append(node('span', r.tier, `tier-badge is-${String(r.tier).toLowerCase()}`));
        tr.append(tierTd);
        // 3. 챔피언 (과도한 배지·박스 제거, 예외 상태만 1개 표시)
        const champTd = node('td', undefined, 'tier-col-champ');
        const champBtn = node('button', undefined, 'tier-champ-btn');
        champBtn.type = 'button';
        champBtn.title = r.reason || `${r.champion_ko} 상세 보기`;
        const champText = node('span', undefined, 'tier-champ-text');
        const nameRow = node('span', undefined, 'tier-champ-name-row');
        nameRow.append(node('strong', r.champion_ko));
        if (r.kr_trap_watch) nameRow.append(node('span', '인기 주의', 'champ-meta-tag is-trap'));
        else if (['S', 'A'].includes(r.tier) && Number(r.recent6_delta_pp) >= 2.0) nameRow.append(node('span', '상승', 'champ-meta-tag is-honey'));
        champText.append(nameRow);
        const subMeta = [r.damage_profile, ...(r.compatible_styles || []).slice(0, 1)].filter(Boolean).join(' · ');
        if (subMeta) champText.append(node('small', subMeta, 'muted'));
        if (r.live_top_keystones?.length || r.live_top_items?.length) {
          const buildRow = node('span', undefined, 'tier-mini-build');
          if (r.live_top_keystones?.[0]?.perk_id) buildRow.append(miniRuneImg(r.live_top_keystones[0].perk_id));
          const strip = miniItemStrip(r.live_top_items);
          if (strip) buildRow.append(strip);
          champText.append(buildRow);
        }
        champBtn.append(championPortrait(r.champion_id), champText);
        champBtn.addEventListener('click', () => champion(r.champion_id));
        champTd.append(champBtn);
        tr.append(champTd);

        // 4. 적합도 점수 (숫자 중심, 중복 바 제거)
        const scoreTd = node('td', Number(r.suitability_score).toFixed(1), `tier-col-score${r.tier === 'S' ? ' is-top' : ''}`);
        tr.append(scoreTd);

        // 5. KR 승률 + 패치 Δ / 최근 6패치 추세 (선택 티어 구간이 있으면 함께 표시)
        const tierStat = selectedTierBand !== 'ALL' ? r.live_by_tier?.[selectedTierBand] : null;
        const wr = tierStat?.win_rate != null ? Number(tierStat.win_rate) : Number(r.kr_win_rate_pct);
        const patchDelta = r.live_patch_delta_wr_pp != null ? Number(r.live_patch_delta_wr_pp) : null;
        const delta = patchDelta != null ? patchDelta : Number(r.recent6_delta_pp);
        const wrMod = wr >= 51.5 ? 'positive' : wr < 49.0 ? 'negative' : '';
        const wrTd = node('td', undefined, `tier-col-wr${wrMod ? ` meta-wr-${wrMod}` : ''}`);
        const wrTop = node('div', undefined, 'tier-wr-top');
        wrTop.append(node('span', `${wr.toFixed(1)}%`));
        if (Number.isFinite(delta) && Math.abs(delta) >= 0.5) {
          const trendMod = delta > 0 ? 'is-up' : 'is-down';
          const deltaBadge = node('span', `${delta > 0 ? '▲' : '▼'}${Math.abs(delta).toFixed(1)}`, `trend-inline ${trendMod}`);
          deltaBadge.title = patchDelta != null ? '직전 패치 대비 실시간 승률 변화(%p)' : '최근 6패치 평균 대비 변화(%p)';
          wrTop.append(deltaBadge);
        }
        const wrTrack = node('div', undefined, 'meta-mini-track');
        wrTrack.setAttribute('aria-hidden', 'true');
        const wrFill = node('span', undefined, `meta-mini-fill${wrMod ? ` ${wrMod}` : ''}`);
        wrFill.style.width = `${Math.max(10, Math.min(100, Math.round((wr - 40) * 5)))}%`;
        wrTrack.append(wrFill);
        const wrBox = node('div', undefined, 'meta-bar-cell');
        wrBox.append(wrTop, wrTrack);
        if (selectedTierBand !== 'ALL') {
          const bandNote = tierStat
            ? (tierStat.win_rate != null ? `${tierBandLabels[selectedTierBand]} ${tierStat.games}판` : `${tierBandLabels[selectedTierBand]} ${tierStat.games}판 수집 중`)
            : `${tierBandLabels[selectedTierBand]} 표본 대기`;
          wrBox.append(node('small', bandNote, 'muted tier-band-sub'));
        }
        wrTd.append(wrBox);
        tr.append(wrTd);

        // 6. 픽률 (단정한 고정폭 수치)
        const pickVal = Number(r.kr_pick_rate_pct);
        tr.append(node('td', `${pickVal.toFixed(1)}%`, 'tier-col-pick'));

        // 7. 실버 밴률
        const banVal = r.live_silver_ban_rate_pct != null ? Number(r.live_silver_ban_rate_pct) : null;
        const banTd = node('td', banVal == null ? '—' : `${banVal.toFixed(1)}%`, `tier-col-ban${banVal != null && banVal >= 15 ? ' is-high-ban' : ''}`);
        tr.append(banTd);

        // 8. 조작 난이도 (박스 없는 단정한 텍스트)
        const diffInfo = difficultyBadge(r.difficulty);
        tr.append(node('td', diffInfo.label, `tier-col-diff ${diffInfo.cls}`));

        // 9. 추천 역할 (단정한 텍스트)
        const slotTxt = shortSlotLabel(r.draft_slot_role);
        tr.append(node('td', slotTxt, `tier-col-slot${slotTxt === '주력 선픽' ? ' is-primary-slot' : slotTxt === '밴 경계' ? ' is-warn-slot' : ''}`));

        tbody.append(tr);
      });
      table.append(tbody);
      tableWrap.append(table);
    }
    tierSection.append(tableWrap);
    box.append(tierSection);

    // 3.5. 아브실골 바텀 듀오 시너지 카드 (원딜·서포터 포지션에서 실시간 페어 표시)
    const botDuos = (lowEloGuide.bot_duos?.length ? lowEloGuide.bot_duos : data?.bot_duos) || [];
    if ((role === 'BOT' || role === 'SUPPORT') && botDuos.length) {
      const duoSec = node('section', undefined, 'bot-duo-section');
      const duoHead = node('div', undefined, 'bot-duo-head');
      duoHead.append(
        node('h4', '아브실골 실시간 바텀 듀오 시너지'),
        node('span', '현재 패치 원딜·서포터 동시 출전 집계 (5판 이상)', 'muted'),
      );
      const duoGrid = node('div', undefined, 'bot-duo-grid');
      botDuos.slice(0, 8).forEach(d => {
        const card = node('div', undefined, 'bot-duo-card');
        const pair = node('div', undefined, 'bot-duo-pair');
        const botBtn = node('button', undefined, 'bot-duo-champ');
        botBtn.type = 'button';
        botBtn.title = `${name(d.bot_id)} 도감 보기`;
        botBtn.append(championPortrait(d.bot_id), node('span', name(d.bot_id)));
        botBtn.addEventListener('click', () => champion(d.bot_id));
        const supBtn = node('button', undefined, 'bot-duo-champ');
        supBtn.type = 'button';
        supBtn.title = `${name(d.support_id)} 도감 보기`;
        supBtn.append(championPortrait(d.support_id), node('span', name(d.support_id)));
        supBtn.addEventListener('click', () => champion(d.support_id));
        pair.append(botBtn, node('span', '+', 'bot-duo-plus'), supBtn);
        const stat = node('div', undefined, 'bot-duo-stat');
        const hasWr = d.win_rate != null;
        stat.append(
          node('strong', hasWr ? `${Number(d.win_rate).toFixed(1)}%` : `${Number(d.observed_win_rate).toFixed(0)}% (소표본)`, hasWr && Number(d.win_rate) >= 52 ? 'meta-wr-positive' : undefined),
          node('small', `${d.games}경기`, 'muted'),
        );
        card.append(pair, stat);
        duoGrid.append(card);
      });
      duoSec.append(duoHead, duoGrid);
      box.append(duoSec);
    }

    // 4. 포지션 메타 승률 구조 (플레이 유형 비교 + 시간대별 운영 핵심)
    const playbookSection = node('div', undefined, 'meta-playbook-section');
    const styleRows = pb.style_breakdown || [];
    if (styleRows.length) {
      const styleCard = node('div', undefined, 'style-meta-card');
      const sHead = node('div', undefined, 'style-meta-head');
      sHead.append(
        node('h4', `${pb.role_ko} 플레이 유형별 메타 승률`),
        node('span', pb.winning_rule || '', 'muted'),
      );
      const bars = node('div', undefined, 'style-meta-bars');
      const sortedStyles = [...styleRows].sort((a, b) => (b.win_rate_pct ?? 0) - (a.win_rate_pct ?? 0));
      sortedStyles.forEach((st, idx) => {
        const row = node('div', undefined, `style-meta-bar-row${idx === 0 ? ' is-best' : idx === sortedStyles.length - 1 ? ' is-worst' : ''}`);
        const lbl = node('div', undefined, 'style-meta-bar-label');
        lbl.append(node('strong', st.style), node('small', `비중 ${Number(st.share_pct).toFixed(1)}% · 승률 ${Number(st.win_rate_pct).toFixed(1)}%`));
        const track = node('div', undefined, 'style-meta-track');
        const fill = node('span', undefined, 'style-meta-fill');
        fill.style.width = `${Math.max(12, Math.min(100, Math.round((Number(st.win_rate_pct) - 38) * 4)))}%`;
        track.append(fill);
        row.append(lbl, track);
        bars.append(row);
      });
      styleCard.append(sHead, bars);
      playbookSection.append(styleCard);
    }

    const phases = pb.phases || [];
    if (phases.length) {
      const pGrid = node('div', undefined, 'low-elo-phase-grid');
      phases.forEach(ph => {
        const pCard = node('div', undefined, 'low-elo-phase-card');
        const pBody = node('div', undefined, 'low-elo-phase-body');
        pBody.append(node('strong', ph.goal), node('p', ph.check, 'muted'));
        pCard.append(node('span', ph.phase, 'low-elo-phase-label'), pBody);
        pGrid.append(pCard);
      });
      playbookSection.append(pGrid);
    }

    if (pb.deliberate_practice_habit) {
      const habitBar = node('div', undefined, 'low-elo-habit-bar');
      habitBar.append(node('p', pb.deliberate_practice_habit));
      const saveHabit = node('button', '+ 다음 판 습관 담기', 'secondary-btn');
      saveHabit.type = 'button';
      saveHabit.addEventListener('click', () => {
        try {
          window.PracticeNotes.save(pb.deliberate_practice_habit);
          if (typeof renderNotes === 'function') renderNotes();
          window.showToast?.(`${pb.role_ko} 10판 습관을 체크리스트에 담았습니다.`);
        } catch (err) {
          window.showToast?.(err.message || '습관을 담지 못했습니다.');
        }
      });
      habitBar.append(saveHabit);
      playbookSection.append(habitBar);
    }
    box.append(playbookSection);
  }
  function guide(show) {
    $('meta-panel').hidden=show; $('champion-guide-panel').hidden=!show;
    $('show-meta-data').setAttribute('aria-pressed',String(!show)); $('show-champion-guide').setAttribute('aria-pressed',String(show));
  }
  async function champion(id) {guide(true); await selectChampion(id); if (selectedChampion===id && !$('champions').hidden && !$('champion-guide-panel').hidden) {$('champion-detail').scrollIntoView({block:'start'});$('champion-detail').setAttribute('tabindex','-1');$('champion-detail').focus({preventScroll:true});}}
  function name(id) {return championItems.find(c=>c.id===id)?.name || id;}
  function render() {
    renderLowEloRoleGuide();
    const box=$('meta-table'); box.replaceChildren();box.parentElement.querySelectorAll('.meta-table-hint').forEach(el=>el.remove()); box.tabIndex=0;box.setAttribute('aria-label','챔피언 통계 표 · 좁은 화면에서 좌우 스크롤'); $('meta-highlights').replaceChildren();
    if (!data?.available) {$('meta-status').textContent=data?.reason || '현재 패치 표본이 아직 없습니다.'; return;}
    const q=$('meta-search').value.trim().toLowerCase(), minimum=$('meta-minimum').checked;
    const all=data.items.filter(r=>r.role===role), items=all.filter(r=>(!minimum || r.games>=data.minimum_games) && (name(r.champion_id).toLowerCase().includes(q) || r.champion_id.toLowerCase().includes(q)));
    const key=$('meta-sort').value;
    items.sort((a,b)=>(key==='lower' ? (b.interval?.[0]??-1)-(a.interval?.[0]??-1) : key==='win_rate' ? (b.win_rate??-1)-(a.win_rate??-1) : b.games-a.games) || b.games-a.games || name(a.champion_id).localeCompare(name(b.champion_id),'ko'));
    const seedTiersLabel = Array.isArray(data.scope?.seed_tiers) && data.scope.seed_tiers.length
      ? data.scope.seed_tiers.map(t => tierBandLabels[t] || t).join('·')
      : '실버';
    $('meta-scope').textContent=`KR · 솔로듀오 · ${data.scope.patch} · ${data.games.toLocaleString()}경기 · ${seedTiersLabel} 출발 BFS 표본`;
    $('meta-freshness').textContent=data.stale ? '갱신 필요' : `수집 ${new Date(data.collected_at).toLocaleDateString('ko-KR')}`;
    $('meta-status').textContent=`${roleNames[role]} ${items.length}챔피언 · 포지션 참여 ${data.role_denominators[role] || 0}행. ${data.stale?'이전 수집 자료입니다. 현재 추천으로 사용하지 마세요.':'출발 티어와 연쇄 확장 참가자의 관측 집계입니다.'}`;
    const eligible=all.filter(r=>r.win_rate!==null);
    const popular=[...all].sort((a,b)=>b.games-a.games)[0];
    const leading=[...eligible].sort((a,b)=>b.interval[0]-a.interval[0])[0];
    for (const [label,r,description] of [['많이 선택한 챔피언',popular,popular?`${popular.games}회 · 역할 내 픽 ${popular.pick_rate}%`:null],['승률 구간 하한이 높은 챔피언',leading,leading?`${leading.win_rate}% · 참고 구간 ${leading.interval.join('–')}%`:null]]) {
      const card=node('div',undefined,'meta-highlight'); card.append(node('small',label));
      if (r) {const button=node('button',undefined,'meta-champion'); button.append(championPortrait(r.champion_id),node('strong',name(r.champion_id)));button.addEventListener('click',()=>champion(r.champion_id));card.append(button,node('p',description,'muted'));}
      else card.append(node('strong','표본을 더 모으는 중'),node('p','30회 이상 관측한 챔피언이 없습니다.','muted'));
      $('meta-highlights').append(card);
    }
    if (leading) $('meta-highlights').append(node('p','표본에서 확인할 후보입니다. 구간이 겹치면 우열을 확정할 수 없고, 숙련도·상대 조합의 차이도 남습니다.','meta-caution muted'));
    if (!items.length) {box.append(node('p','조건에 맞는 챔피언이 없습니다. 검색어나 최소 표본 필터를 조정해보세요.','empty-state'));return;}
    const table=node('table'), thead=node('thead'), header=node('tr'); table.append(node('caption',`${roleNames[role]} · 현재 패치 관측 통계`));
    ['순서','챔피언','관측 승률','승률 참고 구간','역할 내 픽','밴 비중','표본','관측 상태'].forEach(t=>{const th=node('th',t);th.scope='col';header.append(th);});thead.append(header);table.append(thead);
    const body=node('tbody');items.forEach((r,i)=>{
      const row=node('tr');row.append(node('td',String(i+1)));
      const cell=node('td'), button=node('button',undefined,'meta-champion');button.append(championPortrait(r.champion_id),node('span',name(r.champion_id)));button.addEventListener('click',()=>champion(r.champion_id));cell.append(button);row.append(cell);
      const wrState = r.interval && !data.stale ? (r.interval[0] >= 50 ? 'positive' : r.interval[1] < 50 ? 'negative' : '') : '';
      const wrCell = node('td', undefined, wrState ? `meta-wr-${wrState}` : undefined);
      if (r.win_rate === null) {
        wrCell.textContent = '—';
      } else {
        const wrWrap = node('div', undefined, 'meta-bar-cell');
        wrWrap.append(node('span', `${r.win_rate}%`));
        const wrTrack = node('div', undefined, 'meta-mini-track');
        wrTrack.setAttribute('aria-hidden', 'true');
        const wrFill = node('span', undefined, `meta-mini-fill${wrState ? ` ${wrState}` : ''}`);
        wrFill.style.width = `${Math.max(4, Math.min(100, Number(r.win_rate) || 0))}%`;
        wrTrack.append(wrFill);
        wrWrap.append(wrTrack);
        wrCell.append(wrWrap);
      }
      row.append(wrCell);
      row.append(node('td', r.interval ? `${r.interval.join('–')}%` : '30회 미만'));
      const pickCell = node('td');
      const pickWrap = node('div', undefined, 'meta-bar-cell');
      pickWrap.append(node('span', `${r.pick_rate}%`));
      const pickTrack = node('div', undefined, 'meta-mini-track');
      pickTrack.setAttribute('aria-hidden', 'true');
      const pickFill = node('span', undefined, 'meta-mini-fill pick');
      pickFill.style.width = `${Math.max(4, Math.min(100, Math.round((Number(r.pick_rate) || 0) * 4)))}%`;
      pickTrack.append(pickFill);
      pickWrap.append(pickTrack);
      pickCell.append(pickWrap);
      row.append(pickCell);
      row.append(node('td', r.ban_rate === null ? '—' : `${r.ban_rate}%`), node('td', `${r.games}회`));
      const statusCell = node('td');
      const statusText = r.signal === 'positive' && !data.stale ? '긍정 신호' : r.signal === 'small_sample' ? '소표본' : '우열 미확정';
      const statusMod = r.signal === 'positive' && !data.stale ? ' positive' : r.signal === 'small_sample' ? ' small' : '';
      statusCell.append(node('span', statusText, `meta-status-pill${statusMod}`));
      row.append(statusCell);
      body.append(row);
    });table.append(body);box.append(table);const hint=node('p','표를 좌우로 넘기면 픽·밴 비중과 표본 수를 볼 수 있습니다.','meta-table-hint muted');box.after(hint);
  }
  async function loadLowEloGuide() {
    try {
      lowEloGuide = await api('/api/low-elo/guide');
      renderLowEloRoleGuide();
      if (typeof renderChampions === 'function') renderChampions();
    } catch { /* 가이드 파일이 없으면 숨긴 채 유지 */ }
  }
  async function load() {
    loadLowEloGuide();
    api('/api/meta/history').then(hist => {
      patchHistory = hist;
      const box = $('meta-method-content');
      if (box && hist?.patches?.length) {
        const strip = node('div', undefined, 'patch-history-strip');
        strip.append(node('strong', '보관 중인 패치 추이'));
        const list = node('div', undefined, 'patch-history-pills');
        hist.patches.forEach(p => {
          list.append(node('span', `패치 ${p.patch} · ${Number(p.games || 0).toLocaleString()}경기 (30판+ ${p.eligible_items || 0}조합)`, 'patch-history-pill'));
        });
        strip.append(list);
        box.prepend(strip);
      }
    }).catch(() => {});
    try {data=await api('/api/meta'); render(); const box=$('meta-method-content');box.replaceChildren();
      if (data.available) {
        box.append(node('p',`수집 시각 ${new Date(data.collected_at).toLocaleString('ko-KR')} · 경기 범위 ${new Date(data.period.first).toLocaleDateString('ko-KR')}–${new Date(data.period.last).toLocaleDateString('ko-KR')}`,'muted'));
        data.caveats.forEach(t=>box.append(node('p',t,'muted'))); data.sources.forEach(s=>box.append(externalLink(s.title,s.url)));
        box.append(node('p','GitHub Actions 정기 수집(4시간 간격, 아브실골 4티어·최근 14일 누적) 워크플로와 별도로 로컬 파일을 표시합니다. 수집 후 3일이 지나거나 정적 패치가 달라지면 갱신 필요로 표시합니다.','muted'));
      }
    } catch(error) {$('meta-status').textContent=error.message;}
  }
  $('show-meta-data').addEventListener('click',()=>guide(false)); $('show-champion-guide').addEventListener('click',()=>guide(true));
  $('meta-roles').querySelectorAll('button').forEach(button=>button.addEventListener('click',()=>{role=button.dataset.role;$('meta-roles').querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));render();}));
  ['meta-sort','meta-minimum'].forEach(id=>$(id).addEventListener('change',render));$('meta-search').addEventListener('input',render);
  function openRoleTierList(targetRole) {
    if (roleNames[targetRole]) {
      role = targetRole;
      $('meta-roles').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.role === role)));
      render();
    }
    guide(false);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }
  function championMetaMap() {
    const map = new Map();
    if (!lowEloGuide?.available) return map;
    ['TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT'].forEach(r => {
      (lowEloGuide.tiers_by_role?.[r] || []).forEach(entry => {
        const prev = map.get(entry.champion_id);
        if (!prev) {
          map.set(entry.champion_id, {
            tier: entry.tier,
            primaryRole: r,
            suitability: Number(entry.suitability_score) || 0,
            roles: new Set([r]),
          });
        } else {
          prev.roles.add(r);
          if ((Number(entry.suitability_score) || 0) > prev.suitability) {
            prev.tier = entry.tier;
            prev.primaryRole = r;
            prev.suitability = Number(entry.suitability_score) || 0;
          }
        }
      });
    });
    return map;
  }
  window.ChampionInsights={
    load, render, guide, champion, openRoleTierList, championMetaMap,
    rows:id=>data?.available?data.items.filter(r=>r.champion_id===id):[],
    stale:()=>data?.stale,
    lowEloChampion:id=>{
      if (!lowEloGuide?.available) return null;
      const roles=[];
      ['TOP','JUNGLE','MID','BOT','SUPPORT'].forEach(r=>{
        const match=(lowEloGuide.tiers_by_role?.[r]||[]).find(x=>x.champion_id===id);
        if (match) roles.push({...match, playbook: lowEloGuide.playbooks?.[r] || null});
      });
      if (!roles.length) return null;
      roles.sort((a,b)=>(b.suitability_score??0)-(a.suitability_score??0));
      const primary = roles[0];
      const peers = (lowEloGuide.tiers_by_role?.[primary.role] || [])
        .filter(x => x.champion_id !== id)
        .slice(0, 3);
      const banWatch = (primary.playbook?.priority_ban_watch || []).slice(0, 3);
      return { primary, roles, peers, banWatch };
    },
  };
  load();
})();
