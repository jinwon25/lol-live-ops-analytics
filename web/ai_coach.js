'use strict';
(() => {
  let aiStatus = { available: false, mode: 'grounded_fallback', model: null, provider: null, description: '' };
  let activeMatchPayload = null;
  let activeBriefState = null;
  const timelineCache = new Map();

  function modeBadge(res) {
    if (res?.mode === 'local_llm' && res?.model) {
      return node('span', `로컬 AI · ${res.model}`, 'ai-mode-badge is-llm');
    }
    return node('span', '자체 DB 근거 요약', 'ai-mode-badge');
  }

  function buildMatchBriefPayload(item, tl) {
    const metrics = item.report?.metrics || {};
    const deathShare =
      Number.isFinite(item.deaths) && Number.isFinite(item.team_deaths) && item.team_deaths > 0
        ? Number((item.deaths / item.team_deaths).toFixed(3))
        : null;

    let laneOpp = null;
    if (item.lane_opponent?.champion_name) {
      laneOpp = {
        champion_name: item.lane_opponent.champion_name,
        gold_diff: Number.isFinite(item.gold) && Number.isFinite(item.lane_opponent.gold) ? Math.round(item.gold - item.lane_opponent.gold) : null,
        cs_diff: Number.isFinite(item.cs) && Number.isFinite(item.lane_opponent.cs) ? Math.round(item.cs - item.lane_opponent.cs) : null,
        damage_diff: Number.isFinite(item.damage) && Number.isFinite(item.lane_opponent.damage) ? Math.round(item.damage - item.lane_opponent.damage) : null,
      };
    }

    let timelineFacts = null;
    if (tl?.available) {
      const deaths = (tl.deaths || []).filter(t => Number.isFinite(t) && t >= 0);
      const firstDeath = deaths.length ? Math.min(...deaths) : null;
      const pts = Array.isArray(tl.points) ? tl.points : [];
      const near = target =>
        pts
          .filter(p => Number.isFinite(p.minute) && Math.abs(p.minute - target) <= 1.2 && Number.isFinite(p.gold_difference))
          .reduce((best, cur) => (!best || Math.abs(cur.minute - target) < Math.abs(best.minute - target) ? cur : best), null);
      const objs = Array.isArray(tl.objectives) ? tl.objectives : [];
      timelineFacts = {
        first_death_minute: firstDeath,
        first_death_attackers: Number.isFinite(tl.early_death_context?.attackers) ? tl.early_death_context.attackers : null,
        first_death_ward_90s: Number.isFinite(tl.early_death_context?.ward_placed_before_90s) ? tl.early_death_context.ward_placed_before_90s : null,
        turning_from_minute: Number.isFinite(tl.turning_point?.from_minute) ? tl.turning_point.from_minute : null,
        turning_to_minute: Number.isFinite(tl.turning_point?.to_minute) ? tl.turning_point.to_minute : null,
        turning_gold_swing: Number.isFinite(tl.turning_point?.gold_swing) ? Math.round(tl.turning_point.gold_swing) : null,
        turning_deaths: Number.isInteger(tl.turning_point?.deaths_in_window) ? tl.turning_point.deaths_in_window : null,
        first_back_minute: Number.isFinite(tl.shopping?.first_back?.minute) ? tl.shopping.first_back.minute : null,
        first_back_gold: Number.isFinite(tl.shopping?.first_back?.gold_before) ? Math.round(tl.shopping.first_back.gold_before) : null,
        unspent_from_minute: Number.isFinite(tl.shopping?.longest_unspent?.from_minute) ? tl.shopping.longest_unspent.from_minute : null,
        unspent_to_minute: Number.isFinite(tl.shopping?.longest_unspent?.to_minute) ? tl.shopping.longest_unspent.to_minute : null,
        unspent_peak_gold: Number.isFinite(tl.shopping?.longest_unspent?.peak_gold) ? Math.round(tl.shopping.longest_unspent.peak_gold) : null,
        objectives_total: objs.length || null,
        objectives_warded: objs.length ? objs.filter(o => (o.ward_placed_before_60s || 0) > 0).length : null,
        gold_diff_10m: near(10) ? Math.round(near(10).gold_difference) : null,
        gold_diff_14m: near(14) ? Math.round(near(14).gold_difference) : null,
      };
    }

    return {
      champion_id: item.champion_id || null,
      champion_name: item.champion_name,
      role: item.role,
      win: typeof item.win === 'boolean' ? item.win : null,
      duration_minutes: Math.max(5, Math.min(120, Number(item.duration_minutes) || 20)),
      kills: Number.isFinite(item.kills) ? item.kills : null,
      deaths: Number.isFinite(item.deaths) ? item.deaths : null,
      assists: Number.isFinite(item.assists) ? item.assists : null,
      cs: Number.isFinite(item.cs) ? item.cs : null,
      control_wards_bought: Number.isFinite(item.control_wards_bought) ? item.control_wards_bought : null,
      gpm: Number.isFinite(metrics.gpm) ? metrics.gpm : null,
      dpm: Number.isFinite(metrics.dpm) ? metrics.dpm : null,
      vision_per_minute: Number.isFinite(metrics.vision_per_minute) ? metrics.vision_per_minute : null,
      kill_participation: Number.isFinite(metrics.kill_participation) ? metrics.kill_participation : null,
      cs_per_minute: Number.isFinite(metrics.cs_per_minute) ? metrics.cs_per_minute : null,
      damage_share: Number.isFinite(metrics.damage_share) ? metrics.damage_share : null,
      death_share: deathShare,
      lane_opponent: laneOpp,
      timeline: timelineFacts,
    };
  }

  function saveHabitWithToast(text, label = '체크리스트에 습관을 담았습니다.') {
    if (!text) return;
    try {
      window.PracticeNotes.save(text);
      if (typeof renderNotes === 'function') renderNotes();
      window.showToast?.(label);
    } catch (err) {
      window.showToast?.(err.message || '습관을 담지 못했습니다.');
    }
  }

  async function renderBrief(band, item, tl, sequence) {
    const payload = buildMatchBriefPayload(item, tl);
    activeMatchPayload = payload;
    refreshActiveMatchChip();
    try {
      const res = await api('/api/ai/match-brief', payload);
      if (sequence !== autoReportSequence || !band.isConnected) return;
      band.replaceChildren();
      const head = node('div', undefined, 'ai-brief-head');
      const headLeft = node('div', undefined, 'ai-brief-title');
      headLeft.append(node('h3', '이번 판 3줄 브리핑'), modeBadge(res));
      head.append(headLeft);
      if (Array.isArray(res.grounded_facts) && res.grounded_facts.length) {
        const facts = node('div', undefined, 'ai-fact-chips');
        res.grounded_facts.forEach(f => facts.append(node('span', f, 'ai-fact-chip')));
        head.append(facts);
      }
      band.append(head, node('p', res.headline, 'ai-brief-headline'));
      const list = node('ul', undefined, 'ai-brief-list');
      (res.bullets || []).forEach(b => list.append(node('li', b)));
      band.append(list);

      if (res.next_action) {
        const bar = node('div', undefined, 'ai-brief-action');
        const txt = node('p');
        txt.append(node('strong', '다음 판 행동 '), document.createTextNode(res.next_action));
        const btn = node('button', '+ 습관 담기', 'secondary-btn');
        btn.type = 'button';
        btn.addEventListener('click', () => saveHabitWithToast(res.next_action));
        bar.append(txt, btn);
        band.append(bar);
      }
    } catch {
      if (band.isConnected && !band.querySelector('.ai-brief-head')) band.remove();
    }
  }

  function mountMatchBrief(overviewPane, item, sequence) {
    if (!overviewPane || !item?.champion_name || !item?.role) return;
    const band = node('section', undefined, 'ai-brief-band');
    band.setAttribute('aria-label', '이번 판 3줄 브리핑');
    band.append(node('p', '이번 판 핵심 장면을 정리하고 있습니다…', 'muted ai-loading-line'));
    overviewPane.prepend(band);
    activeBriefState = { band, item, sequence };
    const cachedTl = item.timeline_ref ? timelineCache.get(item.timeline_ref) || null : null;
    renderBrief(band, item, cachedTl, sequence);
  }

  function updateMatchBriefTimeline(item, tl, sequence) {
    if (!item?.timeline_ref || !tl?.available) return;
    timelineCache.set(item.timeline_ref, tl);
    if (
      activeBriefState
      && activeBriefState.band.isConnected
      && activeBriefState.sequence === sequence
      && activeBriefState.item === item
    ) {
      renderBrief(activeBriefState.band, item, tl, sequence);
    }
  }

  function mountClimbPlan(data) {
    const items = Array.isArray(data?.items) ? data.items : [];
    if (items.length < 2) return null;

    const roleCounts = new Map();
    const champMap = new Map();
    let wins = 0, losses = 0, lossStreak = 0, streakOpen = true;
    let kSum = 0, dSum = 0, aSum = 0, kdaN = 0;
    let csSum = 0, csN = 0, kpSum = 0, kpN = 0;
    let winD = 0, winDN = 0, lossD = 0, lossDN = 0;

    items.forEach(it => {
      if (it.role) roleCounts.set(it.role, (roleCounts.get(it.role) || 0) + 1);
      if (it.win === true) { wins++; streakOpen = false; }
      else if (it.win === false) { losses++; if (streakOpen) lossStreak++; }
      else streakOpen = false;

      if (Number.isFinite(it.kills) && Number.isFinite(it.deaths) && Number.isFinite(it.assists)) {
        kSum += it.kills; dSum += it.deaths; aSum += it.assists; kdaN++;
        if (it.win === true) { winD += it.deaths; winDN++; }
        if (it.win === false) { lossD += it.deaths; lossDN++; }
      }
      const cspm = it.report?.metrics?.cs_per_minute;
      if (Number.isFinite(cspm)) { csSum += cspm; csN++; }
      const kp = it.report?.metrics?.kill_participation;
      if (Number.isFinite(kp)) { kpSum += kp * 100; kpN++; }

      if (it.champion_id) {
        const cur = champMap.get(it.champion_id) || { id: it.champion_id, name: it.champion_name, games: 0, wins: 0, known: 0 };
        cur.games++;
        if (it.win === true) cur.wins++;
        if (typeof it.win === 'boolean') cur.known++;
        champMap.set(it.champion_id, cur);
      }
    });

    const primaryRole = data.style_profile?.primary_role || [...roleCounts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
    if (!primaryRole) return null;

    const topChamps = [...champMap.values()]
      .sort((a, b) => b.games - a.games)
      .slice(0, 5)
      .map(c => ({
        champion_id: c.id,
        champion_name: c.name,
        games: c.games,
        win_rate_pct: c.known > 0 ? Number(((c.wins / c.known) * 100).toFixed(1)) : null,
      }));

    const payload = {
      primary_role: primaryRole,
      games: items.length,
      wins,
      losses,
      loss_streak: lossStreak,
      unique_champions: champMap.size || 1,
      avg_kda_ratio: kdaN > 0 ? Number((dSum === 0 ? (kSum + aSum) : (kSum + aSum) / dSum).toFixed(2)) : null,
      avg_deaths: kdaN > 0 ? Number((dSum / kdaN).toFixed(2)) : null,
      avg_cs_per_min: csN > 0 ? Number((csSum / csN).toFixed(2)) : null,
      avg_kp_pct: kpN > 0 ? Number((kpSum / kpN).toFixed(1)) : null,
      style_headline: data.style_profile?.headline || null,
      style_summary: data.style_profile?.summary || null,
      top_champions: topChamps,
      win_avg_deaths: winDN > 0 ? Number((winD / winDN).toFixed(2)) : null,
      loss_avg_deaths: lossDN > 0 ? Number((lossD / lossDN).toFixed(2)) : null,
    };

    const card = node('section', undefined, 'ai-climb-card');
    card.setAttribute('aria-label', '내 등반 처방전');
    card.append(node('p', '최근 경기와 KR 97,000경기 DB를 대조해 등반 처방전을 정리하고 있습니다…', 'muted ai-loading-line'));

    api('/api/ai/climb-plan', payload)
      .then(res => {
        if (!card.isConnected) return;
        card.replaceChildren();
        const head = node('div', undefined, 'ai-brief-head');
        const left = node('div', undefined, 'ai-brief-title');
        left.append(node('h3', '내 등반 처방전'), modeBadge(res));
        head.append(left, node('span', `최근 ${items.length}경기 · KR 97,000경기 DB`, 'muted'));
        card.append(head);

        const grid = node('div', undefined, 'ai-climb-summary');
        const diagBox = node('div', undefined, 'ai-climb-col');
        diagBox.append(node('small', '가장 먼저 고칠 부분'), node('p', res.diagnosis));
        const poolBox = node('div', undefined, 'ai-climb-col');
        poolBox.append(node('small', '챔피언 풀 제안'), node('p', res.pool_plan));
        grid.append(diagBox, poolBox);
        card.append(grid);

        if (Array.isArray(res.focus_points) && res.focus_points.length) {
          const list = node('ul', undefined, 'ai-brief-list');
          res.focus_points.forEach(pt => list.append(node('li', pt)));
          card.append(list);
        }

        if (res.habit) {
          const bar = node('div', undefined, 'ai-brief-action');
          const txt = node('p');
          txt.append(node('strong', '다음 10판 습관 '), document.createTextNode(res.habit));
          const btn = node('button', '+ 10판 습관 담기', 'secondary-btn');
          btn.type = 'button';
          btn.addEventListener('click', () => saveHabitWithToast(res.habit, '등반 10판 습관을 체크리스트에 담았습니다.'));
          bar.append(txt, btn);
          card.append(bar);
        }
      })
      .catch(() => {
        if (card.isConnected) card.remove();
      });

    return card;
  }

  let matchChipBtn = null;
  function refreshActiveMatchChip() {
    if (!matchChipBtn) return;
    if (activeMatchPayload) {
      matchChipBtn.hidden = false;
      matchChipBtn.textContent = `방금 연 ${activeMatchPayload.champion_name} 판 핵심 문제 정리`;
    } else {
      matchChipBtn.hidden = true;
    }
  }

  async function checkStatus() {
    try {
      aiStatus = await api('/api/ai/status');
    } catch {
      aiStatus = { available: false, mode: 'grounded_fallback', model: null, provider: null, description: '자체 DB 근거 요약 모드로 동작합니다.' };
    }
    const pill = $('ai-coach-status-pill');
    if (pill) {
      pill.textContent = aiStatus.available ? `로컬 AI 연결됨 · ${aiStatus.model}` : '자체 DB 근거 요약 · 로컬 AI 대기';
      pill.className = `ai-mode-badge${aiStatus.available ? ' is-llm' : ''}`;
    }
    const hint = $('ai-coach-setup-hint');
    if (hint) {
      hint.hidden = Boolean(aiStatus.available);
    }
    return aiStatus;
  }

  function initCoachQA() {
    const root = $('ai-coach-qa');
    if (!root) return;
    root.replaceChildren();

    const head = node('div', undefined, 'ai-qa-head');
    const titleWrap = node('div');
    const h2 = node('h2', '아브실골 AI 코치');
    h2.id = 'ai-coach-heading';
    titleWrap.append(h2, node('p', 'KR 97,000경기 티어표, 포지션 공략, 현재 경기 데이터를 근거로 질문에 답합니다.', 'muted'));
    const statusWrap = node('div', undefined, 'ai-qa-status-wrap');
    const pill = node('span', '연결 확인 중…', 'ai-mode-badge');
    pill.id = 'ai-coach-status-pill';
    const recheck = node('button', '연결 다시 확인', 'text-button');
    recheck.type = 'button';
    recheck.addEventListener('click', async () => {
      recheck.disabled = true;
      await checkStatus();
      recheck.disabled = false;
    });
    statusWrap.append(pill, recheck);
    head.append(titleWrap, statusWrap);
    root.append(head);

    const chips = node('div', undefined, 'ai-qa-chips');
    const presets = [
      '실버 정글에서 익히기 쉬운 1티어 추천해줘',
      '이즈리얼 대신 쓸 만한 안정적인 원딜 알려줘',
      '브라이어 정글 운영 핵심과 주의할 실수는?',
      '서포터로 오브젝트 시야는 언제 잡아야 해?',
    ];
    const form = node('form', undefined, 'ai-qa-form');
    const input = node('input');
    input.id = 'ai-qa-input';
    input.type = 'text';
    input.minLength = 2;
    input.maxLength = 300;
    input.required = true;
    input.placeholder = '예: 실버 탑에서 말파이트 말고 쉬운 1티어 뭐 있어?';
    const submit = node('button', '질문하기', 'primary');
    submit.type = 'submit';
    form.append(input, submit);

    const answerBox = node('div', undefined, 'ai-qa-answer');
    answerBox.setAttribute('aria-live', 'polite');
    answerBox.hidden = true;

    async function ask(questionText) {
      const q = String(questionText || '').trim();
      if (q.length < 2) return;
      submit.disabled = true;
      answerBox.hidden = false;
      answerBox.replaceChildren(node('p', '우리 DB 근거를 바탕으로 답변을 정리하고 있습니다…', 'muted'));
      try {
        const res = await api('/api/ai/ask', {
          question: q,
          champion_id: typeof selectedChampion === 'string' && selectedChampion ? selectedChampion : null,
          role: null,
          match_context: activeMatchPayload,
        });
        answerBox.replaceChildren();
        const top = node('div', undefined, 'ai-qa-answer-head');
        top.append(node('strong', q), modeBadge(res));
        answerBox.append(top);
        String(res.answer || '')
          .split('\n')
          .filter(Boolean)
          .forEach(line => answerBox.append(node('p', line)));
        if (res.action_tip) {
          const bar = node('div', undefined, 'ai-brief-action');
          const txt = node('p');
          txt.append(node('strong', '바로 적용할 팁 '), document.createTextNode(res.action_tip));
          const saveBtn = node('button', '+ 습관 담기', 'secondary-btn');
          saveBtn.type = 'button';
          saveBtn.addEventListener('click', () => saveHabitWithToast(res.action_tip));
          bar.append(txt, saveBtn);
          answerBox.append(bar);
        }
        if (Array.isArray(res.sources) && res.sources.length) {
          const srcRow = node('div', undefined, 'ai-fact-chips');
          res.sources.forEach(s => srcRow.append(node('span', `근거 · ${s}`, 'ai-fact-chip')));
          answerBox.append(srcRow);
        }
      } catch (err) {
        answerBox.replaceChildren(node('p', err.message || '답변을 불러오지 못했습니다.', 'error-text'));
      } finally {
        submit.disabled = false;
      }
    }

    presets.forEach(text => {
      const btn = node('button', text, 'ai-qa-chip');
      btn.type = 'button';
      btn.addEventListener('click', () => { input.value = text; ask(text); });
      chips.append(btn);
    });
    matchChipBtn = node('button', '방금 연 경기 핵심 문제 정리', 'ai-qa-chip is-match');
    matchChipBtn.type = 'button';
    matchChipBtn.hidden = true;
    matchChipBtn.addEventListener('click', () => {
      const q = `방금 연 ${activeMatchPayload?.champion_name || '이'} 판 핵심 문제와 다음 판 행동 알려줘`;
      input.value = q;
      ask(q);
    });
    chips.append(matchChipBtn);

    form.addEventListener('submit', event => {
      event.preventDefault();
      ask(input.value);
    });

    const setup = node('details', undefined, 'ai-qa-setup');
    setup.id = 'ai-coach-setup-hint';
    setup.append(
      node('summary', '내 컴퓨터 로컬 AI(Ollama) 연결 방법'),
      node('p', '외부 API 비용 없이 내 PC에서만 로컬 LLM으로 심화 코칭을 받으려면 터미널에서 아래 두 줄만 실행한 뒤 [연결 다시 확인]을 누르세요.', 'muted'),
      node('code', 'ollama serve  &&  ollama pull qwen3:4b'),
    );

    root.append(chips, form, answerBox, setup);
    checkStatus();
  }

  window.AICoach = { checkStatus, mountMatchBrief, updateMatchBriefTimeline, mountClimbPlan, initCoachQA };
  initCoachQA();
})();
