'use strict';
const rolePractice = {
  TOP: {
    roleLabel: '탑',
    title: '첫 귀환 전 다음 웨이브 확인',
    action: '탑에서 첫 귀환을 누르기 전에 미니맵으로 다음 미니언 웨이브 위치를 확인한다.',
    small: '탑에서 첫 귀환 버튼을 누르기 전에 미니맵을 한 번 본다.',
    check: '첫 귀환 직전, 다음 웨이브가 내 포탑에 닿을 때 내가 어디 있었는지 돌아보세요.',
  },
  JUNGLE: {
    roleLabel: '정글',
    title: '첫 드래곤 전에 아군 합류 확인',
    action: '첫 드래곤을 치기 전에 미니맵으로 미드와 바텀 아군이 합류할 수 있는 위치인지 확인한다.',
    small: '정글에서 첫 드래곤을 치기 전에 미니맵에서 바텀 아군 위치만 확인한다.',
    check: '첫 드래곤을 시도했다면, 시작 직전 미드와 바텀 아군이 어디 있었는지 확인하세요.',
  },
  MID: {
    roleLabel: '미드',
    title: '강가로 움직이기 전 내 웨이브 확인',
    action: '미드에서 처음 강가로 움직이기 전에 내 포탑 쪽으로 들어오는 미니언이 있는지 확인한다.',
    small: '미드에서 처음 강가로 움직이기 전에 내 포탑 앞을 한 번 본다.',
    check: '첫 강가 이동 직전, 떠나는 동안 포탑에 닿은 미니언이 있었는지 돌아보세요.',
  },
  BOT: {
    roleLabel: '원딜',
    title: '견제하기 전 막타부터 보기',
    action: '원딜로 첫 5분 동안 상대를 견제하기 전에 곧 쓰러질 미니언이 있는지 확인한다.',
    small: '원딜로 처음 상대를 견제하기 전 곧 쓰러질 미니언이 있는지 한 번만 확인한다.',
    check: '첫 5분 리플레이에서 견제할 때 놓친 막타가 있었는지 한 장면을 확인하세요.',
  },
  SUPPORT: {
    roleLabel: '서포터',
    title: '와드하러 가기 전 가까운 아군 확인',
    action: '서포터로 첫 드래곤 전 와드를 설치하러 이동할 때 미니맵에서 가까운 아군의 위치를 확인한다.',
    small: '서포터로 첫 드래곤 전 와드하러 출발할 때 가까운 아군 한 명의 위치를 확인한다.',
    check: '와드를 설치하러 갔다면, 그때 가까운 아군이 함께 움직일 수 있었는지 돌아보세요.',
  },
};

const ROLE_LABELS_KO = { TOP: '탑', JUNGLE: '정글', MID: '미드', BOT: '원딜', SUPPORT: '서포터' };
const ROLE_ORDER = ['TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT'];
const TEAM_AVG_SHARE_PCT = 20;
const SAVED_FLASH_MS = 1400;
const TIMELINE_VIEWBOX_WIDTH = 720;
const TIMELINE_VIEWBOX_HEIGHT = 240;
const TIMELINE_PAD_LEFT = 56;
const TIMELINE_PAD_RIGHT = 24;
const TIMELINE_PAD_TOP = 24;
const TIMELINE_PAD_BOTTOM = 36;
const TIMELINE_PLOT_WIDTH = TIMELINE_VIEWBOX_WIDTH - TIMELINE_PAD_LEFT - TIMELINE_PAD_RIGHT;
const TIMELINE_PLOT_HEIGHT = TIMELINE_VIEWBOX_HEIGHT - TIMELINE_PAD_TOP - TIMELINE_PAD_BOTTOM;
const TIMELINE_ZERO_Y = TIMELINE_PAD_TOP + TIMELINE_PLOT_HEIGHT / 2;
const TIMELINE_HALF_HEIGHT = TIMELINE_PLOT_HEIGHT / 2 - 6;

function flashSavedButton(button, toastMessage) {
  button.classList.add('is-saved');
  clearTimeout(button._savedTimer);
  button._savedTimer = setTimeout(() => button.classList.remove('is-saved'), SAVED_FLASH_MS);
  if (toastMessage) window.showToast?.(toastMessage);
}

function practiceSaveButton(action, status) {
  const save = node('button', '행동 노트에 저장', 'primary');
  save.addEventListener('click', () => {
    try {
      practiceNotes.save(action());
      renderNotes();
      status.textContent = '이 브라우저의 행동 노트에 저장했습니다.';
      flashSavedButton(save, '행동 노트에 저장했습니다.');
    } catch (error) {
      status.textContent = error.message || '행동 노트를 저장하지 못했습니다.';
    }
  });
  return save;
}

function renderNextGamePractice(role, openFlow) {
  const practice = Object.hasOwn(rolePractice, role) ? rolePractice[role] : null;
  if (!practice) return null;
  const section = node('section', undefined, 'next-game-practice');
  section.append(
    node('p', '다음 경기에서 연습할 행동', 'section-kicker'),
    node('h3', practice.title),
    node('p', practice.action),
    node('p', practice.check, 'muted'),
  );
  const controls = node('div', undefined, 'practice-controls');
  const status = node('p', '', 'muted');
  status.setAttribute('role', 'status');
  controls.append(practiceSaveButton(() => practice.action, status));
  const history = node('button', '지난 연습 돌아보기', 'text-button');
  history.addEventListener('click', () => {
    const heading = $('practice-log-heading');
    heading.scrollIntoView({block:'start'});
    heading.focus({preventScroll:true});
  });
  controls.append(history);
  if (openFlow) {
    const review = node('button', '첫 15분 복기 장면 보기', 'text-button');
    review.addEventListener('click', openFlow);
    controls.append(review);
  }
  section.append(controls, status);
  return section;
}

function matchClock(minute) {
  const seconds = Math.round(minute * 60);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

function renderEvidencePractice(role, data) {
  const practice = Object.hasOwn(rolePractice, role) ? rolePractice[role] : null;
  if (!practice) return null;
  const section = node('section', undefined, 'next-game-practice');
  const deaths = (data.deaths ?? []).filter(time => Number.isFinite(time) && time >= 0 && time < 15);
  const nearTen = data.points.filter(point =>
    Number.isFinite(point.minute) && Math.abs(point.minute - 10) <= 1 && Number.isFinite(point.gold))
    .reduce((best, point) => !best || Math.abs(point.minute - 10) < Math.abs(best.minute - 10) ? point : best, null);
  if (deaths.length) {
    const ctx = data.early_death_context;
    let deathDetail = '이 경기에서 처음 데스한 시점입니다. 리플레이에서 죽기 직전의 내 위치와 가까운 아군 위치를 확인해 보세요.';
    if (ctx && Number.isFinite(ctx.attackers)) {
      const wardText = ctx.ward_placed_before_90s > 0
        ? `직전 90초 동안 와드 ${ctx.ward_placed_before_90s}개 설치`
        : '직전 90초 동안 설치한 와드 없음';
      const foeText = ctx.attackers >= 2 ? `상대 ${ctx.attackers}명 합류` : '상대 단독 교전';
      deathDetail = `이 경기에서 처음 데스한 시점입니다(${foeText} · ${wardText}). 리플레이에서 죽기 직전의 시야와 가까운 아군 위치를 확인해 보세요.`;
    }
    section.append(
      node('h3', `첫 데스 · ${matchClock(Math.min(...deaths))}`),
      node('p', deathDetail, 'muted'),
    );
  } else if (nearTen) {
    section.append(
      node('h3', `초반 흐름 · ${matchClock(nearTen.minute)}`),
      node('p', `공식 타임라인의 이 프레임에서 내 골드는 ${nearTen.gold.toLocaleString('ko-KR')}입니다. 그 전 1분 동안 파밍과 이동 중 무엇을 했는지 살펴보세요.`, 'muted'),
    );
  } else {
    section.append(node('h3', '다음 경기 연습'), node('p', '이 경기에서 복기를 시작할 초반 시각을 확인하지 못했습니다.', 'muted'));
  }

  const action = node('p', '', 'practice-action');
  const reason = node('p', '', 'muted');
  const status = node('p', '', 'muted');
  status.setAttribute('role', 'status');
  const fightAction = `[${practice.roleLabel}] 첫 교전에 들어가기 전에 미니맵에서 가장 가까운 아군 한 명의 위치를 확인한다.`;
  const quickFightAction = `[${practice.roleLabel}] 첫 교전에 들어가기 전에 미니맵을 한 번 본다.`;
  const easierActions = new Map([[practice.action, practice.small], [fightAction, quickFightAction]]);
  const relevantActions = new Set([...easierActions.keys(), ...easierActions.values()]);
  const baseAction = deaths.length ? fightAction : practice.action;
  const update = note => {
    action.textContent = note?.result === 'missed' ? (easierActions.get(note.text) ?? note.text) : (note?.text ?? baseAction);
    reason.textContent = note?.result === 'missed'
      ? '선택한 연습을 지난번에 시도하지 못했다고 기록했습니다. 다음 경기에서는 한 번 확인하는 데 집중하세요.'
      : note?.result === 'tried'
        ? '선택한 연습을 지난번에 시도했다고 기록했습니다. 같은 조건에서 한 번 더 시도해 보세요.'
        : '';
    status.textContent = '';
  };
  // 같은 포지션의 제안을 사용자가 골랐을 때만 브라우저 기록을 반영한다.
  let notes = [];
  try {
    notes = practiceNotes.read().filter(note => note.result && relevantActions.has(note.text));
  } catch {
    // 저장소를 열 수 없어도 전적 기반 복기는 제공한다.
  }
  if (notes.length) {
    const label = node('label', '함께 볼 지난 연습', 'search-label');
    const select = node('select');
    const none = node('option', '지난 연습 선택 안 함');
    none.value = '';
    select.append(none);
    [...notes].reverse().forEach((note, index) => {
      const result = note.result === 'tried' ? '시도했어요' : '이번엔 못 했어요';
      const option = node('option', `${note.date || '날짜 미확인'} · ${result} · ${note.text}`);
      option.value = String(notes.length - index - 1);
      select.append(option);
    });
    select.addEventListener('change', () => update(notes[select.value]));
    label.append(select);
    section.append(label);
  }
  update();
  section.append(node('h4', '다음 경기에서 연습할 행동'), reason, action, practiceSaveButton(() => action.textContent, status), status);
  return section;
}

const RADAR_SIZE = 196;
const RADAR_CENTER = RADAR_SIZE / 2;
const RADAR_MAX_RADIUS = 62;
const RADAR_MAX_PCT = 40;

function renderFiveAxisRadar(axes, ariaLabel) {
  // Render a pure SVG YOUR.GG-style pentagon radar comparing player 5-axis shares against the 20% team baseline.
  const svgNs = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(svgNs, 'svg');
  svg.setAttribute('viewBox', `0 0 ${RADAR_SIZE} ${RADAR_SIZE}`);
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', ariaLabel);
  svg.classList.add('five-axis-radar');

  const createEl = (tag, attrs, text) => {
    const el = document.createElementNS(svgNs, tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, String(v)));
    if (text !== undefined) el.textContent = text;
    return el;
  };

  const angleFor = idx => -Math.PI / 2 + (idx * 2 * Math.PI) / 5;
  const pointAt = (idx, pct) => {
    const clamped = Math.max(0, Math.min(RADAR_MAX_PCT, pct));
    const r = (clamped / RADAR_MAX_PCT) * RADAR_MAX_RADIUS;
    const angle = angleFor(idx);
    return [RADAR_CENTER + Math.cos(angle) * r, RADAR_CENTER + Math.sin(angle) * r];
  };

  // Concentric pentagon grid rings (10%, 20% baseline, 30%, 40%).
  for (const ringPct of [10, 20, 30, 40]) {
    const pts = [0, 1, 2, 3, 4].map(idx => pointAt(idx, ringPct).map(n => n.toFixed(1)).join(',')).join(' ');
    svg.append(
      createEl('polygon', {
        points: pts,
        class: ringPct === TEAM_AVG_SHARE_PCT ? 'radar-ring is-baseline' : 'radar-ring',
      }),
    );
  }

  // Axis spokes and outer labels.
  axes.forEach((axis, idx) => {
    const [outerX, outerY] = pointAt(idx, RADAR_MAX_PCT);
    svg.append(createEl('line', { x1: RADAR_CENTER, y1: RADAR_CENTER, x2: outerX.toFixed(1), y2: outerY.toFixed(1), class: 'radar-spoke' }));
    const angle = angleFor(idx);
    const labelR = RADAR_MAX_RADIUS + 20;
    const lx = RADAR_CENTER + Math.cos(angle) * labelR;
    const ly = RADAR_CENTER + Math.sin(angle) * labelR + 4;
    svg.append(createEl('text', { x: lx.toFixed(1), y: ly.toFixed(1), 'text-anchor': 'middle', class: 'radar-label' }, axis.label));
  });

  // Player polygon fill and vertex dots.
  const polyPoints = axes.map((axis, idx) => pointAt(idx, axis.visualPct).map(n => n.toFixed(1)).join(',')).join(' ');
  svg.append(createEl('polygon', { points: polyPoints, class: 'radar-polygon' }));
  axes.forEach((axis, idx) => {
    const [px, py] = pointAt(idx, axis.visualPct);
    svg.append(createEl('circle', { cx: px.toFixed(1), cy: py.toFixed(1), r: 3.2, class: axis.isAlert ? 'radar-dot is-alert' : 'radar-dot' }));
  });

  return svg;
}

