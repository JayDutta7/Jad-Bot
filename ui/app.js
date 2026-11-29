/**
 * J.A.D. AI MORNING ASSISTANT & WAKE-UP AGENT - CLIENT LOGIC
 * Hardened for reliable state synchronization, API auth, deduplicated requests,
 * honest offline telemetry, and Web Speech API resilience.
 */

// ==============================================================================
// 1. STATE, AUTH TOKEN & HTTP CLIENT
// ==============================================================================

function getApiToken() {
  const meta = document.querySelector('meta[name="jad-api-token"]');
  return meta ? (meta.getAttribute('content') || '').trim() : '';
}

const STATE = {
  agentState: 'idle', // 'idle' | 'ringing' | 'listening' | 'thinking' | 'speaking'
  isRinging: false,
  sleepLockActive: true,
  backendOnline: true,
  platform: 'Desktop',
  userTitle: 'Boss',
  browserAudioActive: false,
  isListeningMic: false,
  pendingAction: false,
  serverGreeting: null,
  serverTimeOfDay: null,
  inFlight: new Set(),
};

let stateResetTimer = null;

function scheduleIdleReset(delayMs) {
  if (stateResetTimer) {
    clearTimeout(stateResetTimer);
    stateResetTimer = null;
  }
  stateResetTimer = setTimeout(() => {
    stateResetTimer = null;
    if (STATE.agentState === 'speaking' && !STATE.isRinging && !isAwaitingCommand) {
      setAgentState('idle');
    }
  }, delayMs);
}

function clearIdleReset() {
  if (stateResetTimer) {
    clearTimeout(stateResetTimer);
    stateResetTimer = null;
  }
}

async function apiFetch(url, options = {}, dedupeKey = null) {
  if (dedupeKey && STATE.inFlight.has(dedupeKey)) {
    const err = new Error('Request already in progress');
    err.code = 'IN_FLIGHT';
    throw err;
  }
  if (dedupeKey) STATE.inFlight.add(dedupeKey);

  const controller = new AbortController();
  const timeoutMs = options.timeoutMs || 15000;
  const timerId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const headers = Object.assign({}, options.headers || {});
    const token = getApiToken();
    if (token) {
      headers['X-JAD-Token'] = token;
    }
    if (options.body && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json';
    }

    const res = await fetch(url, {
      method: options.method || 'GET',
      headers,
      body: options.body,
      signal: controller.signal,
    });

    let payload = null;
    const ct = (res.headers.get('content-type') || '').toLowerCase();
    if (ct.includes('application/json')) {
      try {
        payload = await res.json();
      } catch (_) {
        payload = null;
      }
    }

    if (!res.ok) {
      const msg = (payload && payload.error) ? payload.error : `HTTP ${res.status}`;
      const error = new Error(msg);
      error.status = res.status;
      error.payload = payload;
      throw error;
    }

    STATE.backendOnline = true;
    return payload || {};
  } catch (err) {
    if (err && err.name === 'AbortError') {
      const timeoutErr = new Error('Request timed out');
      timeoutErr.status = 408;
      throw timeoutErr;
    }
    if (!err.status) {
      STATE.backendOnline = false;
    }
    throw err;
  } finally {
    clearTimeout(timerId);
    if (dedupeKey) STATE.inFlight.delete(dedupeKey);
  }
}

// --------------- Theme Manager ---------------
const ThemeManager = {
  _current: 'night',
  _autoEnabled: true,

  init() {
    try {
      const saved = localStorage.getItem('jad_theme');
      if (saved === 'day' || saved === 'night') {
        this._current = saved;
        this._autoEnabled = false;
        this.apply(saved);
      } else {
        this.applyAutoTheme();
      }
    } catch (e) {
      this.applyAutoTheme();
    }

    setInterval(() => {
      if (this._autoEnabled) this.applyAutoTheme();
    }, 60000);

    const btn = document.getElementById('themeToggleBtn');
    if (btn) {
      btn.addEventListener('click', () => this.toggle());
    }
  },

  getAutoTheme() {
    const hour = new Date().getHours();
    return (hour >= 5 && hour < 19) ? 'day' : 'night';
  },

  applyAutoTheme() {
    if (!this._autoEnabled) return;
    this.apply(this.getAutoTheme());
  },

  toggle() {
    const next = this._current === 'night' ? 'day' : 'night';
    this._autoEnabled = false;
    this.apply(next);
    try {
      localStorage.setItem('jad_theme', next);
    } catch (e) {}
  },

  apply(theme) {
    this._current = theme;
    document.documentElement.setAttribute('data-theme', theme);
    document.body.setAttribute('data-theme', theme);
    document.documentElement.style.colorScheme = theme === 'day' ? 'light' : 'dark';

    const icon = document.getElementById('themeToggleIcon');
    const label = document.getElementById('themeLabel');
    if (icon) icon.textContent = theme === 'day' ? '☀️' : '🌙';
    if (label) label.textContent = theme === 'day' ? '☀️ Day' : '🌙 Night';

    if (window.__updateParticleTheme) window.__updateParticleTheme(theme);
  },

  get current() { return this._current; },
};

function getTimeOfDay() {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 12) return 'morning';
  if (hour === 12) return 'noon';
  if (hour >= 13 && hour < 17) return 'afternoon';
  if (hour >= 17 && hour < 19) return 'evening';
  return 'night';
}

function getTimeOfDayGreeting() {
  const tod = getTimeOfDay();
  if (tod === 'morning') return 'Good morning';
  if (tod === 'noon') return 'Good noon';
  if (tod === 'afternoon') return 'Good afternoon';
  if (tod === 'evening') return 'Good evening';
  return 'Good night';
}

function getActiveGreeting() {
  return STATE.serverGreeting || getTimeOfDayGreeting();
}

function getActiveTimeOfDay() {
  return STATE.serverTimeOfDay || getTimeOfDay();
}

