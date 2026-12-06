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

function practiceSaveButton(action, status) {
  const save = node('button', '행동 노트에 저장', 'primary');
  save.addEventListener('click', () => {
    try {
      practiceNotes.save(action());
      renderNotes();
      status.textContent = '이 브라우저의 행동 노트에 저장했습니다.';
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
    let deathDetail = '공식 타임라인의 본인 첫 데스입니다. 리플레이에서 이 시각 직전의 내 위치와 가까운 아군 위치를 확인하세요.';
    if (ctx && Number.isFinite(ctx.attackers)) {
      const wardText = ctx.ward_placed_before_90s > 0
        ? `직전 90초 내 와드 ${ctx.ward_placed_before_90s}개 설치`
        : '직전 90초 내 본인 와드 설치 없음';
      const foeText = ctx.attackers >= 2 ? `상대 ${ctx.attackers}명 합류` : '상대 단독 교전';
      deathDetail = `공식 타임라인의 본인 첫 데스입니다(${foeText} · ${wardText}). 리플레이에서 이 시각 직전의 시야와 가까운 아군 위치를 확인하세요.`;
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

function renderStyleProfile(profile) {
  if (!profile) return null;
  if (!profile.available) {
    return profile.reason ? node('p', profile.reason, 'muted style-profile-note') : null;
  }
  const card = node('section', undefined, 'style-profile-card');
  card.setAttribute('aria-label', '최근 경기 플레이 유형');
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
  if (profile.strength) guidance.append(node('p', `강점: ${profile.strength}`));
  if (profile.role_context) guidance.append(node('p', `포지션 참고: ${profile.role_context}`, 'muted'));
  if (Array.isArray(profile.improvements) && profile.improvements.length) {
    guidance.append(node('h4', '보완해 볼 점'));
    const ul = node('ul');
    profile.improvements.forEach(text => ul.append(node('li', text)));
    guidance.append(ul);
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

function renderAccountSummary(data) {
  const box=$('account-summary');box.replaceChildren();box.hidden=false;
  const rank=node('div',undefined,'account-rank'); rank.append(node('small','현재 솔로랭크'));
  rank.append(node('strong',data.current_rank?`${data.current_rank.tier} ${data.current_rank.rank}`:'랭크 정보 없음'));
  rank.append(node('span',data.current_rank?`${data.current_rank.leaguePoints} LP`:'현재 조회 결과','muted'));box.append(rank);
  const pool=node('div',undefined,'account-pool');pool.append(node('small','이번에 불러온 챔피언'));
  const counts=new Map(); data.items.forEach(item=>{const row=counts.get(item.champion_id)||{id:item.champion_id,name:item.champion_name,count:0,wins:0,known:0};row.count++;row.wins+=Number(item.win===true);row.known+=Number(typeof item.win==='boolean');counts.set(row.id,row);});
  const list=node('div',undefined,'account-champions');[...counts.values()].sort((a,b)=>b.count-a.count).slice(0,4).forEach(r=>{const button=node('button',undefined,'pool-champion'), text=node('span');text.append(node('strong',r.name),node('small',`${r.count}경기 · ${r.known?`${Math.round(r.wins/r.known*100)}%`:'승률 —'}`));button.append(championPortrait(r.id),text);button.addEventListener('click',()=>{page('champions');window.ChampionInsights?.champion(r.id);});list.append(button);});pool.append(list);box.append(pool);
  const disclosure=node('details',undefined,'account-source');disclosure.append(node('summary','조회 범위'));
  disclosure.append(node('p',`${data.source} · 분석 ${data.items.length}경기 · 제외 ${data.skipped}경기${data.cached?' · 60초 캐시':''}`,'muted'),node('p',data.caveat,'muted'));
  if (data.exclusion_counts) Object.entries(data.exclusion_counts).forEach(([reason,count])=>disclosure.append(node('p',`${reason} ${count}경기`,'muted')));
  if (data.checked_at) disclosure.append(node('p',`조회 ${new Date(data.checked_at).toLocaleString('ko-KR')}`,'muted')); box.append(disclosure);
  const styleCard = renderStyleProfile(data.style_profile);
  if (styleCard) box.append(styleCard);
}

function renderMatchTeam(box,item) {
  if (!item.scoreboard?.length) {box.append(node('p','팀 비교는 전적을 새로 조회한 경기에서 확인할 수 있습니다. 보관한 리포트에는 개인 요약을 저장합니다.','empty-state'));return;}
  const wrap=node('div',undefined,'table-scroll'), table=node('table'), header=node('tr'); table.append(node('caption','참가자 이름을 제외한 경기 종료 수치'));
  ['팀','챔피언','포지션','K / D / A','골드','챔피언 피해','시야'].forEach(t=>{const th=node('th',t);th.scope='col';header.append(th);});const head=node('thead');head.append(header);table.append(head);const body=node('tbody');
  const order=['TOP','JUNGLE','MID','BOT','SUPPORT'];[...item.scoreboard].sort((a,b)=>Number(b.is_ally)-Number(a.is_ally)||order.indexOf(a.role)-order.indexOf(b.role)).forEach(p=>{
    const row=node('tr',undefined,p.is_self?'scoreboard-self':'');row.append(node('td',p.is_ally?'아군':'상대'));
    const cell=node('td',undefined,'scoreboard-champion');cell.append(championPortrait(p.champion_id),node('span',`${p.champion_name}${p.is_self?' · 나':''}`));row.append(cell,node('td',p.role),node('td',[p.kills,p.deaths,p.assists].map(v=>v??'—').join(' / ')));
    [p.gold,p.damage,p.vision].forEach(v=>row.append(node('td',v===null||v===undefined?'—':v.toLocaleString('ko-KR'))));body.append(row);
  });table.append(body);wrap.append(table);box.append(wrap,node('p','수치는 종료 시점의 기록입니다. 높은 수치만으로 기여도·팀운·실력을 판정하지 않습니다.','muted'));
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
        `최대 격차 하락 · ${matchClock(turning.from_minute)} → ${matchClock(turning.to_minute)} (${turning.gold_swing.toLocaleString('ko-KR')}G)`,
        'turning-highlight',
      ),
      node(
        'p',
        '상대 포지션 대비 골드 차이가 가장 크게 꺾인 구간입니다. 이 1분 동안 어떤 싸움·귀환·오브젝트 선택이 있었는지 리플레이로 확인해 보세요.',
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
    ['골드 비중', item.gold, item.team_gold, false],
    ['챔피언 피해', item.damage, item.team_damage, false],
    ['받은 피해', item.damage_taken, item.team_damage_taken, false],
    ['시야 비중', item.vision, item.team_vision, false],
    ['데스 비중', item.deaths, item.team_deaths, true],
  ].filter(([, val, total]) => Number.isFinite(val) && Number.isFinite(total) && total > 0 && val >= 0);
  if (pairs.length < 3) return null;
  const section = node('section', undefined, 'match-team-shares');
  section.setAttribute('aria-label', '이번 경기 팀 내 비중');
  section.append(node('h3', '이번 판 우리 팀 안에서의 내 비중'));
  const grid = node('div', undefined, 'style-prob-list');
  pairs.forEach(([label, val, total, isRisk]) => {
    const pct = Math.round((val / total) * 1000) / 10;
    const cls = isRisk && pct >= 25 ? 'style-prob-item is-alert' : (!isRisk && pct >= 25 ? 'style-prob-item is-primary' : 'style-prob-item');
    const row = node('div', undefined, cls);
    const head = node('div', undefined, 'style-prob-head');
    head.append(node('span', label), node('strong', `${pct.toFixed(1)}%`));
    const track = node('div', undefined, 'style-prob-track');
    const fill = node('span', undefined, 'style-prob-fill');
    fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
    track.append(fill);
    row.append(head, track);
    grid.append(row);
  });
  section.append(
    grid,
    node('p', '우리 팀 5명 합계를 100%로 둔 상대 비중입니다. 팀 승패나 경기 길이와 무관하게 내가 팀에서 맡은 역할을 보여줍니다.', 'muted'),
  );
  return section;
}

async function renderMatchFlow(box,item,sequence) {
  box.replaceChildren();
  if (!item.timeline_ref) {box.append(node('p','이 경기의 흐름을 보려면 전적을 다시 불러와주세요. 경기 연결은 조회 후 30분 동안 유지됩니다.','empty-state'));return;}
  box.append(node('p','공식 타임라인을 불러오는 중입니다.','muted'));
  try {
    const data=await api(`/api/riot/timeline/${encodeURIComponent(item.timeline_ref)}`);
    if (sequence!==autoReportSequence) return;box.replaceChildren();
    if (!data.available) {box.append(node('p','표시할 타임라인 프레임이 없습니다.','empty-state'));return;}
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
    box.append(node('h3','같은 포지션 상대와 골드 차이'));
    const points=data.points.filter(p=>Number.isFinite(p.gold_difference));
    if (points.length>1) {
      const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 720 220');svg.setAttribute('role','img');svg.setAttribute('aria-label','시간에 따른 같은 포지션 상대 대비 골드 차이');svg.classList.add('timeline-chart');
      const maxTime=Math.max(1,...points.map(p=>p.minute)), maxDelta=Math.max(500,...points.map(p=>Math.abs(p.gold_difference)));
      const x=p=>52+p.minute/maxTime*640, y=p=>100-p.gold_difference/maxDelta*72;
      function draw(tag,attrs,text){const el=document.createElementNS(ns,tag);Object.entries(attrs).forEach(([k,v])=>el.setAttribute(k,String(v)));if(text!==undefined)el.textContent=text;svg.append(el);return el;}
      for (const value of [-maxDelta,0,maxDelta]) {const yy=100-value/maxDelta*72;draw('line',{x1:52,x2:692,y1:yy,y2:yy,class:'timeline-grid'});draw('text',{x:45,y:yy+4,'text-anchor':'end'},`${value>0?'+':''}${Math.round(value).toLocaleString()}`);}
      for (let minute=0;minute<=maxTime;minute+=5) draw('text',{x:52+minute/maxTime*640,y:198,'text-anchor':'middle'},`${minute}분`);
      draw('polyline',{points:points.map(p=>`${x(p)},${y(p)}`).join(' '),fill:'none',class:'timeline-line'});box.append(svg);
    }
    const table=node('table'), header=node('tr');table.append(node('caption','주요 시점의 실제 프레임 · CS는 정글 몬스터 포함'));
    ['시점','내 골드','상대 골드','골드 차이','내 CS','상대 CS','CS 차이'].forEach(t=>{const th=node('th',t);th.scope='col';header.append(th);});const head=node('thead');head.append(header);table.append(head);const body=node('tbody');
    const milestones=data.points.filter(p=>p.minute>0 && Math.abs(p.minute/5-Math.round(p.minute/5))<.02);const last=data.points.at(-1);if (last&&!milestones.includes(last)) milestones.push(last);
    milestones.forEach(p=>{const row=node('tr');[`${p.minute}분`,p.gold,p.opponent_gold,p.gold_difference,p.cs,p.opponent_cs,p.cs_difference].forEach((v,i)=>row.append(node('td',v===null?'—':i===0?v:`${[3,6].includes(i)&&v>0?'+':''}${Number(v).toLocaleString()}`)));body.append(row);});table.append(body);const wrap=node('div',undefined,'table-scroll');wrap.append(table);box.append(wrap);
    box.append(node('p',`데스 시점: ${data.deaths.length ? data.deaths.map(matchClock).join(' · ') : '기록 없음'}`,'muted'),node('p',data.caveat,'muted'));
  } catch(error) {if(sequence===autoReportSequence){box.replaceChildren(node('p',error.message,'error-text'));const retry=node('button','흐름 다시 불러오기','text-button');retry.addEventListener('click',()=>renderMatchFlow(box,item,sequence));box.append(retry);}}
}

$('recent-role').addEventListener('change',()=>{
  const role=$('recent-role').value, rows=[...$('riot-matches').querySelectorAll('.match-import')];rows.forEach(row=>row.hidden=!!role&&row.dataset.role!==role);
  const selected=rows.find(row=>row.querySelector('[aria-pressed=true]'));
  if (selected?.hidden || !selected) {const first=rows.find(row=>!row.hidden);if(first)first.querySelector('button').click();else {rows.forEach(row=>row.querySelector('button').setAttribute('aria-pressed','false'));autoReportSequence++;$('auto-report').replaceChildren(node('p','이번 조회 범위에 해당 포지션 경기가 없습니다.','empty-state'));}}
});