function computeAverageRadarAxes(items) {
  const valid = (items || []).filter(
    it =>
      Number.isFinite(it.gold) && it.team_gold > 0 &&
      Number.isFinite(it.damage) && it.team_damage > 0 &&
      Number.isFinite(it.damage_taken) && it.team_damage_taken > 0 &&
      Number.isFinite(it.vision) && it.team_vision > 0 &&
      Number.isFinite(it.deaths) && it.team_deaths >= 0,
  );
  if (!valid.length) return null;
  const avgShare = (numKey, denKey, fallbackPct) => {
    const vals = valid.map(it => (it[denKey] > 0 ? (it[numKey] / it[denKey]) * 100 : fallbackPct));
    return vals.reduce((a, b) => a + b, 0) / vals.length;
  };
  const goldPct = avgShare('gold', 'team_gold', 20);
  const dmgPct = avgShare('damage', 'team_damage', 20);
  const tankPct = avgShare('damage_taken', 'team_damage_taken', 20);
  const visPct = avgShare('vision', 'team_vision', 20);
  const deathPct = avgShare('deaths', 'team_deaths', 20);
  // Survival maps 20% average death share -> 20% baseline; lower death share expands outward.
  const survivalVisual = Math.max(4, Math.min(38, 40 - deathPct));
  return [
    { label: '골드', pct: goldPct, visualPct: goldPct, isAlert: false },
    { label: '딜량', pct: dmgPct, visualPct: dmgPct, isAlert: false },
    { label: '탱킹', pct: tankPct, visualPct: tankPct, isAlert: false },
    { label: '시야', pct: visPct, visualPct: visPct, isAlert: false },
    { label: '생존', pct: deathPct, visualPct: survivalVisual, isAlert: deathPct >= 25 },
  ];
}

function renderStyleProfile(profile, items = []) {
  if (!profile) return null;
  if (!profile.available) {
    return profile.reason ? node('p', profile.reason, 'muted style-profile-note') : null;
  }
  const card = node('section', undefined, 'style-profile-card');
  card.setAttribute('aria-label', '최근 경기 플레이 유형');

  const radarAxes = computeAverageRadarAxes(items);
  if (radarAxes) {
    const radarCol = node('div', undefined, 'style-radar-col');
    radarCol.append(
      renderFiveAxisRadar(radarAxes, '최근 경기 5축 역할 오각형 · 점선은 팀 평균 20%'),
      node('small', '점선 오각형 = 5인 평균(20%)', 'radar-caption muted'),
    );
    card.append(radarCol);
  } else {
    card.classList.add('no-radar');
  }

  const mainCol = node('div', undefined, 'style-profile-main');
  const sideCol = node('div', undefined, 'style-profile-side');
  const kicker = `최근 ${profile.games_analyzed}경기 플레이 유형${profile.primary_role_label ? ` · 주 포지션 ${profile.primary_role_label}` : ''}`;
  mainCol.append(
    node('p', kicker, 'section-kicker'),
    node('h3', profile.headline),
    node('p', profile.summary, 'muted'),
  );
  if (Array.isArray(profile.probabilities) && profile.probabilities.length) {
    const list = node('div', undefined, 'style-prob-list');
    profile.probabilities.forEach((entry, index) => {
      const item = node('div', undefined, index === 0 ? 'style-prob-item is-primary' : 'style-prob-item');
      const head = node('div', undefined, 'style-prob-head');
      head.append(node('span', entry.style), node('strong', `${entry.pct}%`));
      const track = node('div', undefined, 'style-prob-track');
      const fill = node('span', undefined, 'style-prob-fill');
      fill.style.width = `${Math.max(0, Math.min(100, Number(entry.pct) || 0))}%`;
      track.append(fill);
      item.append(head, track);
      list.append(item);
    });
    mainCol.append(list);
  }

  const guidance = node('div', undefined, 'style-guidance');
  if (profile.strength) {
    const strengthChip = node('div', undefined, 'style-chip is-strength');
    strengthChip.append(node('strong', '강점'), node('span', profile.strength));
    guidance.append(strengthChip);
  }
  if (Array.isArray(profile.improvements) && profile.improvements.length) {
    const impWrap = node('div', undefined, 'style-improvement-chips');
    profile.improvements.forEach(text => {
      const chip = node('div', undefined, 'style-chip is-improve');
      chip.append(node('strong', '보완'), node('span', text));
      impWrap.append(chip);
    });
    guidance.append(impWrap);
  }
  sideCol.append(guidance);
  if (profile.recommended_action) {
    const controls = node('div', undefined, 'practice-controls');
    const status = node('p', '', 'muted');
    status.setAttribute('role', 'status');
    const saveBtn = node('button', '이 보완 행동 저장', 'text-button');
    saveBtn.addEventListener('click', () => {
      try {
        practiceNotes.save(profile.recommended_action);
        renderNotes();
        status.textContent = '이 브라우저의 행동 노트에 저장했습니다.';
        flashSavedButton(saveBtn, '보완 행동을 행동 노트에 저장했습니다.');
      } catch (error) {
        status.textContent = error.message || '행동 노트를 저장하지 못했습니다.';
      }
    });
    controls.append(saveBtn);
    sideCol.append(controls, status);
  }
  card.append(mainCol, sideCol);
  const metaParts = [profile.baseline_scope, profile.caveat].filter(Boolean);
  if (metaParts.length) card.append(node('p', metaParts.join(' · '), 'muted style-profile-caveat'));
  return card;
}