// DOM Elements
const DOM = {
  liveClock: document.getElementById('liveClock'),
  wakeLockBtn: document.getElementById('wakeLockBtn'),
  wakeLockText: document.getElementById('wakeLockText'),
  wakeLockDot: document.getElementById('wakeLockDot'),
  hologramStage: document.getElementById('hologramStage'),
  orbCore: document.getElementById('orbCore'),
  agentStateBadge: document.getElementById('agentStateBadge'),
  agentStateLabel: document.getElementById('agentStateLabel'),

  btnSimulateRoutine: document.getElementById('btnSimulateRoutine'),
  btnTestAlarm: document.getElementById('btnTestAlarm'),
  btnStopAlarm: document.getElementById('btnStopAlarm'),
  btnFetchNews: document.getElementById('btnFetchNews'),
  btnVoiceMic: document.getElementById('btnVoiceMic'),
  micIcon: document.getElementById('micIcon'),
  micLabel: document.getElementById('micLabel'),
  chatMessages: document.getElementById('chatMessages'),
  chatForm: document.getElementById('chatForm'),
  chatInput: document.getElementById('chatInput'),
  chatMicBtn: document.getElementById('chatMicBtn'),
  sendBtn: document.getElementById('sendBtn'),
  newsList: document.getElementById('newsList'),
  btnRefreshNews: document.getElementById('btnRefreshNews'),
  footerSpokenStatus: document.getElementById('footerSpokenStatus'),
  browserAlarmAudio: document.getElementById('browserAlarmAudio'),
  visualizerCanvas: document.getElementById('visualizerCanvas'),
  ambientCanvas: document.getElementById('ambientCanvas'),
  weatherPill: document.getElementById('weatherPill'),
  weatherIcon: document.getElementById('weatherIcon'),
  weatherTemp: document.getElementById('weatherTemp'),
  btnWeather: document.getElementById('btnWeather'),
  locationBadge: document.getElementById('locationBadge'),
  locationText: document.getElementById('locationText'),
  locationBanner: document.getElementById('locationBanner'),
  locationForm: document.getElementById('locationForm'),
  locationInput: document.getElementById('locationInput'),
  btnCloseBanner: document.getElementById('btnCloseBanner'),
  themeToggleBtn: document.getElementById('themeToggleBtn'),
  themeToggleIcon: document.getElementById('themeToggleIcon'),
  themeLabel: document.getElementById('themeLabel'),
};