function renderLowEloPoolCard(profile, items = []) {
  // 주 포지션: 플레이 유형 분석 결과를 우선 쓰고, 없으면 불러온 경기에서 가장 많은 포지션.
  const roleCounts = new Map();
  items.forEach(it => { if (it.role) roleCounts.set(it.role, (roleCounts.get(it.role) || 0) + 1); });
  const role = profile?.primary_role || [...roleCounts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
  if (!role) return null;
  const card = node('section', undefined, 'low-elo-pool-card');
  card.setAttribute('aria-label', '아브실골 3챔프 고정 풀');
  card.append(node('p', '아브실골 추천 풀을 불러오는 중…', 'muted'));
  api(`/api/low-elo/strategy?role=${encodeURIComponent(role)}`).then(data => {
    if (!card.isConnected) return;
    const pb = data?.available ? data.playbooks?.[role] : null;
    const slots = pb?.recommended_pool_blueprint?.slots || [];
    if (!pb || !slots.length) { card.remove(); return; }
    const played = id => items.filter(it => it.champion_id === id).length;
    const poolGames = slots.reduce((sum, slot) => sum + played(slot.champion_id), 0);
    card.replaceChildren();
    const head = node('div', undefined, 'low-elo-pool-head');
    head.append(
      node('strong', `아브실골 3챔프 고정 풀 · ${pb.role_ko}`),
      node('span', `불러온 ${items.length}경기 중 풀 챔피언 ${poolGames}경기`, 'muted'),
    );
    const grid = node('div', undefined, 'low-elo-pool-slots');
    slots.forEach(slot => {
      const tile = node('div', undefined, 'low-elo-pool-slot');
      const text = node('div', undefined, 'low-elo-pool-text');
      const games = played(slot.champion_id);
      const ban = Number.isFinite(slot.live_silver_ban_rate_pct) ? ` · 실버 밴 ${slot.live_silver_ban_rate_pct.toFixed(1)}%` : '';
      text.append(
        node('small', slot.slot, 'muted'),
        node('strong', slot.champion_ko),
        node('span', `KR 승률 ${slot.kr_win_rate_pct.toFixed(1)}% · 난이도 ${slot.difficulty}${ban}`, 'muted'),
      );
      if (games) text.append(node('span', `최근 ${games}경기 플레이`, 'low-elo-played'));
      tile.append(championPortrait(slot.champion_id), text);
      grid.append(tile);
    });
    card.append(head, grid);
    const cautionPlayed = (pb.caution_champions || [])
      .map(c => ({...c, games: played(c.champion_id)}))
      .filter(c => c.games > 0);
    if (cautionPlayed.length) {
      const names = cautionPlayed.map(c => `${c.champion_ko} ${c.games}경기(KR 승률 ${c.kr_win_rate_pct.toFixed(1)}%)`).join(', ');
      card.append(node('p', `최근 자주 고른 주의 챔피언: ${names}. 많이 뽑히지만 평균 승률이 낮거나 손이 많이 가는 편입니다. 계속 쓸지는 내 실제 전적을 보고 결정하세요.`, 'low-elo-caution'));
    }
    if (pb.deliberate_practice_habit) {
      const habit = node('div', undefined, 'low-elo-habit');
      const status = node('p', '', 'muted');
      status.setAttribute('role', 'status');
      const saveBtn = node('button', '이 습관을 행동 노트에 저장', 'text-button');
      saveBtn.type = 'button';
      saveBtn.addEventListener('click', () => {
        try {
          practiceNotes.save(pb.deliberate_practice_habit.replace(/^10판 (?:고정 )?습관:\s*/, ''));
          renderNotes();
          status.textContent = '이 브라우저의 행동 노트에 저장했습니다.';
          flashSavedButton(saveBtn, '습관을 행동 노트에 저장했습니다.');
        } catch (error) {
          status.textContent = error.message || '행동 노트를 저장하지 못했습니다.';
        }
      });
      habit.append(node('p', pb.deliberate_practice_habit), node('p', `리플레이 질문 · ${pb.replay_question}`, 'muted'), saveBtn, status);
      card.append(habit);
    }
    card.append(node('p', 'KR 시즌 16 97,000경기 승률, 조작 난이도, 실버 구간 밴률을 합산한 추천 풀입니다.', 'muted low-elo-caveat'));
  }).catch(() => card.remove());
  return card;
}

function formatRelativeChecked(isoString) {
  if (!isoString) return '방금 확인';
  const diffSec = Math.max(0, Math.round((Date.now() - Date.parse(isoString)) / 1000));
  if (!Number.isFinite(diffSec) || diffSec < 60) return '방금 확인';
  const mins = Math.floor(diffSec / 60);
  return mins < 60 ? `${mins}분 전 확인` : `${Math.floor(mins / 60)}시간 전 확인`;
}

function renderTiltGuard(items) {
  let lossStreak = 0;
  for (const it of items || []) {
    if (it.win === false) lossStreak++;
    else break;
  }
  if (lossStreak < 3) return null;
  const banner = node('div', undefined, 'tilt-guard-banner');
  banner.setAttribute('role', 'status');
  banner.append(
    node('strong', `멘탈 가드 · 최근 ${lossStreak}연패 구간`),
    node('span', '연패 직후에는 교전 판단이 급해지기 쉽습니다. 바로 큐를 돌리기 전에 5분만 쉬거나 방금 판 첫 데스 장면 하나만 가볍게 확인해 보세요.'),
  );
  return banner;
}

function renderPoolFocusChip(items) {
  const total = (items || []).length;
  if (total < 3) return null;
  const uniqueCount = new Set(items.map(it => it.champion_id)).size;
  if (uniqueCount <= Math.max(2, Math.ceil(total * 0.4))) {
    return node('span', `챔프폭 안정적 (${total}판 ${uniqueCount}챔프)`, 'pool-focus-chip is-focused');
  }
  if (uniqueCount >= Math.ceil(total * 0.7)) {
    return node('span', `챔프폭 넓음 (${total}판 ${uniqueCount}챔프 · 주력 2~3개로 좁혀 보세요)`, 'pool-focus-chip is-wide');
  }
  return node('span', `${total}판 ${uniqueCount}챔프 플레이`, 'pool-focus-chip');
}

function renderWinLossSelfDiff(items) {
  const wins = (items || []).filter(it => it.win === true);
  const losses = (items || []).filter(it => it.win === false);
  if (!wins.length || !losses.length) return null;
  const avgOf = (rows, getter) => {
    const vals = rows.map(getter).filter(v => Number.isFinite(v));
    return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
  };
  const specs = [
    { label: '평균 데스', winVal: avgOf(wins, r => r.deaths), lossVal: avgOf(losses, r => r.deaths), unit: '회', digits: 1, lowerBetter: true },
    { label: '분당 CS', winVal: avgOf(wins, r => r.report?.metrics?.cs_per_minute), lossVal: avgOf(losses, r => r.report?.metrics?.cs_per_minute), unit: '', digits: 1, lowerBetter: false },
    { label: '분당 시야', winVal: avgOf(wins, r => r.report?.metrics?.vision_per_minute), lossVal: avgOf(losses, r => r.report?.metrics?.vision_per_minute), unit: '', digits: 2, lowerBetter: false },
    { label: '킬 관여율', winVal: avgOf(wins, r => Number.isFinite(r.report?.metrics?.kill_participation) ? r.report.metrics.kill_participation * 100 : null), lossVal: avgOf(losses, r => Number.isFinite(r.report?.metrics?.kill_participation) ? r.report.metrics.kill_participation * 100 : null), unit: '%', digits: 0, lowerBetter: false },
  ].filter(s => s.winVal !== null && s.lossVal !== null);
  if (!specs.length) return null;

  const card = node('section', undefined, 'win-loss-diff-card');
  card.setAttribute('aria-label', '이번 조회 승리 판과 패배 판 내 기록 비교');
  const head = node('div', undefined, 'win-loss-diff-head');
  head.append(
    node('strong', `내 승리 판(${wins.length}) vs 패배 판(${losses.length}) 평균 차이`),
    node('span', '외부 평균이 아닌 내 실제 승·패 경기 간 비교', 'muted'),
  );
  const grid = node('div', undefined, 'win-loss-diff-grid');
  specs.forEach(spec => {
    const tile = node('div', undefined, 'win-loss-tile');
    const gap = spec.winVal - spec.lossVal;
    const goodWhenWin = spec.lowerBetter ? gap < -0.3 : gap > 0.05;
    tile.append(node('small', spec.label, 'muted'));
    const nums = node('div', undefined, 'win-loss-nums');
    nums.append(
      node('span', `승 ${spec.winVal.toFixed(spec.digits)}${spec.unit}`, 'wl-win'),
      node('span', '·', 'muted'),
      node('span', `패 ${spec.lossVal.toFixed(spec.digits)}${spec.unit}`, 'wl-loss'),
    );
    tile.append(nums);
    if (goodWhenWin) tile.classList.add('is-notable');
    grid.append(tile);
  });
  card.append(head, grid);
  return card;
}

function renderAccountSummary(data, riotId = null, summaryNode = null, onRefresh = null) {
  const box = $('account-summary');
  box.replaceChildren();
  box.hidden = false;

  const tiltBanner = renderTiltGuard(data.items);
  if (tiltBanner) box.append(tiltBanner);

  // Count champion pool + aggregate KDA/CS/KP stats upfront for OP.GG/YOUR.GG-grade summoner header.
  const counts = new Map();
  let kSum = 0, dSum = 0, aSum = 0, kdaCount = 0;
  let csSum = 0, csCount = 0, kpSum = 0, kpCount = 0;
  data.items.forEach(item => {
    const row = counts.get(item.champion_id) || { id: item.champion_id, name: item.champion_name, count: 0, wins: 0, known: 0, k: 0, d: 0, a: 0, kdaN: 0 };
    row.count++;
    row.wins += Number(item.win === true);
    row.known += Number(typeof item.win === 'boolean');
    if (Number.isFinite(item.kills) && Number.isFinite(item.deaths) && Number.isFinite(item.assists)) {
      row.k += item.kills; row.d += item.deaths; row.a += item.assists; row.kdaN++;
      kSum += item.kills; dSum += item.deaths; aSum += item.assists; kdaCount++;
    }
    const cspm = item.report?.metrics?.cs_per_minute;
    if (Number.isFinite(cspm)) { csSum += cspm; csCount++; }
    const kp = item.report?.metrics?.kill_participation;
    if (Number.isFinite(kp)) { kpSum += kp; kpCount++; }
    counts.set(row.id, row);
  });
  const topChamps = [...counts.values()].sort((a, b) => b.count - a.count).slice(0, 4);

  // Col 1: YOUR.GG-style Summoner Identity Crest + 1-click Refresh button.
  if (riotId?.gameName) {
    const identity = node('div', undefined, 'account-identity');
    if (topChamps[0]) identity.append(championPortrait(topChamps[0].id, 'champion-portrait summoner-crest'));
    const idText = node('div', undefined, 'account-id-text');
    const idLine = node('div', undefined, 'account-riot-id');
    idLine.append(node('strong', riotId.gameName));
    if (riotId.tagLine) idLine.append(node('span', `#${riotId.tagLine}`, 'account-tag-line'));
    idText.append(idLine);
    const refreshRow = node('div', undefined, 'account-refresh-row');
    if (typeof onRefresh === 'function') {
      const refreshBtn = node('button', '전적 갱신', 'refresh-account-btn');
      refreshBtn.type = 'button';
      let remaining = Number(data.refresh_cooldown_remaining) || 0;
      if (remaining > 0) {
        refreshBtn.disabled = true;
        refreshBtn.textContent = `${remaining}초 후 갱신`;
        const timer = setInterval(() => {
          remaining -= 1;
          if (remaining <= 0 || !refreshBtn.isConnected) {
            clearInterval(timer);
            if (refreshBtn.isConnected) {
              refreshBtn.disabled = false;
              refreshBtn.textContent = '전적 갱신';
            }
          } else {
            refreshBtn.textContent = `${remaining}초 후 갱신`;
          }
        }, 1000);
      }
      refreshBtn.addEventListener('click', () => onRefresh());
      refreshRow.append(refreshBtn);
    }
    refreshRow.append(node('small', formatRelativeChecked(data.checked_at), 'muted'));
    idText.append(refreshRow);
    identity.append(idText);
    box.append(identity);
  }

  // Col 2: Official Ranked Tier Wing Emblem + Tier/LP/Season Winrate.
  const rank = node('div', undefined, 'account-rank');
  if (data.current_rank?.tier) {
    const emblem = window.GameIcons?.tierEmblem(data.current_rank.tier);
    if (emblem) rank.append(emblem);
  }
  const rankText = node('div', undefined, 'account-rank-text');
  rankText.append(
    node('small', '현재 솔로랭크'),
    node('strong', data.current_rank ? `${data.current_rank.tier} ${data.current_rank.rank}` : '랭크 정보 없음'),
  );
  if (data.current_rank) {
    const seasonW = Number(data.current_rank.wins) || 0;
    const seasonL = Number(data.current_rank.losses) || 0;
    const seasonTotal = seasonW + seasonL;
    const seasonTxt = seasonTotal > 0 ? `${data.current_rank.leaguePoints} LP · ${seasonW}승 ${seasonL}패 (${Math.round((seasonW / seasonTotal) * 100)}%)` : `${data.current_rank.leaguePoints} LP`;
    rankText.append(node('span', seasonTxt, 'muted'));
  } else {
    rankText.append(node('span', '현재 조회 결과', 'muted'));
  }
  rank.append(rankText);
  box.append(rank);

  // Col 3: Recent Win-Rate Donut Ring + Average KDA / CS / KP.
  if (summaryNode) {
    if (kdaCount > 0 || csCount > 0 || kpCount > 0) {
      const formStats = node('div', undefined, 'recent-form-stats');
      if (kdaCount > 0) {
        const avgK = (kSum / kdaCount).toFixed(1), avgD = (dSum / kdaCount).toFixed(1), avgA = (aSum / kdaCount).toFixed(1);
        const avgRatio = dSum === 0 ? '완벽' : `${((kSum + aSum) / dSum).toFixed(2)}:1`;
        const kdaCell = node('div', undefined, 'recent-form-cell');
        kdaCell.append(node('small', '평균 KDA'), node('strong', avgRatio), node('span', `${avgK} / ${avgD} / ${avgA}`, 'muted'));
        formStats.append(kdaCell);
      }
      if (csCount > 0) {
        const csCell = node('div', undefined, 'recent-form-cell');
        csCell.append(node('small', '평균 CS/분'), node('strong', `${(csSum / csCount).toFixed(1)}`), node('span', kpCount > 0 ? `킬관여 ${Math.round((kpSum / kpCount) * 100)}%` : '최근 기준', 'muted'));
        formStats.append(csCell);
      }
      summaryNode.append(formStats);
    }
    box.append(summaryNode);
  }

  // Col 4: Most Played Champions + Champ Pool Coaching Chip + Source Disclosure.
  const pool = node('div', undefined, 'account-pool');
  const poolHead = node('div', undefined, 'account-pool-head');
  poolHead.append(node('small', '이번에 불러온 챔피언'));
  const poolChip = renderPoolFocusChip(data.items);
  if (poolChip) poolHead.append(poolChip);
  pool.append(poolHead);
  const list = node('div', undefined, 'account-champions');
  topChamps.forEach(r => {
    const button = node('button', undefined, 'pool-champion');
    const text = node('span');
    const champKda = r.kdaN > 0 ? (r.d === 0 ? ' · 완벽' : ` · KDA ${((r.k + r.a) / r.d).toFixed(2)}`) : '';
    text.append(node('strong', r.name), node('small', `${r.count}경기 · ${r.known ? `${Math.round((r.wins / r.known) * 100)}%` : '승률 —'}${champKda}`));
    button.append(championPortrait(r.id), text);
    button.addEventListener('click', () => {
      page('champions');
      window.ChampionInsights?.champion(r.id);
    });
    list.append(button);
  });
  pool.append(list);
  box.append(pool);

  const disclosure = node('details', undefined, 'account-source');
  disclosure.append(node('summary', '조회 범위'));
  disclosure.append(
    node('p', `${data.source} · 분석 ${data.items.length}경기 · 제외 ${data.skipped}경기${data.cached ? ' · 60초 캐시' : ''}`, 'muted'),
    node('p', data.caveat, 'muted'),
  );
  if (data.exclusion_counts) Object.entries(data.exclusion_counts).forEach(([reason, count]) => disclosure.append(node('p', `${reason} ${count}경기`, 'muted')));
  if (data.checked_at) disclosure.append(node('p', `조회 ${new Date(data.checked_at).toLocaleString('ko-KR')}`, 'muted'));
  const tools = node('div', undefined, 'account-tools');
  tools.append(disclosure);
  box.append(tools);

  // 핵심 처방전 + 플레이 유형을 바로 보여주고, 승패 평균 세부 비교·추천 3챔프 풀은 접어 화면 부담을 줄인다.
  const insights = $('account-insights');
  insights.replaceChildren();
  const primaryCards = [
    window.AICoach?.mountClimbPlan?.(data),
    renderStyleProfile(data.style_profile, data.items),
  ].filter(Boolean);
  const deepCards = [
    renderWinLossSelfDiff(data.items),
    renderLowEloPoolCard(data.style_profile, data.items),
  ].filter(Boolean);
  const hasAny = primaryCards.length > 0 || deepCards.length > 0;
  insights.hidden = !hasAny;
  if (hasAny) {
    const head = node('div', undefined, 'section-title');
    const title = node('h2', '최근 경기 핵심 요약');
    title.id = 'account-insights-heading';
    title.tabIndex = -1;
    head.append(title, node('span', `${data.items.length}경기 기준`));
    insights.append(head, ...primaryCards);
    if (deepCards.length) {
      const deepDrawer = node('details', undefined, 'insights-deep-drawer');
      deepDrawer.append(node('summary', '승패 평균 비교 · 추천 3챔프 풀 더 보기'));
      const deepBody = node('div', undefined, 'insights-deep-body');
      deepBody.append(...deepCards);
      deepDrawer.append(deepBody);
      insights.append(deepDrawer);
    }
    const jump = node('button', '최근 경기 요약 ↓', 'text-button account-insights-jump');
    jump.type = 'button';
    jump.addEventListener('click', () => { insights.scrollIntoView({block: 'start'}); title.focus({preventScroll: true}); });
    tools.prepend(jump);
  }
}

function renderLaneMatchupCard(item) {
  const opp = item?.lane_opponent;
  if (!opp?.champion_id) return null;
  const card = node('section', undefined, 'lane-matchup-card');
  card.setAttribute('aria-label', '맞라이너 1대1 비교');

  const head = node('div', undefined, 'lane-matchup-head');
  const fighterText = (name, row) => {
    const text = node('div', undefined, 'lane-fighter-text');
    text.append(node('strong', name), node('span', `${row.kills ?? '—'}/${row.deaths ?? '—'}/${row.assists ?? '—'}`, 'muted'));
    return text;
  };
  const leftSide = node('button', undefined, 'lane-fighter is-self');
  leftSide.type = 'button';
  leftSide.title = `${item.champion_name} 도감·통계 보기`;
  leftSide.append(championPortrait(item.champion_id), fighterText(item.champion_name, item));
  leftSide.addEventListener('click', () => { page('champions'); window.ChampionInsights?.champion(item.champion_id); });
  const vsLabel = node('span', 'VS', 'lane-vs-pill');
  const rightSide = node('button', undefined, 'lane-fighter is-opp');
  rightSide.type = 'button';
  rightSide.title = `${opp.champion_name} 도감·통계 보기`;
  rightSide.append(fighterText(opp.champion_name, opp), championPortrait(opp.champion_id));
  rightSide.addEventListener('click', () => { page('champions'); window.ChampionInsights?.champion(opp.champion_id); });
  head.append(leftSide, vsLabel, rightSide);

  // 아브실골 실시간 매치업 교차 참고 칩 (5판 이상 관측 시 표시)
  const lowEloInfo = window.ChampionInsights?.lowEloChampion?.(item.champion_id);
  const roleRow = lowEloInfo?.roles?.find(r => r.role === item.role) || lowEloInfo?.primary;
  const allMatchups = [
    ...(roleRow?.live_matchups?.easiest || []),
    ...(roleRow?.live_matchups?.hardest || []),
  ];
  const mu = allMatchups.find(m => m.opponent_id === opp.champion_id);
  if (mu) {
    const muNote = node(
      'p',
      `아브실골 실시간 매치업 참고: ${item.champion_name} vs ${opp.champion_name} 승률 ${Number(mu.win_rate).toFixed(1)}% (${mu.games}판 관측)`,
      'muted lane-matchup-meta-note',
    );
    card.append(head, muNote);
  } else {
    card.append(head);
  }

  const metricsGrid = node('div', undefined, 'lane-metrics-grid');
  const rows = [
    ['골드', item.gold, opp.gold, 'G'],
    ['CS', item.cs, opp.cs, ''],
    ['챔피언 피해', item.damage, opp.damage, ''],
  ].filter(([, a, b]) => Number.isFinite(a) && Number.isFinite(b));

  rows.forEach(([label, myVal, oppVal, suffix]) => {
    const diff = myVal - oppVal;
    const total = Math.max(1, myVal + oppVal);
    const myPct = Math.round((myVal / total) * 100);
    const col = node('div', undefined, 'lane-metric-item');
    const topLine = node('div', undefined, 'lane-metric-top');
    const diffText = `${diff > 0 ? '+' : ''}${diff.toLocaleString('ko-KR')}${suffix}`;
    topLine.append(
      node('span', `${myVal.toLocaleString('ko-KR')}${suffix}`),
      node('strong', `${label} (${diffText})`, diff > 0 ? 'delta-pos' : diff < 0 ? 'delta-neg' : ''),
      node('span', `${oppVal.toLocaleString('ko-KR')}${suffix}`),
    );
    const bar = node('div', undefined, 'lane-duel-track');
    bar.setAttribute('aria-hidden', 'true');
    const fill = node('span', undefined, 'lane-duel-self');
    fill.style.width = `${myPct}%`;
    bar.append(fill);
    col.append(topLine, bar);
    metricsGrid.append(col);
  });

  card.append(metricsGrid);
  return card;
}

function renderDeathZonesCard(data, item) {
  const zones = Array.isArray(data?.death_zones) ? data.death_zones : [];
  const soloDeaths = Number(data?.solo_deaths || 0);
  const points = Array.isArray(data?.points) ? data.points : [];
  const at14 = points
    .filter(p => Number.isFinite(p.minute) && Math.abs(p.minute - 14) <= 1.2 && Number.isFinite(p.gold_difference))
    .reduce((best, curr) => (!best || Math.abs(curr.minute - 14) < Math.abs(best.minute - 14) ? curr : best), null);
  const isThrowGame = Boolean(at14 && at14.gold_difference >= 1000 && item?.win === false);
  if (!zones.length && !soloDeaths && !isThrowGame) return null;

  const card = node('section', undefined, 'death-zones-card');
  card.setAttribute('aria-label', '데스 구역 및 시야 맥락');
  const head = node('div', undefined, 'death-zones-head');
  head.append(node('h3', '데스 구역 · 시야 점검'));
  const badges = node('div', undefined, 'death-zones-badges');
  if (isThrowGame) badges.append(node('span', `14분 +${Math.round(at14.gold_difference).toLocaleString()}G 후 역전패`, 'match-quick-tag warn'));
  if (soloDeaths > 0) badges.append(node('span', `단독 데스 ${soloDeaths}회`, 'match-quick-tag team'));
  if (badges.childNodes.length) head.append(badges);
  card.append(head);

  if (zones.length) {
    const list = node('div', undefined, 'death-zone-list');
    zones.slice(0, 5).forEach(z => {
      const row = node('div', undefined, 'death-zone-row');
      const top = node('div', undefined, 'death-zone-top');
      top.append(
        node('strong', z.zone),
        node('span', `${z.deaths}회 (${Number(z.share_pct).toFixed(0)}%)${z.no_ward_deaths > 0 ? ` · 무와드 ${z.no_ward_deaths}회` : ''}`, z.no_ward_deaths > 0 ? 'death-zone-warn' : 'muted'),
      );
      const track = node('div', undefined, 'death-zone-track');
      const fill = node('span', undefined, `death-zone-fill${z.no_ward_deaths > 0 ? ' is-warn' : ''}`);
      fill.style.width = `${Math.max(12, Math.min(100, Math.round(Number(z.share_pct) || 0)))}%`;
      track.append(fill);
      row.append(top, track);
      list.append(row);
    });
    card.append(list, node('p', '원시 좌표 없이 협곡 7개 구역으로 요약했습니다. 무와드 데스가 몰린 구역부터 리플레이로 점검해 보세요.', 'muted'));
  }
  return card;
}

function renderShoppingCard(data) {
  const shop = data?.shopping;
  if (!shop || (!shop.first_back && !shop.longest_unspent && !shop.visits?.length)) return null;
  const card = node('section', undefined, 'shopping-card');
  card.setAttribute('aria-label', '귀환과 골드 사용');
  card.append(node('h3', '귀환과 골드 사용'));
  const facts = node('div', undefined, 'shopping-facts');
  if (shop.first_back) {
    const back = shop.first_back;
    const gold = Number.isFinite(back.gold_before) ? ` · 들고 간 골드 ${back.gold_before.toLocaleString('ko-KR')}G` : '';
    const fact = node('p', undefined, 'shopping-fact');
    fact.append(node('strong', `첫 귀환 ${matchClock(back.minute)}`), node('span', `${gold}${back.after_death ? ' · 데스 직후 귀환' : ''}`));
    facts.append(fact);
  }
  if (shop.longest_unspent) {
    const hold = shop.longest_unspent;
    const fact = node('p', undefined, 'shopping-fact is-warn');
    fact.append(
      node('strong', `${matchClock(hold.from_minute)}–${matchClock(hold.to_minute)} 골드 보유`),
      node('span', ` · 1,500G 이상을 쓰지 못한 가장 긴 구간 (최대 ${hold.peak_gold.toLocaleString('ko-KR')}G)`),
    );
    facts.append(fact, node('p', '1,500G 넘게 들고도 집을 못 간 구간입니다. 웨이브나 싸움 때문에 귀환이 밀렸는지 확인해 보세요. 쓰지 않은 골드는 전투력이 되지 않습니다.', 'muted'));
  }
  card.append(facts);
  if (shop.visits?.length) {
    const list = node('ol', undefined, 'shop-visits');
    list.setAttribute('aria-label', '상점 방문별 구매 아이템');
    shop.visits.forEach(visit => {
      const entry = node('li', undefined, 'shop-visit');
      entry.append(node('span', matchClock(visit.minute), 'shop-visit-time'));
      const strip = window.GameIcons?.itemStrip(visit.items, true);
      if (strip) entry.append(strip);
      entry.append(node('span', `${visit.items.length}개 구매`, 'visually-hidden'));
      list.append(entry);
    });
    card.append(list);
  }
  return card;
}

function renderLaningScorecard(data) {
  const points = Array.isArray(data?.points) ? data.points : [];
  const pickNear = target =>
    points
      .filter(p => Number.isFinite(p.minute) && Math.abs(p.minute - target) <= 1.2 && Number.isFinite(p.gold_difference))
      .reduce((best, curr) => (!best || Math.abs(curr.minute - target) < Math.abs(best.minute - target) ? curr : best), null);

  const at10 = pickNear(10);
  const at14 = pickNear(14);
  if (!at10 && !at14) return null;

  const strip = node('div', undefined, 'laning-scorecard');
  strip.setAttribute('aria-label', '라인전 구간 성적표');
  for (const [title, pt] of [['라인전 중반', at10], ['포탑 방패 종료', at14]]) {
    if (!pt) continue;
    const gDiff = Math.round(pt.gold_difference);
    const csDiff = Number.isFinite(pt.cs_difference) ? pt.cs_difference : null;
    const stateCls = gDiff >= 250 ? 'is-ahead' : gDiff <= -250 ? 'is-behind' : 'is-even';
    const stateLabel = gDiff >= 250 ? '라인전 우위' : gDiff <= -250 ? '라인전 열세' : '라인전 백중';
    const pill = node('div', undefined, `laning-score-pill ${stateCls}`);
    const gTxt = `골드 ${gDiff > 0 ? '+' : ''}${gDiff.toLocaleString('ko-KR')}G`;
    const csTxt = csDiff !== null ? ` · CS ${csDiff > 0 ? '+' : ''}${csDiff}` : '';
    const lvDiff = Number.isFinite(pt.level_difference) ? pt.level_difference : null;
    const lvTxt = lvDiff !== null && lvDiff !== 0 ? ` · 레벨 ${lvDiff > 0 ? '+' : ''}${lvDiff}` : '';
    pill.append(
      node('small', `${title} · ${pt.minute}분`),
      node('strong', `${stateLabel} · ${gTxt}${csTxt}${lvTxt}`),
    );
    strip.append(pill);
  }
  return strip;
}

function formatKdaRatio(kills, deaths, assists) {
  if (!Number.isFinite(kills) || !Number.isFinite(deaths) || !Number.isFinite(assists)) return null;
  if (deaths === 0) return '완벽';
  return `${((kills + assists) / deaths).toFixed(2)}:1`;
}

function renderMatchTeam(box, item) {
  if (!item.scoreboard?.length) {
    box.append(node('p', '팀 비교는 전적을 새로 조회한 경기에서 확인할 수 있습니다. 보관한 리포트에는 개인 요약을 저장합니다.', 'empty-state'));
    return;
  }
  const sortByRole = (left, right) => ROLE_ORDER.indexOf(left.role) - ROLE_ORDER.indexOf(right.role);
  const allies = item.scoreboard.filter(player => player.is_ally).sort(sortByRole);
  const enemies = item.scoreboard.filter(player => !player.is_ally).sort(sortByRole);
  const sumField = (rows, field) => rows.reduce((total, row) => total + (Number.isFinite(row[field]) ? row[field] : 0), 0);
  const allyKills = sumField(allies, 'kills');
  const enemyKills = sumField(enemies, 'kills');
  const allyGold = sumField(allies, 'gold');
  const enemyGold = sumField(enemies, 'gold');
  const maxDamage = Math.max(1, ...item.scoreboard.map(player => (Number.isFinite(player.damage) ? player.damage : 0)));

  // Render compact team totals comparison bar above the scoreboard.
  const summaryBar = node('div', undefined, 'scoreboard-summary');
  const totalKills = allyKills + enemyKills;
  const allyKillPct = totalKills > 0 ? Math.round((allyKills / totalKills) * 100) : 50;
  const allyMeta = node('div', undefined, 'scoreboard-summary-side ally');
  allyMeta.append(node('span', '아군 합계'), node('strong', `${allyKills}킬 · ${(allyGold / 1000).toFixed(1)}kG`));
  const barTrack = node('div', undefined, 'scoreboard-balance-track');
  barTrack.setAttribute('aria-hidden', 'true');
  const barAlly = node('span', undefined, 'scoreboard-balance-ally');
  barAlly.style.width = `${allyKillPct}%`;
  barTrack.append(barAlly);
  const enemyMeta = node('div', undefined, 'scoreboard-summary-side enemy');
  enemyMeta.append(node('strong', `${enemyKills}킬 · ${(enemyGold / 1000).toFixed(1)}kG`), node('span', '상대 합계'));
  summaryBar.append(allyMeta, barTrack, enemyMeta);
  box.append(summaryBar);

  const wrap = node('div', undefined, 'table-scroll');
  const table = node('table', undefined, 'scoreboard-table');
  const header = node('tr');
  const hasAnyItems = item.scoreboard.some(player => Array.isArray(player.items) && player.items.length);
  const colTitles = hasAnyItems
    ? ['챔피언', '포지션', '아이템 빌드', 'K / D / A', '골드', '챔피언 피해', '시야']
    : ['챔피언', '포지션', 'K / D / A', '골드', '챔피언 피해', '시야'];
  table.append(node('caption', '참가자 이름을 제외한 경기 종료 수치 · 피해량 막대는 이번 경기 최대 피해량 기준'));
  colTitles.forEach(title => {
    const th = node('th', title);
    th.scope = 'col';
    header.append(th);
  });
  const head = node('thead');
  head.append(header);
  table.append(head);
  const body = node('tbody');

  const appendTeamGroup = (teamLabel, teamClass, rows, teamKills, teamGold) => {
    if (!rows.length) return;
    const groupRow = node('tr', undefined, `scoreboard-team-header ${teamClass}`);
    const groupCell = node('th');
    groupCell.colSpan = colTitles.length;
    groupCell.scope = 'colgroup';
    groupCell.append(
      node('span', teamLabel, 'scoreboard-team-label'),
      node('span', `총 ${teamKills}킬 · ${teamGold.toLocaleString('ko-KR')}G`, 'scoreboard-team-totals'),
    );
    groupRow.append(groupRow.firstChild || groupCell);
    groupRow.replaceChildren(groupCell);
    body.append(groupRow);

    const topVal = field => Math.max(0, ...rows.map(p => (Number.isFinite(p[field]) ? p[field] : 0)));
    const topDamage = topVal('damage');
    const topVision = topVal('vision');
    const topGold = topVal('gold');

    rows.forEach(player => {
      const row = node('tr', undefined, player.is_self ? 'scoreboard-self' : '');
      const champCell = node('td', undefined, 'scoreboard-champion');
      const champLink = node('button', undefined, 'scoreboard-champ-btn');
      champLink.type = 'button';
      champLink.title = `${player.champion_name} 도감·스킬 보기`;
      champLink.addEventListener('click', () => {
        page('champions');
        window.ChampionInsights?.champion(player.champion_id);
      });
      const avatar = window.GameIcons ? window.GameIcons.avatarWithLevel(player.champion_id, player.champ_level) : championPortrait(player.champion_id);
      const miniLoadout = window.GameIcons?.loadoutCluster(player, true);
      const nameWrap = node('span', undefined, 'scoreboard-name-wrap');
      const nameRow = node('span', undefined, 'scoreboard-name-row');
      nameRow.append(node('strong', player.champion_name));
      if (player.is_self) nameRow.append(node('span', '나', 'scoreboard-self-badge'));
      nameWrap.append(nameRow);
      const badges = [];
      if (topDamage > 0 && player.damage === topDamage) badges.push(['딜 1위', 'is-dmg']);
      else if (topGold > 0 && player.gold === topGold) badges.push(['골드 1위', 'is-gold']);
      if (topVision > 0 && player.vision === topVision) badges.push(['시야 1위', 'is-vision']);
      if (badges.length) {
        const badgeLine = node('span', undefined, 'scoreboard-leader-badges');
        badges.slice(0, 2).forEach(([txt, cls]) => badgeLine.append(node('span', txt, `scoreboard-leader-tag ${cls}`)));
        nameWrap.append(badgeLine);
      }
      champLink.append(avatar);
      if (miniLoadout) champLink.append(miniLoadout);
      champLink.append(nameWrap);
      champCell.append(champLink);

      const roleCell = node('td');
      const roleBadge = node('span', undefined, 'match-role-badge');
      const posImg = window.GameIcons?.positionIcon(player.role, 'badge-role-icon');
      if (posImg) roleBadge.append(posImg);
      roleBadge.append(node('span', ROLE_LABELS_KO[player.role] || player.role));
      roleCell.append(roleBadge);

      const kdaCell = node('td', undefined, 'scoreboard-kda');
      const kdaLine = node('span', undefined, 'scoreboard-kda-nums');
      kdaLine.append(
        node('span', `${player.kills ?? '—'} / `),
        node('span', String(player.deaths ?? '—'), 'kda-deaths'),
        node('span', ` / ${player.assists ?? '—'}`),
      );
      kdaCell.append(kdaLine);
      const ratio = formatKdaRatio(player.kills, player.deaths, player.assists);
      if (ratio) kdaCell.append(node('small', ratio, 'scoreboard-kda-ratio'));

      const goldCell = node('td', player.gold === null || player.gold === undefined ? '—' : player.gold.toLocaleString('ko-KR'));

      const damageCell = node('td', undefined, 'scoreboard-damage');
      const hasDamage = Number.isFinite(player.damage);
      damageCell.append(node('span', hasDamage ? player.damage.toLocaleString('ko-KR') : '—'));
      if (hasDamage) {
        const dmgTrack = node('div', undefined, 'damage-bar-track');
        dmgTrack.setAttribute('aria-hidden', 'true');
        const dmgFill = node('span', undefined, `damage-bar-fill ${teamClass}`);
        dmgFill.style.width = `${Math.max(4, Math.min(100, Math.round((player.damage / maxDamage) * 100)))}%`;
        dmgTrack.append(dmgFill);
        damageCell.append(dmgTrack);
      }

      const visionCell = node('td', player.vision === null || player.vision === undefined ? '—' : player.vision.toLocaleString('ko-KR'));
      if (hasAnyItems) {
        const itemsCell = node('td', undefined, 'scoreboard-items');
        const strip = window.GameIcons?.itemStrip(player.items, true);
        if (strip) itemsCell.append(strip);
        row.append(champCell, roleCell, itemsCell, kdaCell, goldCell, damageCell, visionCell);
      } else {
        row.append(champCell, roleCell, kdaCell, goldCell, damageCell, visionCell);
      }
      body.append(row);
    });
  };

  appendTeamGroup('아군 팀', 'ally', allies, allyKills, allyGold);
  appendTeamGroup('상대 팀', 'enemy', enemies, enemyKills, enemyGold);
  table.append(body);
  wrap.append(table);
  box.append(wrap, node('p', '수치는 종료 시점의 기록입니다. 높은 수치만으로 기여도·팀운·실력을 판정하지 않습니다.', 'muted'));
}

function renderTurningPoints(data) {
  const turning = data.turning_point;
  const objectives = Array.isArray(data.objectives) ? data.objectives : [];
  if (!turning && !objectives.length) return null;
  const card = node('section', undefined, 'turning-points-card');
  card.setAttribute('aria-label', '핵심 전환 장면');
  card.append(node('p', '리플레이에서 먼저 열어볼 장면', 'section-kicker'), node('h3', '핵심 전환 장면'));
  if (turning) {
    card.append(
      node(
        'p',
        `최대 격차 하락 · ${matchClock(turning.from_minute)} → ${matchClock(turning.to_minute)} (${turning.gold_swing.toLocaleString('ko-KR')}G)${Number.isInteger(turning.deaths_in_window) ? ` · 이 구간 내 데스 ${turning.deaths_in_window}회` : ''}`,
        'turning-highlight',
      ),
      node(
        'p',
        '맞라이너와 골드 차이가 가장 크게 벌어진 1분입니다. 이 구간에서 싸움·귀환·오브젝트 중 어떤 선택이 어긋났는지 리플레이로 확인해 보세요.',
        'muted',
      ),
    );
  }
  if (objectives.length) {
    const prepped = objectives.filter(item => item.ward_placed_before_60s > 0).length;
    card.append(
      node('h4', `주요 오브젝트 시야 준비 · ${objectives.length}건 중 처치 1분 전 본인 와드 ${prepped}건`),
    );
    const chips = node('div', undefined, 'objective-chip-list');
    objectives.forEach(item => {
      const outcome = item.ally_secured ? '아군 확보' : '상대 확보';
      const ward = item.ward_placed_before_60s > 0 ? `사전 와드 ${item.ward_placed_before_60s}` : '사전 와드 없음';
      chips.append(
        node(
          'span',
          `${matchClock(item.minute)} ${item.monster} · ${outcome} · ${ward}`,
          item.ally_secured ? 'objective-chip ally' : 'objective-chip enemy',
        ),
      );
    });
    card.append(chips);
  }
  return card;
}

function renderMatchTeamShares(item) {
  const pairs = [
    ['골드 비중', '골드', item.gold, item.team_gold, false],
    ['챔피언 피해', '딜량', item.damage, item.team_damage, false],
    ['받은 피해', '탱킹', item.damage_taken, item.team_damage_taken, false],
    ['시야 비중', '시야', item.vision, item.team_vision, false],
    ['데스 비중', '생존', item.deaths, item.team_deaths, true],
  ].filter(([, , val, total]) => Number.isFinite(val) && Number.isFinite(total) && total > 0 && val >= 0);
  if (pairs.length < 3) return null;
  const section = node('section', undefined, 'match-team-shares');
  section.setAttribute('aria-label', '이번 경기 팀 내 비중');
  section.append(node('p', '5인 평균(20%) 대비 내 기여', 'section-kicker'), node('h3', '이번 판 내 역할 오각형'));

  const sharesBody = node('div', undefined, 'match-shares-body');
  if (pairs.length === 5) {
    const radarAxes = pairs.map(([, shortLabel, val, total, isRisk]) => {
      const pct = (val / total) * 100;
      return {
        label: shortLabel,
        pct,
        visualPct: isRisk ? Math.max(4, Math.min(38, 40 - pct)) : pct,
        isAlert: isRisk && pct >= 25,
      };
    });
    const radarWrap = node('div', undefined, 'match-radar-wrap');
    radarWrap.append(renderFiveAxisRadar(radarAxes, '이번 경기 5축 역할 오각형'));
    sharesBody.append(radarWrap);
  }

  const grid = node('div', undefined, 'style-prob-list');
  pairs.forEach(([label, , val, total, isRisk]) => {
    const pct = Math.round((val / total) * 1000) / 10;
    const cls = isRisk && pct >= 25 ? 'style-prob-item is-alert' : (!isRisk && pct >= 25 ? 'style-prob-item is-primary' : 'style-prob-item');
    const row = node('div', undefined, cls);
    const head = node('div', undefined, 'style-prob-head');
    head.append(node('span', label), node('strong', `${pct.toFixed(1)}%`));
    const track = node('div', undefined, 'style-prob-track has-avg-marker');
    const fill = node('span', undefined, 'style-prob-fill');
    fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
    const avgMarker = node('span', undefined, 'share-avg-marker');
    avgMarker.style.left = `${TEAM_AVG_SHARE_PCT}%`;
    avgMarker.setAttribute('aria-hidden', 'true');
    avgMarker.title = `5인 팀 평균 ${TEAM_AVG_SHARE_PCT}%`;
    track.append(fill, avgMarker);
    row.append(head, track);
    grid.append(row);
  });
  sharesBody.append(grid);
  section.append(
    sharesBody,
    node('p', '점선 오각형·막대 기준선은 5인 평균(20%)입니다. 생존 축은 데스 비중이 낮을수록 바깥으로 넓어집니다.', 'muted'),
  );
  return section;
}

function interpolateGoldDiff(points, targetMinute) {
  if (!points.length) return 0;
  if (targetMinute <= points[0].minute) return points[0].gold_difference;
  const lastPoint = points[points.length - 1];
  if (targetMinute >= lastPoint.minute) return lastPoint.gold_difference;
  for (let index = 1; index < points.length; index++) {
    const prev = points[index - 1];
    const curr = points[index];
    if (targetMinute <= curr.minute) {
      const span = curr.minute - prev.minute;
      if (span <= 0) return curr.gold_difference;
      const ratio = (targetMinute - prev.minute) / span;
      return prev.gold_difference + (curr.gold_difference - prev.gold_difference) * ratio;
    }
  }
  return lastPoint.gold_difference;
}

function buildTimelineSkeleton() {
  const skeleton = node('div', undefined, 'flow-skeleton');
  skeleton.setAttribute('aria-busy', 'true');
  skeleton.append(
    node('div', undefined, 'skeleton-grid-2'),
    node('div', undefined, 'skeleton-block skeleton-chart'),
    node('p', '공식 타임라인을 불러오는 중입니다.', 'muted'),
  );
  const grid = skeleton.firstChild;
  grid.append(node('div', undefined, 'skeleton-block skeleton-card'), node('div', undefined, 'skeleton-block skeleton-card'));
  return skeleton;
}

function renderInteractiveGoldChart(data, points, chartIdSuffix) {
  const container = node('div', undefined, 'timeline-chart-wrap');
  const maxTime = Math.max(1, ...points.map(point => point.minute));
  const maxDelta = Math.max(500, ...points.map(point => Math.abs(point.gold_difference)));
  const xForMinute = minute => TIMELINE_PAD_LEFT + (minute / maxTime) * TIMELINE_PLOT_WIDTH;
  const yForDelta = delta => TIMELINE_ZERO_Y - (delta / maxDelta) * TIMELINE_HALF_HEIGHT;

  // Interactive readout bar above the chart for exact minute inspection.
  const readout = node('div', undefined, 'timeline-readout');
  readout.setAttribute('aria-live', 'polite');
  const defaultPoint = data.turning_point
    ? points.reduce((best, curr) => (Math.abs(curr.minute - data.turning_point.to_minute) < Math.abs(best.minute - data.turning_point.to_minute) ? curr : best), points[0])
    : points[points.length - 1];

  const updateReadout = point => {
    const diffText = `${point.gold_difference > 0 ? '+' : ''}${Math.round(point.gold_difference).toLocaleString('ko-KR')}G`;
    const diffClass = point.gold_difference > 0 ? 'delta-pos' : point.gold_difference < 0 ? 'delta-neg' : '';
    const csDiff = Number.isFinite(point.cs_difference)
      ? `${point.cs_difference > 0 ? '+' : ''}${point.cs_difference}`
      : '—';
    readout.replaceChildren(
      node('strong', `${point.minute}분 시점`),
      node('span', `내 골드 ${Number.isFinite(point.gold) ? point.gold.toLocaleString('ko-KR') : '—'}`),
      node('span', `상대 ${Number.isFinite(point.opponent_gold) ? point.opponent_gold.toLocaleString('ko-KR') : '—'}`),
      node('strong', `격차 ${diffText}`, diffClass),
      node('span', `CS 차이 ${csDiff}`, 'muted'),
    );
  };
  updateReadout(defaultPoint);

  const svgNs = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(svgNs, 'svg');
  svg.setAttribute('viewBox', `0 0 ${TIMELINE_VIEWBOX_WIDTH} ${TIMELINE_VIEWBOX_HEIGHT}`);
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', '시간에 따른 같은 포지션 상대 대비 골드 차이');
  svg.classList.add('timeline-chart');

  const createSvg = (tag, attrs, text) => {
    const el = document.createElementNS(svgNs, tag);
    Object.entries(attrs).forEach(([key, val]) => el.setAttribute(key, String(val)));
    if (text !== undefined) el.textContent = text;
    return el;
  };

  // Gradient and clip definitions for dual-tone above/below zero fill.
  const defs = createSvg('defs', {});
  const posGradId = `gold-pos-${chartIdSuffix}`;
  const negGradId = `gold-neg-${chartIdSuffix}`;
  const clipPosId = `clip-pos-${chartIdSuffix}`;
  const clipNegId = `clip-neg-${chartIdSuffix}`;

  const posGrad = createSvg('linearGradient', { id: posGradId, x1: '0', y1: '0', x2: '0', y2: '1' });
  posGrad.append(
    createSvg('stop', { offset: '0%', 'stop-color': '#5383e8', 'stop-opacity': '0.36' }),
    createSvg('stop', { offset: '100%', 'stop-color': '#5383e8', 'stop-opacity': '0.03' }),
  );
  const negGrad = createSvg('linearGradient', { id: negGradId, x1: '0', y1: '0', x2: '0', y2: '1' });
  negGrad.append(
    createSvg('stop', { offset: '0%', 'stop-color': '#e84057', 'stop-opacity': '0.03' }),
    createSvg('stop', { offset: '100%', 'stop-color': '#e84057', 'stop-opacity': '0.36' }),
  );
  const clipPos = createSvg('clipPath', { id: clipPosId });
  clipPos.append(createSvg('rect', { x: TIMELINE_PAD_LEFT, y: TIMELINE_PAD_TOP - 8, width: TIMELINE_PLOT_WIDTH, height: TIMELINE_ZERO_Y - TIMELINE_PAD_TOP + 8 }));
  const clipNeg = createSvg('clipPath', { id: clipNegId });
  clipNeg.append(createSvg('rect', { x: TIMELINE_PAD_LEFT, y: TIMELINE_ZERO_Y, width: TIMELINE_PLOT_WIDTH, height: TIMELINE_VIEWBOX_HEIGHT - TIMELINE_ZERO_Y }));
  defs.append(posGrad, negGrad, clipPos, clipNeg);
  svg.append(defs);

  // Highlight turning point swing interval on the chart background.
  if (data.turning_point && Number.isFinite(data.turning_point.from_minute) && Number.isFinite(data.turning_point.to_minute)) {
    const bandX = xForMinute(data.turning_point.from_minute);
    const bandW = Math.max(8, xForMinute(data.turning_point.to_minute) - bandX);
    svg.append(
      createSvg('rect', {
        x: bandX,
        y: TIMELINE_PAD_TOP,
        width: bandW,
        height: TIMELINE_PLOT_HEIGHT,
        class: 'timeline-turning-band',
      }),
    );
  }

  // Horizontal gridlines and labels.
  for (const value of [-maxDelta, 0, maxDelta]) {
    const gridY = yForDelta(value);
    svg.append(
      createSvg('line', {
        x1: TIMELINE_PAD_LEFT,
        x2: TIMELINE_PAD_LEFT + TIMELINE_PLOT_WIDTH,
        y1: gridY,
        y2: gridY,
        class: value === 0 ? 'timeline-zero-line' : 'timeline-grid',
      }),
      createSvg(
        'text',
        { x: TIMELINE_PAD_LEFT - 8, y: gridY + 4, 'text-anchor': 'end' },
        value === 0 ? '0G' : `${value > 0 ? '+' : ''}${Math.round(value).toLocaleString('ko-KR')}`,
      ),
    );
  }

  // X-axis minute ticks every 5 minutes.
  for (let minute = 0; minute <= maxTime; minute += 5) {
    svg.append(
      createSvg(
        'text',
        { x: xForMinute(minute), y: TIMELINE_VIEWBOX_HEIGHT - 12, 'text-anchor': 'middle' },
        `${minute}분`,
      ),
    );
  }

  // Dual-tone area fills and split-color strokes.
  const lineCoords = points.map(point => `${xForMinute(point.minute).toFixed(1)},${yForDelta(point.gold_difference).toFixed(1)}`).join(' ');
  const firstX = xForMinute(points[0].minute).toFixed(1);
  const lastX = xForMinute(points[points.length - 1].minute).toFixed(1);
  const areaPoints = `${firstX},${TIMELINE_ZERO_Y} ${lineCoords} ${lastX},${TIMELINE_ZERO_Y}`;

  svg.append(
    createSvg('polygon', { points: areaPoints, fill: `url(#${posGradId})`, 'clip-path': `url(#${clipPosId})` }),
    createSvg('polygon', { points: areaPoints, fill: `url(#${negGradId})`, 'clip-path': `url(#${clipNegId})` }),
    createSvg('polyline', { points: lineCoords, fill: 'none', class: 'timeline-line timeline-line-pos', 'clip-path': `url(#${clipPosId})` }),
    createSvg('polyline', { points: lineCoords, fill: 'none', class: 'timeline-line timeline-line-neg', 'clip-path': `url(#${clipNegId})` }),
  );

  // Objective markers along the bottom plot rail.
  const objectiveY = TIMELINE_PAD_TOP + TIMELINE_PLOT_HEIGHT - 6;
  (data.objectives ?? []).forEach(obj => {
    if (!Number.isFinite(obj.minute)) return;
    const objX = xForMinute(obj.minute);
    const diamond = createSvg('polygon', {
      points: `${objX},${objectiveY - 4} ${objX + 4},${objectiveY} ${objX},${objectiveY + 4} ${objX - 4},${objectiveY}`,
      class: obj.ally_secured ? 'timeline-obj-marker ally' : 'timeline-obj-marker enemy',
    });
    diamond.append(createSvg('title', {}, `${matchClock(obj.minute)} ${obj.monster} (${obj.ally_secured ? '아군 확보' : '상대 확보'})`));
    svg.append(diamond);
  });

  // Player death markers interpolated onto the gold curve.
  (data.deaths ?? []).forEach(deathMinute => {
    if (!Number.isFinite(deathMinute) || deathMinute < 0 || deathMinute > maxTime) return;
    const deathX = xForMinute(deathMinute);
    const deathY = yForDelta(interpolateGoldDiff(points, deathMinute));
    const dot = createSvg('circle', { cx: deathX, cy: deathY, r: 4, class: 'timeline-death-marker' });
    dot.append(createSvg('title', {}, `본인 데스 · ${matchClock(deathMinute)}`));
    svg.append(dot);
  });

  // Active crosshair and focus dot updated on hover/keyboard focus.
  const activeLine = createSvg('line', {
    x1: xForMinute(defaultPoint.minute),
    x2: xForMinute(defaultPoint.minute),
    y1: TIMELINE_PAD_TOP,
    y2: TIMELINE_PAD_TOP + TIMELINE_PLOT_HEIGHT,
    class: 'timeline-cursor-line',
  });
  const activeDot = createSvg('circle', {
    cx: xForMinute(defaultPoint.minute),
    cy: yForDelta(defaultPoint.gold_difference),
    r: 5,
    class: 'timeline-active-dot',
  });
  svg.append(activeLine, activeDot);

  const highlightPoint = point => {
    const px = xForMinute(point.minute);
    const py = yForDelta(point.gold_difference);
    activeLine.setAttribute('x1', String(px));
    activeLine.setAttribute('x2', String(px));
    activeDot.setAttribute('cx', String(px));
    activeDot.setAttribute('cy', String(py));
    updateReadout(point);
  };

  // Interactive hit bands for smooth mouse hover and keyboard traversal.
  const stepWidth = Math.max(12, TIMELINE_PLOT_WIDTH / Math.max(1, points.length));
  points.forEach(point => {
    const px = xForMinute(point.minute);
    const hit = createSvg('rect', {
      x: Math.max(TIMELINE_PAD_LEFT, px - stepWidth / 2),
      y: TIMELINE_PAD_TOP,
      width: stepWidth,
      height: TIMELINE_PLOT_HEIGHT,
      fill: 'transparent',
      class: 'timeline-hit-band',
    });
    hit.addEventListener('mouseenter', () => highlightPoint(point));
    hit.addEventListener('click', () => highlightPoint(point));
    svg.append(hit);
  });

  const legend = node('div', undefined, 'timeline-legend');
  legend.append(
    node('span', '골드 우위', 'legend-item pos'),
    node('span', '열세', 'legend-item neg'),
    node('span', '본인 데스', 'legend-item death'),
    node('span', '주요 오브젝트', 'legend-item obj'),
  );

  container.append(readout, (() => {
    const scroll = node('div', undefined, 'timeline-chart-scroll');
    scroll.append(svg);
    return scroll;
  })(), legend);
  return container;
}

async function renderMatchFlow(box, item, sequence) {
  box.replaceChildren();
  if (!item.timeline_ref) {
    box.append(node('p', '이 경기의 흐름을 보려면 전적을 다시 불러와주세요. 경기 연결은 조회 후 30분 동안 유지됩니다.', 'empty-state'));
    return;
  }
  box.append(buildTimelineSkeleton());
  try {
    const data = await api(`/api/riot/timeline/${encodeURIComponent(item.timeline_ref)}`);
    if (sequence !== autoReportSequence) return;
    box.replaceChildren();
    if (!data.available) {
      box.append(node('p', '표시할 타임라인 프레임이 없습니다.', 'empty-state'));
      return;
    }
    window.AICoach?.updateMatchBriefTimeline?.(item, data, sequence);
    const practice = renderEvidencePractice(item.role, data);
    const turning = renderTurningPoints(data);
    if (practice && turning) {
      const grid = node('div', undefined, 'flow-highlights-grid');
      grid.append(practice, turning);
      box.append(grid);
    } else {
      if (practice) box.append(practice);
      if (turning) box.append(turning);
    }
    const shoppingCard = renderShoppingCard(data);
    const deathZonesCard = renderDeathZonesCard(data, item);
    if (shoppingCard && deathZonesCard) {
      const diagGrid = node('div', undefined, 'flow-highlights-grid');
      diagGrid.append(shoppingCard, deathZonesCard);
      box.append(diagGrid);
    } else {
      if (shoppingCard) box.append(shoppingCard);
      if (deathZonesCard) box.append(deathZonesCard);
    }
    box.append(node('h3', '같은 포지션 상대와 골드 차이'));
    const laningCard = renderLaningScorecard(data);
    if (laningCard) box.append(laningCard);
    const points = data.points.filter(point => Number.isFinite(point.gold_difference));
    if (points.length > 1) {
      box.append(renderInteractiveGoldChart(data, points, sequence));
    }
    const table = node('table');
    const header = node('tr');
    table.append(node('caption', '주요 시점의 실제 프레임 · CS는 정글 몬스터 포함'));
    ['시점', '내 골드', '상대 골드', '골드 차이', '내 CS', '상대 CS', 'CS 차이'].forEach(title => {
      const th = node('th', title);
      th.scope = 'col';
      header.append(th);
    });
    const head = node('thead');
    head.append(header);
    table.append(head);
    const body = node('tbody');
    const milestones = data.points.filter(point => point.minute > 0 && Math.abs(point.minute / 5 - Math.round(point.minute / 5)) < 0.02);
    const last = data.points.at(-1);
    if (last && !milestones.includes(last)) milestones.push(last);
    milestones.forEach(point => {
      const row = node('tr');
      const values = [point.minute, point.gold, point.opponent_gold, point.gold_difference, point.cs, point.opponent_cs, point.cs_difference];
      values.forEach((value, idx) => {
        const isDelta = idx === 3 || idx === 6;
        const deltaClass = isDelta && Number.isFinite(value) ? (value > 0 ? 'delta-pos' : value < 0 ? 'delta-neg' : undefined) : undefined;
        const text = value === null || value === undefined
          ? '—'
          : idx === 0
            ? `${value}분`
            : `${isDelta && value > 0 ? '+' : ''}${Number(value).toLocaleString('ko-KR')}`;
        row.append(node('td', text, deltaClass));
      });
      body.append(row);
    });
    table.append(body);
    const wrap = node('div', undefined, 'table-scroll');
    wrap.append(table);
    const rawTableDrawer = node('details', undefined, 'flow-raw-table-drawer');
    rawTableDrawer.append(node('summary', '5분 단위 상세 수치 표 보기'), wrap);
    box.append(rawTableDrawer);
    box.append(
      node('p', `데스 시점: ${data.deaths.length ? data.deaths.map(matchClock).join(' · ') : '기록 없음'}`, 'muted'),
    );
  } catch (error) {
    if (sequence === autoReportSequence) {
      box.replaceChildren(node('p', error.message, 'error-text'));
      const retry = node('button', '흐름 다시 불러오기', 'text-button');
      retry.addEventListener('click', () => renderMatchFlow(box, item, sequence));
      box.append(retry);
    }
  }
}

let recentOutcomeFilter = '';
function applyRecentMatchFilters() {
  const role = $('recent-role').value;
  const rows = [...$('riot-matches').querySelectorAll('.match-import')];
  rows.forEach(row => {
    const roleMismatch = !!role && row.dataset.role !== role;
    const outcomeMismatch =
      (recentOutcomeFilter === 'win' && !row.classList.contains('match-win')) ||
      (recentOutcomeFilter === 'loss' && !row.classList.contains('match-loss')) ||
      (recentOutcomeFilter === 'review' && row.dataset.reviewPriority !== 'true');
    row.hidden = roleMismatch || outcomeMismatch;
  });
  const selected = rows.find(row => row.querySelector('[aria-pressed=true]'));
  if (selected?.hidden || !selected) {
    const first = rows.find(row => !row.hidden);
    if (first) first.querySelector('button').click();
    else {
      rows.forEach(row => row.querySelector('button').setAttribute('aria-pressed', 'false'));
      autoReportSequence++;
      $('auto-report').replaceChildren(node('p', '선택한 필터 조건에 맞는 경기가 없습니다.', 'empty-state'));
    }
  }
}
$('recent-role').addEventListener('change', applyRecentMatchFilters);
$('recent-outcome-filters')?.querySelectorAll('button').forEach(btn => {
  btn.addEventListener('click', () => {
    recentOutcomeFilter = btn.dataset.outcome || '';
    $('recent-outcome-filters').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
    applyRecentMatchFilters();
  });
});