// ==============================================================================
// 2. AMBIENT PARTICLE FIELD CANVAS
// ==============================================================================
(function initAmbientCanvas() {
  const canvas = DOM.ambientCanvas;
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  let width = (canvas.width = window.innerWidth);
  let height = (canvas.height = window.innerHeight);

  window.addEventListener('resize', () => {
    width = canvas.width = window.innerWidth;
    height = canvas.height = window.innerHeight;
  });

  const particles = [];
  const count = Math.min(90, Math.floor(width / 18));

  let pColor1 = '0, 242, 254';
  let pColor2 = '121, 40, 202';
  let lineAlpha = 0.12;

  window.__updateParticleTheme = function(theme) {
    if (theme === 'day') {
      pColor1 = '59, 130, 246';
      pColor2 = '245, 158, 11';
      lineAlpha = 0.06;
    } else {
      pColor1 = '0, 242, 254';
      pColor2 = '121, 40, 202';
      lineAlpha = 0.12;
    }
    particles.forEach(p => {
      p.color = Math.random() > 0.5 ? pColor1 : pColor2;
    });
  };

  for (let i = 0; i < count; i++) {
    particles.push({
      x: Math.random() * width,
      y: Math.random() * height,
      vx: (Math.random() - 0.5) * 0.35,
      vy: (Math.random() - 0.5) * 0.35,
      size: Math.random() * 2.2 + 0.8,
      alpha: Math.random() * 0.55 + 0.15,
      color: Math.random() > 0.5 ? pColor1 : pColor2,
      twinkleSpeed: Math.random() * 0.02 + 0.005,
      twinklePhase: Math.random() * Math.PI * 2,
    });
  }

  let time = 0;
  function render() {
    if (!document.hidden) {
      time += 1;
      ctx.clearRect(0, 0, width, height);

      for (let i = 0; i < particles.length; i++) {
        for (let j = i + 1; j < particles.length; j++) {
          const dx = particles[i].x - particles[j].x;
          const dy = particles[i].y - particles[j].y;
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < 120) {
            ctx.beginPath();
            ctx.strokeStyle = `rgba(${pColor1}, ${(1 - dist / 120) * lineAlpha})`;
            ctx.lineWidth = 0.5;
            ctx.moveTo(particles[i].x, particles[i].y);
            ctx.lineTo(particles[j].x, particles[j].y);
            ctx.stroke();
          }
        }
      }

      for (const p of particles) {
        p.x += p.vx;
        p.y += p.vy;
        if (p.x < 0) p.x = width;
        if (p.x > width) p.x = 0;
        if (p.y < 0) p.y = height;
        if (p.y > height) p.y = 0;

        const twinkle = 0.5 + 0.5 * Math.sin(time * p.twinkleSpeed + p.twinklePhase);
        const alpha = p.alpha * twinkle;

        ctx.beginPath();
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(${p.color}, ${alpha})`;
        ctx.fill();

        if (p.size > 1.5) {
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.size * 2.5, 0, Math.PI * 2);
          ctx.fillStyle = `rgba(${p.color}, ${alpha * 0.12})`;
          ctx.fill();
        }
      }
    }
    requestAnimationFrame(render);
  }
  render();

  window.__updateParticleTheme(ThemeManager.getAutoTheme());
})();

// ==============================================================================
// 3. RADIAL AUDIO WAVEFORM VISUALIZER
// ==============================================================================
(function initRadialVisualizer() {
  const canvas = DOM.visualizerCanvas;
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const cx = canvas.width / 2;
  const cy = canvas.height / 2;
  let angleOffset = 0;

  function getThemeColor(alpha) {
    if (ThemeManager.current === 'day') {
      return {
        idle: `rgba(59, 130, 246, ${alpha})`,
        ringing: `rgba(239, 68, 68, ${alpha})`,
        speaking: `rgba(99, 102, 241, ${alpha})`,
        listening: `rgba(16, 185, 129, ${alpha})`,
        thinking: `rgba(168, 85, 247, ${alpha})`,
      };
    }
    return {
      idle: `rgba(0, 242, 254, ${alpha})`,
      ringing: `rgba(255, 42, 95, ${alpha})`,
      speaking: `rgba(79, 172, 254, ${alpha})`,
      listening: `rgba(0, 245, 160, ${alpha})`,
      thinking: `rgba(155, 81, 224, ${alpha})`,
    };
  }

  function draw() {
    if (!document.hidden) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      angleOffset += 0.02;

      const baseRadius = 115;
      const numPoints = 64;
      let amplitude = 4;
      const colors = getThemeColor(1);
      let waveColor = colors.idle;

      if (STATE.agentState === 'ringing') {
        amplitude = 24 + Math.sin(angleOffset * 5) * 8;
        waveColor = colors.ringing;
      } else if (STATE.agentState === 'speaking') {
        amplitude = 16 + Math.sin(angleOffset * 4) * 6;
        waveColor = colors.speaking;
      } else if (STATE.agentState === 'listening') {
        amplitude = 14 + Math.sin(angleOffset * 3) * 5;
        waveColor = colors.listening;
      } else if (STATE.agentState === 'thinking') {
        amplitude = 8;
        waveColor = colors.thinking;
      }

      ctx.beginPath();
      for (let i = 0; i <= numPoints; i++) {
        const angle = (i / numPoints) * Math.PI * 2;
        const wave = Math.sin(angle * 8 + angleOffset) * Math.cos(angle * 4 - angleOffset);
        const r = baseRadius + wave * amplitude;
        const x = cx + Math.cos(angle) * r;
        const y = cy + Math.sin(angle) * r;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.strokeStyle = waveColor.replace(/[\d.]+\)$/, '0.6)');
      ctx.lineWidth = 1.8;
      ctx.shadowBlur = 18;
      ctx.shadowColor = waveColor.replace(/[\d.]+\)$/, '0.7)');
      ctx.stroke();

      ctx.beginPath();
      for (let i = 0; i <= numPoints; i++) {
        const angle = (i / numPoints) * Math.PI * 2;
        const wave = Math.cos(angle * 6 - angleOffset * 1.5);
        const r = baseRadius - 15 + wave * (amplitude * 0.6);
        const x = cx + Math.cos(angle) * r;
        const y = cy + Math.sin(angle) * r;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.strokeStyle = waveColor.replace(/[\d.]+\)$/, '0.3)');
      ctx.lineWidth = 1.2;
      ctx.stroke();
      ctx.shadowBlur = 0;
    }
    requestAnimationFrame(draw);
  }
  draw();
})();

// ==============================================================================
// 3.5 MOUSE PARALLAX FOR HOLOGRAPHIC ORB
// ==============================================================================
(function initOrbParallax() {
  const orbCore = DOM.orbCore;
  if (!orbCore) return;

  let targetX = 0, targetY = 0;
  let currentX = 0, currentY = 0;

  document.addEventListener('mousemove', (e) => {
    const cx = window.innerWidth / 2;
    const cy = window.innerHeight / 2;
    targetX = ((e.clientX - cx) / cx) * 12;
    targetY = ((e.clientY - cy) / cy) * 12;
  });

  function animate() {
    if (!document.hidden) {
      currentX += (targetX - currentX) * 0.06;
      currentY += (targetY - currentY) * 0.06;
      orbCore.style.transform = `rotateY(${currentX}deg) rotateX(${-currentY}deg)`;
    }
    requestAnimationFrame(animate);
  }
  animate();
})();

// ==============================================================================
// 4. AGENT STATE MANAGER & SHARED AUDIO CONTEXT
// ==============================================================================
function setAgentState(newState) {
  STATE.agentState = newState;

  if (DOM.hologramStage) DOM.hologramStage.className = 'hologram-stage state-' + newState;
  if (DOM.agentStateBadge) DOM.agentStateBadge.className = 'agent-state-badge state-' + newState;

  if (newState === 'ringing') {
    if (DOM.agentStateLabel) {
      DOM.agentStateLabel.textContent = `🚨 ALARM ACTIVE • WAKE UP BOSS! (Say "${getActiveGreeting()}")`;
    }
    if (DOM.btnStopAlarm) DOM.btnStopAlarm.classList.remove('hidden');
    if (DOM.footerSpokenStatus) DOM.footerSpokenStatus.textContent = '*** ALARM RINGING! WAKE UP! ***';
    playBrowserAlarmTone();
  } else {
    if (DOM.btnStopAlarm) DOM.btnStopAlarm.classList.add('hidden');
    stopBrowserAlarmTone();

    if (newState === 'listening') {
      if (DOM.agentStateLabel) DOM.agentStateLabel.textContent = '🎙️ LISTENING TO BOSS...';
      if (DOM.footerSpokenStatus) DOM.footerSpokenStatus.textContent = 'Listening to voice command...';
    } else if (newState === 'speaking') {
      const tod = getActiveTimeOfDay();
      if (DOM.agentStateLabel) DOM.agentStateLabel.textContent = `🗣️ DELIVERING ${tod.toUpperCase()} BRIEFING`;
      if (DOM.footerSpokenStatus) DOM.footerSpokenStatus.textContent = `Speaking ${tod} update`;
    } else if (newState === 'thinking') {
      if (DOM.agentStateLabel) DOM.agentStateLabel.textContent = '🧠 PROCESSING NEURAL BRIEFING...';
      if (DOM.footerSpokenStatus) DOM.footerSpokenStatus.textContent = 'Processing request...';
    } else {
      if (DOM.agentStateLabel) DOM.agentStateLabel.textContent = 'STANDBY • MONITORING ROUTINES';
      if (DOM.footerSpokenStatus) {
        DOM.footerSpokenStatus.textContent = STATE.backendOnline
          ? `AI Standby • Ready to assist ${STATE.userTitle}`
          : 'Backend Offline • Local UI Standby';
      }
    }
  }
}

let sharedAudioCtx = null;

function getSharedAudioContext() {
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return null;
  if (!sharedAudioCtx || sharedAudioCtx.state === 'closed') {
    sharedAudioCtx = new AudioCtx();
  }
  if (sharedAudioCtx.state === 'suspended') {
    sharedAudioCtx.resume().catch(() => {});
  }
  return sharedAudioCtx;
}

function playBrowserAlarmTone() {
  try {
    getSharedAudioContext();
    if (DOM.browserAlarmAudio) {
      DOM.browserAlarmAudio.currentTime = 0;
      DOM.browserAlarmAudio.play().catch(() => {});
    }
  } catch (e) {}
}

function stopBrowserAlarmTone() {
  try {
    if (DOM.browserAlarmAudio) {
      DOM.browserAlarmAudio.pause();
      DOM.browserAlarmAudio.currentTime = 0;
    }
  } catch (e) {}
}

// ==============================================================================
// 5. LIVE CLOCK ENGINE (GMT+5:30)
// ==============================================================================
function updateLiveClock() {
  if (!DOM.liveClock) return;
  const now = new Date();
  const options = {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: true,
  };
  const parts = new Intl.DateTimeFormat('en-GB', options).formatToParts(now);
  const partMap = {};
  parts.forEach(p => partMap[p.type] = p.value);
  const dayPeriod = (partMap.dayPeriod || '').toUpperCase();
  DOM.liveClock.textContent =
    `${partMap.day}/${partMap.month}/${partMap.year} ${partMap.hour}:${partMap.minute}:${partMap.second} ${dayPeriod}`.trim();
}

setInterval(updateLiveClock, 1000);
updateLiveClock();

// ==============================================================================
// 6. BACKEND REST API SYNCHRONIZATION
// ==============================================================================
async function fetchStatus() {
  try {
    const data = await apiFetch('/api/status', { timeoutMs: 3000 });
    if (data.user_title) STATE.userTitle = data.user_title;
    if (data.greeting) STATE.serverGreeting = data.greeting;
    if (data.time_of_day) STATE.serverTimeOfDay = data.time_of_day;

    if (data.location && DOM.locationText) {
      const loc = data.location;
      const place = loc.place || 'Local Area';
      const lat = loc.latitude != null ? Number(loc.latitude).toFixed(2) : null;
      const lon = loc.longitude != null ? Number(loc.longitude).toFixed(2) : null;
      const coordsText = (lat !== null && lon !== null) ? ` (${lat}, ${lon})` : '';
      DOM.locationText.textContent = `${place}${coordsText}`;
    }

    STATE.sleepLockActive = !!data.sleep_prevention_active;
    updateSleepLockUI();

    STATE.isRinging = !!data.is_ringing;
    if (STATE.isRinging && STATE.agentState !== 'ringing') {
      setAgentState('ringing');
    } else if (!STATE.isRinging && STATE.agentState === 'ringing') {
      setAgentState('idle');
    } else if (!STATE.pendingAction && !isAwaitingCommand && !stateResetTimer && data.agent_state && STATE.agentState !== 'ringing') {
      if (data.agent_state !== STATE.agentState) {
        setAgentState(data.agent_state);
      }
    }
  } catch (err) {
    STATE.backendOnline = false;
    if (STATE.agentState === 'idle' && DOM.footerSpokenStatus) {
      DOM.footerSpokenStatus.textContent = 'Backend Offline • Local UI Standby';
    }
  }
}

function updateSleepLockUI() {
  if (!DOM.wakeLockBtn || !DOM.wakeLockText) return;
  if (STATE.sleepLockActive) {
    DOM.wakeLockBtn.classList.remove('inactive');
    DOM.wakeLockText.textContent = 'Sleep Lock: Active';
  } else {
    DOM.wakeLockBtn.classList.add('inactive');
    DOM.wakeLockText.textContent = 'Sleep Lock: Off';
  }
}

setInterval(fetchStatus, 2500);
fetchStatus();

// ==============================================================================
// 7. ACTION BUTTON HANDLERS
// ==============================================================================
if (DOM.btnSimulateRoutine) {
  DOM.btnSimulateRoutine.addEventListener('click', async () => {
    try {
      await apiFetch('/api/trigger-routine', { method: 'POST' }, 'trigger-routine');
      setAgentState('ringing');
      const greeting = getActiveGreeting();
      appendChatMessage('bot', `⏰ Routine Triggered! Wake up ${STATE.userTitle}! Say '${greeting}' to dismiss.`);
    } catch (e) {
      if (e.code !== 'IN_FLIGHT') {
        appendChatMessage('bot', `Could not trigger routine: ${e.message}`);
      }
    }
  });
}

if (DOM.btnTestAlarm) {
  DOM.btnTestAlarm.addEventListener('click', async () => {
    try {
      await apiFetch('/api/test-alarm', { method: 'POST' }, 'test-alarm');
      setAgentState('ringing');
      appendChatMessage('bot', '🔔 Testing alarm sound for 5 seconds...');
      setTimeout(() => {
        if (STATE.agentState === 'ringing' && !STATE.isRinging) setAgentState('idle');
      }, 5500);
    } catch (e) {
      if (e.code !== 'IN_FLIGHT') {
        appendChatMessage('bot', `Alarm test failed: ${e.message}`);
      }
    }
  });
}

if (DOM.btnStopAlarm) {
  DOM.btnStopAlarm.addEventListener('click', async () => {
    const greeting = getActiveGreeting();
    appendChatMessage('user', 'Dismiss Alarm');
    clearIdleReset();
    try {
      await apiFetch('/api/stop-alarm', { method: 'POST' }, 'stop-alarm');
      const ack = `${greeting} ${STATE.userTitle}, alarm turned off. How can I assist you?`;
      appendChatMessage('bot', ack);
      setAgentState('speaking');
      speakBrowserSpeech(ack);
      setTimeout(() => {
        startAwaitingCommand(15);
      }, 2200);
    } catch (e) {
      stopBrowserAlarmTone();
      setAgentState('idle');
      if (e.code !== 'IN_FLIGHT') {
        appendChatMessage('bot', `Alarm silenced locally (backend notice: ${e.message}).`);
      }
    }
  });
}

if (DOM.btnFetchNews) {
  DOM.btnFetchNews.addEventListener('click', async () => {
    if (STATE.inFlight.has('fetch-news')) return;
    clearIdleReset();
    STATE.pendingAction = true;
    setAgentState('thinking');
    const tod = getActiveTimeOfDay();
    appendChatMessage('user', `Read the latest ${tod} news`);
    appendChatMessage('bot', `Fetching the latest verified English news for you, ${STATE.userTitle}...`);
    try {
      const data = await apiFetch('/api/chat', {
        method: 'POST',
        body: JSON.stringify({ message: 'latest news' }),
      }, 'fetch-news');
      setAgentState('speaking');
      appendChatMessage('bot', data.reply || 'News update complete.');
      scheduleIdleReset(6000);
    } catch (e) {
      setAgentState('idle');
      appendChatMessage('bot', `Could not fetch live news right now (${e.message}).`);
    } finally {
      STATE.pendingAction = false;
    }
  });
}

if (DOM.btnWeather) {
  DOM.btnWeather.addEventListener('click', async () => {
    if (STATE.inFlight.has('fetch-weather')) return;
    clearIdleReset();
    STATE.pendingAction = true;
    setAgentState('thinking');
    appendChatMessage('user', "What's today's weather?");
    appendChatMessage('bot', `Checking meteorological telemetry for you, ${STATE.userTitle}...`);
    try {
      const data = await apiFetch('/api/weather', {}, 'fetch-weather');
      const speech = data.spoken_text || data.speech || 'Weather telemetry is currently unavailable.';
      setAgentState('speaking');
      appendChatMessage('bot', `⛅ ${speech}`);
      apiFetch('/api/speak', {
        method: 'POST',
        body: JSON.stringify({ text: speech }),
      }).catch(() => {});
      scheduleIdleReset(6500);
    } catch (e) {
      setAgentState('idle');
      appendChatMessage('bot', `Could not retrieve weather telemetry (${e.message}).`);
    } finally {
      STATE.pendingAction = false;
    }
  });
}

if (DOM.wakeLockBtn) {
  DOM.wakeLockBtn.addEventListener('click', async () => {
    try {
      const data = await apiFetch('/api/toggle-sleep', { method: 'POST' }, 'toggle-sleep');
      STATE.sleepLockActive = !!data.sleep_prevention_active;
      updateSleepLockUI();
    } catch (e) {
      if (e.code !== 'IN_FLIGHT') {
        appendChatMessage('bot', `Sleep lock toggle failed: ${e.message}`);
      }
    }
  });
}

window.addEventListener('keydown', (e) => {
  if ((e.code === 'Space' || e.code === 'Enter') && STATE.agentState === 'ringing') {
    if (document.activeElement !== DOM.chatInput && DOM.btnStopAlarm) {
      e.preventDefault();
      DOM.btnStopAlarm.click();
    }
  }
});

// ==============================================================================
// 8. CHAT TRANSCRIPT & SPEECH INPUT
// ==============================================================================
function appendChatMessage(sender, text) {
  if (!DOM.chatMessages) return;
  const isBot = sender === 'bot';
  const bubble = document.createElement('div');
  bubble.className = `chat-bubble ${isBot ? 'bot-bubble' : 'user-bubble'}`;

  const avatar = document.createElement('div');
  avatar.className = 'bubble-avatar';
  avatar.textContent = isBot ? '🤖' : '👤';

  const content = document.createElement('div');
  content.className = 'bubble-content';

  const author = document.createElement('div');
  author.className = 'bubble-author';
  author.textContent = isBot ? 'J.A.D. AI Assistant' : STATE.userTitle;

  const textDiv = document.createElement('div');
  textDiv.className = 'bubble-text';
  textDiv.textContent = text;

  content.appendChild(author);
  content.appendChild(textDiv);
  bubble.appendChild(avatar);
  bubble.appendChild(content);

  DOM.chatMessages.appendChild(bubble);
  DOM.chatMessages.scrollTop = DOM.chatMessages.scrollHeight;
}

if (DOM.chatForm) {
  DOM.chatForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!DOM.chatInput) return;
    const text = DOM.chatInput.value.trim();
    if (!text || STATE.inFlight.has('chat-submit')) return;

    cancelAwaitingCommand();
    clearIdleReset();

    DOM.chatInput.value = '';
    appendChatMessage('user', text);
    STATE.pendingAction = true;
    setAgentState('thinking');
    showTypingIndicator();

    try {
      const data = await apiFetch('/api/chat', {
        method: 'POST',
        body: JSON.stringify({ message: text }),
      }, 'chat-submit');
      removeTypingIndicator();

      if (data.reply) {
        appendChatMessage('bot', data.reply);
        setAgentState('speaking');

        const isWakeReply = (
          data.is_wake ||
          data.await_command_seconds > 0 ||
          data.reply.toLowerCase().includes('i am awake') ||
          data.reply.toLowerCase().includes('how may i help you') ||
          data.reply.toLowerCase().includes('how can i help you')
        );

        const words = data.reply.split(' ').length;
        if (isWakeReply) {
          const readDuration = Math.max(2000, Math.min(words * 240, 6000));
          setTimeout(() => {
            startAwaitingCommand(15);
          }, readDuration);
        } else {
          const readDuration = Math.max(3000, Math.min(words * 260, 15000));
          scheduleIdleReset(readDuration);
        }
      } else {
        setAgentState('idle');
      }
    } catch (err) {
      removeTypingIndicator();
      setAgentState('idle');
      appendChatMessage('bot', `Unable to process command (${err.message || 'server unreachable'}).`);
    } finally {
      STATE.pendingAction = false;
    }
  });
}

// ==============================================================================
// 8.5 VOICE COMMAND & 15-SECOND AWAITING ENGINE
// ==============================================================================
let speechRecognizer = null;
const SpeechRecognitionAPI = window.SpeechRecognition || window.webkitSpeechRecognition;
let speechRecognitionBlocked = false;

let awaitCommandInterval = null;
let awaitCommandTimer = null;
let awaitCommandCountdown = 0;
let isAwaitingCommand = false;

function speakBrowserSpeech(text) {
  try {
    if ('speechSynthesis' in window) {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.rate = 1.0;
      u.pitch = 1.0;
      window.speechSynthesis.speak(u);
    }
  } catch (e) {}
}

function startAwaitingCommand(seconds = 15) {
  cancelAwaitingCommand();

  isAwaitingCommand = true;
  awaitCommandCountdown = seconds;

  stopWakeWordListening();
  startListening();
  setAgentState('listening');

  if (DOM.agentStateBadge) DOM.agentStateBadge.classList.add('awaiting-command');
  if (DOM.agentStateLabel) {
    DOM.agentStateLabel.textContent = `🎙️ AWAITING BOSS COMMAND (${awaitCommandCountdown}s)...`;
  }
  if (DOM.footerSpokenStatus) {
    DOM.footerSpokenStatus.textContent = `Waiting for command... (${awaitCommandCountdown}s before standby)`;
  }
  if (DOM.chatInput) {
    DOM.chatInput.placeholder = `Listening... Speak or type your command (${awaitCommandCountdown}s)`;
    DOM.chatInput.focus();
  }

  awaitCommandInterval = setInterval(() => {
    awaitCommandCountdown--;
    if (awaitCommandCountdown > 0) {
      if (DOM.agentStateLabel && STATE.agentState === 'listening') {
        DOM.agentStateLabel.textContent = `🎙️ AWAITING BOSS COMMAND (${awaitCommandCountdown}s)...`;
      }
      if (DOM.footerSpokenStatus && STATE.agentState === 'listening') {
        DOM.footerSpokenStatus.textContent = `Waiting for command... (${awaitCommandCountdown}s before standby)`;
      }
      if (DOM.chatInput) {
        DOM.chatInput.placeholder = `Listening... Speak or type your command (${awaitCommandCountdown}s)`;
      }
    } else {
      cancelAwaitingCommand();
      handleStandbyTimeout();
    }
  }, 1000);
}

function cancelAwaitingCommand() {
  if (awaitCommandInterval) {
    clearInterval(awaitCommandInterval);
    awaitCommandInterval = null;
  }
  if (awaitCommandTimer) {
    clearTimeout(awaitCommandTimer);
    awaitCommandTimer = null;
  }
  isAwaitingCommand = false;
  awaitCommandCountdown = 0;
  if (DOM.agentStateBadge) DOM.agentStateBadge.classList.remove('awaiting-command');
  if (DOM.chatInput) DOM.chatInput.placeholder = `Type or speak a message for ${STATE.userTitle}...`;
}

async function handleStandbyTimeout() {
  stopListening();

  const standbyMsg = `No command received. Going to standby now, ${STATE.userTitle}.`;
  appendChatMessage('bot', standbyMsg);
  setAgentState('speaking');

  if (DOM.agentStateLabel) DOM.agentStateLabel.textContent = '🗣️ NOTIFYING STANDBY TRANSITION...';
  if (DOM.footerSpokenStatus) DOM.footerSpokenStatus.textContent = `Announcing standby to ${STATE.userTitle}...`;

  speakBrowserSpeech(standbyMsg);
  apiFetch('/api/standby', { method: 'POST' }).catch(() => {});

  setTimeout(() => {
    setAgentState('idle');
    startWakeWordListening();
  }, 2600);
}

if (SpeechRecognitionAPI) {
  speechRecognizer = new SpeechRecognitionAPI();
  speechRecognizer.continuous = false;
  speechRecognizer.interimResults = false;
  speechRecognizer.lang = 'en-US';

  speechRecognizer.onstart = () => {
    STATE.isListeningMic = true;
    if (DOM.chatMicBtn) DOM.chatMicBtn.classList.add('listening');
    if (DOM.btnVoiceMic) DOM.btnVoiceMic.classList.add('btn-primary');
    if (DOM.micLabel) DOM.micLabel.textContent = 'Listening...';
    setAgentState('listening');
  };

  speechRecognizer.onresult = (event) => {
    const transcript = event.results[0][0].transcript;
    cancelAwaitingCommand();
    if (DOM.chatInput && DOM.chatForm) {
      DOM.chatInput.value = transcript;
      DOM.chatForm.dispatchEvent(new Event('submit', { cancelable: true }));
    }
  };

  speechRecognizer.onerror = (e) => {
    STATE.isListeningMic = false;
    if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
      speechRecognitionBlocked = true;
      cancelAwaitingCommand();
      stopListening();
      appendChatMessage('bot', 'Microphone access is blocked in this browser. Please type commands or allow microphone permission.');
      return;
    }
    if (isAwaitingCommand && awaitCommandCountdown > 0 && e.error !== 'aborted') {
      setTimeout(() => {
        if (isAwaitingCommand && awaitCommandCountdown > 0 && !STATE.isListeningMic) {
          try { speechRecognizer.start(); } catch (err) {}
        }
      }, 450);
    } else {
      stopListening();
    }
  };

  speechRecognizer.onend = () => {
    STATE.isListeningMic = false;
    if (isAwaitingCommand && awaitCommandCountdown > 0 && !speechRecognitionBlocked) {
      setTimeout(() => {
        if (isAwaitingCommand && awaitCommandCountdown > 0 && !STATE.isListeningMic) {
          try { speechRecognizer.start(); } catch (e) {}
        }
      }, 250);
    } else {
      stopListening();
    }
  };
} else {
  // Disable mic affordance gracefully when Web Speech API is unsupported
  if (DOM.btnVoiceMic) {
    DOM.btnVoiceMic.title = 'Voice recognition is not supported in this browser';
  }
  if (DOM.chatMicBtn) {
    DOM.chatMicBtn.title = 'Voice recognition is not supported in this browser';
  }
}

function startListening() {
  stopWakeWordListening();
  if (!SpeechRecognitionAPI) {
    appendChatMessage('bot', 'Browser Speech Recognition is unavailable here. Please type your command below.');
    if (DOM.chatInput) DOM.chatInput.focus();
    return;
  }
  if (speechRecognitionBlocked) {
    appendChatMessage('bot', 'Microphone permission denied in browser settings.');
    if (DOM.chatInput) DOM.chatInput.focus();
    return;
  }
  if (speechRecognizer && !STATE.isListeningMic) {
    try {
      speechRecognizer.start();
    } catch (e) {}
  } else if (DOM.chatInput) {
    DOM.chatInput.focus();
  }
}

function stopListening() {
  STATE.isListeningMic = false;
  if (DOM.chatMicBtn) DOM.chatMicBtn.classList.remove('listening');
  if (DOM.btnVoiceMic) DOM.btnVoiceMic.classList.remove('btn-primary');
  if (DOM.micLabel) DOM.micLabel.textContent = 'Talk to Bot';
  if (STATE.agentState === 'listening' && !isAwaitingCommand) setAgentState('idle');
  if (!isAwaitingCommand && !speechRecognitionBlocked) {
    setTimeout(startWakeWordListening, 500);
  }
}

function toggleMicCommand() {
  if (STATE.isListeningMic || isAwaitingCommand) {
    cancelAwaitingCommand();
    if (speechRecognizer) {
      try { speechRecognizer.stop(); } catch (e) {}
    }
    stopListening();
  } else if (!SpeechRecognitionAPI) {
    appendChatMessage('bot', 'Web Speech API is not available in this browser. Please type your message.');
    if (DOM.chatInput) DOM.chatInput.focus();
  } else {
    startAwaitingCommand(15);
  }
}

if (DOM.chatMicBtn) DOM.chatMicBtn.addEventListener('click', toggleMicCommand);
if (DOM.btnVoiceMic) DOM.btnVoiceMic.addEventListener('click', toggleMicCommand);

// ==============================================================================
// 8.6 WAKE WORD VOICE ACTIVATION ("HELLO JAD" / "HEY JAD")
// ==============================================================================
let wakeWordRecognizer = null;
let isWakeWordActive = true;
let isWakeRecognizerRunning = false;
let isActivatingFromWake = false;

function playWakeActivationChime() {
  try {
    const ctx = getSharedAudioContext();
    if (!ctx) return;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(587.33, ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.12);
    gain.gain.setValueAtTime(0.18, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.35);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.35);
    osc.onended = () => {
      try {
        osc.disconnect();
        gain.disconnect();
      } catch (e) {}
    };
  } catch (e) {}
}

function activateAgentByWakeWord(heardText = '', commandAfterWake = '') {
  if (isActivatingFromWake) return;
  isActivatingFromWake = true;

  playWakeActivationChime();
  setAgentState('listening');
  if (DOM.agentStateLabel) {
    DOM.agentStateLabel.textContent = "⚡ AGENT ACTIVATED • 'HELLO JAD' HEARD";
  }

  appendChatMessage('user', heardText || 'Hello Jad');

  if (commandAfterWake && commandAfterWake.length > 2 && DOM.chatInput && DOM.chatForm) {
    DOM.chatInput.value = commandAfterWake;
    DOM.chatForm.dispatchEvent(new Event('submit', { cancelable: true }));
    setTimeout(() => { isActivatingFromWake = false; }, 2000);
  } else {
    const wakeReply = `Yes ${STATE.userTitle}, I am awake. How may I help you?`;
    appendChatMessage('bot', wakeReply);
    setAgentState('speaking');

    apiFetch('/api/speak', {
      method: 'POST',
      body: JSON.stringify({ text: wakeReply }),
    }).catch(() => {});

    speakBrowserSpeech(wakeReply);

    setTimeout(() => {
      isActivatingFromWake = false;
      startAwaitingCommand(15);
    }, 2200);
  }
}

function initWakeWordListener() {
  if (!SpeechRecognitionAPI || speechRecognitionBlocked) return;

  wakeWordRecognizer = new SpeechRecognitionAPI();
  wakeWordRecognizer.continuous = true;
  wakeWordRecognizer.interimResults = true;
  wakeWordRecognizer.lang = 'en-US';

  wakeWordRecognizer.onstart = () => {
    isWakeRecognizerRunning = true;
  };

  wakeWordRecognizer.onresult = (event) => {
    if (!isWakeWordActive || STATE.isListeningMic || isActivatingFromWake) return;

    for (let i = event.resultIndex; i < event.results.length; i++) {
      const transcript = event.results[i][0].transcript.trim().toLowerCase();
      const isWake = (
        transcript.includes('hello jad') ||
        transcript.includes('hey jad') ||
        transcript.includes('hi jad') ||
        transcript.includes('are you awake') ||
        transcript.includes('you awake') ||
        transcript.includes('wake up') ||
        /\bjad\b/i.test(transcript)
      );

      if (isWake) {
        const match = transcript.match(/(?:hello|hey|hi)?\s*(?:jad|wake up|are you awake)\s*(.*)/i);
        const followUp = match && match[1] ? match[1].trim() : '';
        stopWakeWordListening();
        activateAgentByWakeWord(transcript, followUp);
        break;
      }
    }
  };

  wakeWordRecognizer.onerror = (e) => {
    isWakeRecognizerRunning = false;
    if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
      speechRecognitionBlocked = true;
      isWakeWordActive = false;
      return;
    }
    if (isWakeWordActive && !STATE.isListeningMic && !speechRecognitionBlocked) {
      setTimeout(startWakeWordListening, 1500);
    }
  };

  wakeWordRecognizer.onend = () => {
    isWakeRecognizerRunning = false;
    if (isWakeWordActive && !STATE.isListeningMic && !isActivatingFromWake && !speechRecognitionBlocked) {
      setTimeout(startWakeWordListening, 600);
    }
  };

  startWakeWordListening();
}

function startWakeWordListening() {
  if (!wakeWordRecognizer || !isWakeWordActive || STATE.isListeningMic || isActivatingFromWake || isWakeRecognizerRunning || speechRecognitionBlocked) {
    return;
  }
  try {
    wakeWordRecognizer.start();
  } catch (e) {}
}

function stopWakeWordListening() {
  if (wakeWordRecognizer && isWakeRecognizerRunning) {
    try { wakeWordRecognizer.stop(); } catch (e) {}
  }
  isWakeRecognizerRunning = false;
}

// ==============================================================================
// 9. MORNING INTELLIGENCE NEWS FEED
// ==============================================================================
async function loadNewsHeadlines() {
  if (!DOM.newsList || STATE.inFlight.has('load-news')) return;
  DOM.newsList.innerHTML = `
    <div class="news-loading">
      <div class="loading-spinner"></div>
      <span>Fetching live Google / BBC news feeds...</span>
    </div>
  `;

  try {
    const data = await apiFetch('/api/news', {}, 'load-news');
    const headlines = data.headlines || [];

    if (headlines.length === 0) {
      DOM.newsList.innerHTML = '';
      const emptyEl = document.createElement('div');
      emptyEl.className = 'news-loading';
      emptyEl.textContent = 'Live news feeds are currently unavailable offline.';
      DOM.newsList.appendChild(emptyEl);
      return;
    }

    DOM.newsList.innerHTML = '';
    headlines.forEach((title, idx) => {
      const item = document.createElement('div');
      item.className = 'news-item';

      const meta = document.createElement('div');
      meta.className = 'news-meta';

      const tag = document.createElement('span');
      tag.className = 'news-source-tag';
      tag.textContent = `HEADLINE ${idx + 1} • VERIFIED BRIEFING`;

      const speakBtn = document.createElement('button');
      speakBtn.className = 'news-speak-btn';
      speakBtn.title = 'Read this headline aloud';
      speakBtn.textContent = '🔊 Read';

      meta.appendChild(tag);
      meta.appendChild(speakBtn);

      const titleEl = document.createElement('div');
      titleEl.className = 'news-title';
      titleEl.textContent = title;

      item.appendChild(meta);
      item.appendChild(titleEl);

      speakBtn.addEventListener('click', () => {
        clearIdleReset();
        setAgentState('speaking');
        apiFetch('/api/speak', {
          method: 'POST',
          body: JSON.stringify({ text: `Headline ${idx + 1}: ${title}` }),
        }).catch(() => {});
        scheduleIdleReset(3500);
      });

      DOM.newsList.appendChild(item);
    });
  } catch (err) {
    DOM.newsList.innerHTML = '';
    const errDiv = document.createElement('div');
    errDiv.className = 'news-loading';
    errDiv.textContent = `News feed unavailable (${err.message || 'offline'}).`;
    DOM.newsList.appendChild(errDiv);
  }
}

if (DOM.btnRefreshNews) DOM.btnRefreshNews.addEventListener('click', loadNewsHeadlines);
loadNewsHeadlines();

// ==============================================================================
// 10. WEATHER REFRESH & WELCOME GREETING
// ==============================================================================
function getWeatherEmoji(condition = '') {
  const c = String(condition).toLowerCase();
  if (c.includes('unavailable')) return '📡';
  if (c.includes('rain') || c.includes('drizzle')) return '🌧️';
  if (c.includes('thunder') || c.includes('storm')) return '⛈️';
  if (c.includes('snow') || c.includes('ice') || c.includes('sleet')) return '❄️';
  if (c.includes('cloud') || c.includes('overcast')) return '☁️';
  if (c.includes('fog') || c.includes('mist') || c.includes('haze')) return '🌫️';
  if (c.includes('sun') || c.includes('clear')) return '☀️';
  return '⛅';
}

async function loadWeather() {
  if (!DOM.weatherPill || STATE.inFlight.has('load-weather')) return;
  try {
    const data = await apiFetch('/api/weather', {}, 'load-weather');
    const dataStatus = data.data_status || (data.status === 'ok' ? 'live' : 'unavailable');
    const city = data.location || data.city || 'Local Area';

    if (dataStatus === 'unavailable' || data.temp_c == null) {
      if (DOM.weatherTemp) DOM.weatherTemp.textContent = `Unavailable (${city})`;
      if (DOM.weatherIcon) DOM.weatherIcon.textContent = '📡';
      DOM.weatherPill.title = data.spoken_text || 'Weather telemetry currently unavailable.';
      return;
    }

    const temp = `${data.temp_c}°C`;
    const cond = data.condition || 'Clear';
    const badgeSuffix = dataStatus === 'cached' ? ' [Cached]' : '';
    const updatedInfo = data.last_updated ? ` • Updated: ${data.last_updated.slice(0, 16).replace('T', ' ')}` : '';

    if (DOM.weatherTemp) {
      DOM.weatherTemp.textContent = `${temp} • ${cond} (${city})${badgeSuffix}`;
    }
    if (DOM.weatherIcon) {
      DOM.weatherIcon.textContent = getWeatherEmoji(cond);
    }
    DOM.weatherPill.title = `${data.spoken_text || data.speech || ''}${updatedInfo}`.trim();
  } catch (err) {
    if (DOM.weatherTemp) DOM.weatherTemp.textContent = 'Weather Unavailable';
    if (DOM.weatherIcon) DOM.weatherIcon.textContent = '📡';
  }
}

if (DOM.weatherPill) {
  DOM.weatherPill.addEventListener('click', () => {
    if (DOM.btnWeather) DOM.btnWeather.click();
  });
}

async function initWelcomeGreeting() {
  const greeting = getActiveGreeting();
  const initialBubble = document.getElementById('initialBotGreeting');
  if (initialBubble) {
    initialBubble.textContent = `${greeting} ${STATE.userTitle}, how may I help you?`;
  }
  try {
    await apiFetch('/api/welcome', { method: 'POST' }, 'welcome');
  } catch (err) {
    // Silent fallback when backend is offline or unauthorized
  }
}

loadWeather();
setInterval(loadWeather, 10 * 60 * 1000);
initWelcomeGreeting();

// ==============================================================================
// 11. GPS GEOLOCATION & PLACE GEOCODING
// ==============================================================================
function initGeolocation() {
  if (!navigator.geolocation) {
    onGeolocationDenied();
    return;
  }

  if (DOM.locationText) DOM.locationText.textContent = 'Acquiring GPS...';

  navigator.geolocation.getCurrentPosition(
    async (position) => {
      const lat = position.coords.latitude;
      const lon = position.coords.longitude;
      if (DOM.locationText) DOM.locationText.textContent = `GPS: ${lat.toFixed(2)}, ${lon.toFixed(2)}`;
      if (DOM.locationBanner) DOM.locationBanner.classList.add('hidden');

      try {
        const data = await apiFetch('/api/location', {
          method: 'POST',
          body: JSON.stringify({ latitude: lat, longitude: lon }),
        }, 'geo-coords');
        if (data.status === 'ok' && data.location) {
          const loc = data.location;
          if (DOM.locationText) {
            DOM.locationText.textContent = `${loc.place} (${lat.toFixed(2)}, ${lon.toFixed(2)})`;
          }
          loadWeather();
        }
      } catch (e) {}
    },
    () => {
      onGeolocationDenied();
    },
    { timeout: 8000, enableHighAccuracy: true }
  );
}

function onGeolocationDenied() {
  if (DOM.locationBanner) DOM.locationBanner.classList.remove('hidden');
  if (DOM.locationText) DOM.locationText.textContent = 'Set Location 📍';

  if (!window.__jadLocationPrompted) {
    window.__jadLocationPrompted = true;
    appendChatMessage('bot', '📍 Location permission was not granted. Where are you currently located at?');
  }
}

async function submitPlaceLocation(placeName) {
  if (!placeName || STATE.inFlight.has('geo-place')) return;
  STATE.pendingAction = true;
  clearIdleReset();
  setAgentState('thinking');
  appendChatMessage('user', `My location is ${placeName}`);
  appendChatMessage('bot', `Searching coordinates and meteorological forecast for ${placeName}...`);

  try {
    const data = await apiFetch('/api/location', {
      method: 'POST',
      body: JSON.stringify({ place: placeName }),
    }, 'geo-place');

    if (data.status === 'ok' && data.location) {
      const loc = data.location;
      if (DOM.locationText) {
        DOM.locationText.textContent = `${loc.place} (${Number(loc.latitude).toFixed(2)}, ${Number(loc.longitude).toFixed(2)})`;
      }
      if (DOM.locationBanner) DOM.locationBanner.classList.add('hidden');
      setAgentState('speaking');
      const w = data.weather || {};
      const speech = w.spoken_text || `Location synchronized to ${loc.display_name || loc.place}.`;
      appendChatMessage('bot', speech);
      apiFetch('/api/speak', {
        method: 'POST',
        body: JSON.stringify({ text: speech }),
      }).catch(() => {});
      loadWeather();
      scheduleIdleReset(6000);
    } else {
      setAgentState('idle');
      appendChatMessage('bot', data.error || `Could not find coordinates for ${placeName}.`);
    }
  } catch (e) {
    setAgentState('idle');
    appendChatMessage('bot', `Could not update location (${e.message || 'network error'}).`);
  } finally {
    STATE.pendingAction = false;
  }
}

if (DOM.locationForm) {
  DOM.locationForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const val = DOM.locationInput ? DOM.locationInput.value.trim() : '';
    if (val) {
      if (DOM.locationInput) DOM.locationInput.value = '';
      submitPlaceLocation(val);
    }
  });
}

if (DOM.btnCloseBanner) {
  DOM.btnCloseBanner.addEventListener('click', () => {
    if (DOM.locationBanner) DOM.locationBanner.classList.add('hidden');
  });
}

if (DOM.locationBadge) {
  DOM.locationBadge.addEventListener('click', () => {
    if (DOM.locationBanner) {
      DOM.locationBanner.classList.remove('hidden');
      if (DOM.locationInput) DOM.locationInput.focus();
    }
  });
}

initGeolocation();
initWakeWordListener();

// ==============================================================================
// 12. THEME MANAGER INITIALIZATION
// ==============================================================================
ThemeManager.init();

// ==============================================================================
// 13. CHAT TYPING INDICATOR
// ==============================================================================
function showTypingIndicator() {
  if (!DOM.chatMessages) return null;
  removeTypingIndicator();
  const bubble = document.createElement('div');
  bubble.className = 'chat-bubble bot-bubble';
  bubble.id = 'typingBubble';

  const avatar = document.createElement('div');
  avatar.className = 'bubble-avatar';
  avatar.textContent = '🤖';

  const content = document.createElement('div');
  content.className = 'bubble-content';

  const author = document.createElement('div');
  author.className = 'bubble-author';
  author.textContent = 'J.A.D. AI Assistant';

  const indicator = document.createElement('div');
  indicator.className = 'bubble-text typing-indicator';
  indicator.innerHTML = '<span class="dot"></span><span class="dot"></span><span class="dot"></span>';

  content.appendChild(author);
  content.appendChild(indicator);
  bubble.appendChild(avatar);
  bubble.appendChild(content);

  DOM.chatMessages.appendChild(bubble);
  DOM.chatMessages.scrollTop = DOM.chatMessages.scrollHeight;
  return bubble;
}

function removeTypingIndicator() {
  const el = document.getElementById('typingBubble');
  if (el) el.remove();
}
