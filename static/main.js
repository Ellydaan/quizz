const socket = io();
const CORRECT_SOUND_URL = "https://www.youtube.com/watch?v=BJZx0wvVJ28&ab_channel=LoudTube";
const WRONG_SOUND_URL = "https://www.youtube.com/watch?v=aqv4ZSUkyco&ab_channel=taha_emon";

let you = null;
let isAdmin = false;
let clickable = false;
let currentRound = null;

const el = (id) => document.getElementById(id);

const joinModal = el("joinModal");
const joinBtn = el("joinBtn");
const nameInput = el("nameInput");
const joinError = el("joinError");

const playerList = el("playerList");
const playersCount = el("playersCount");

const answersEl = el("answers");
const questionText = el("questionText");
const roundLine = el("roundLine");
const statusLine = el("statusLine");
const phasePill = el("phasePill");
const toastArea = el("toastArea");
const hideTimerEl = el("hideTimer");

const adminPanel = el("adminPanel");
const cfgDifficulty = el("cfgDifficulty");
const cfgReveal = el("cfgReveal");
const cfgHide = el("cfgHide");
const cfgSource = el("cfgSource");
const cfgSound = el("cfgSound");
const btnApply = el("btnApply");
const btnStart = el("btnStart");
const btnPause = el("btnPause");
const btnStop = el("btnStop");
const btnSoundPlay = el("btnSoundPlay");
const btnSoundPause = el("btnSoundPause");
const btnSoundStop = el("btnSoundStop");

let hideInterval = 3.0;
let hideTimerHandle = null;
let hideTimerDeadline = 0;
let winnerSoundUrl = "";
let winnerAudio = null;
let winnerYouTubeFrame = null;
let correctAudio = null;
let correctYouTubeFrame = null;
let wrongAudio = null;
let wrongYouTubeFrame = null;

function toast(type, msg) {
  const node = document.createElement("div");
  node.className = `toast ${type || ""}`;
  node.textContent = msg;
  toastArea.appendChild(node);
  setTimeout(() => node.classList.add("show"), 20);
  setTimeout(() => {
    node.classList.remove("show");
    setTimeout(() => node.remove(), 250);
  }, 2200);
}

function renderPlayers(players) {
  playerList.innerHTML = "";
  playersCount.textContent = String(players.length);

  for (const p of players) {
    const row = document.createElement("div");
    row.className = "playerRow";

    const left = document.createElement("div");
    left.className = "playerLeft";

    const av = document.createElement("div");
    av.className = "avatar";
    av.textContent = p.avatar;

    const nm = document.createElement("div");
    nm.className = "pname";
    nm.textContent = p.name;

    left.appendChild(av);
    left.appendChild(nm);

    const right = document.createElement("div");
    right.className = "playerRight";

    const hearts = document.createElement("div");
    hearts.className = "hearts";

    if (p.hp <= 0) {
      hearts.textContent = "💀 0";
      row.classList.add("dead");
    } else {
      hearts.textContent = "❤️".repeat(p.hp);
      if (!p.active_in_round) row.classList.add("spectator");
    }

    right.appendChild(hearts);
    row.appendChild(left);
    row.appendChild(right);

    if (you && p.name === you.name) row.classList.add("me");
    playerList.appendChild(row);
  }
}

function resetRoundUI(roundId) {
  currentRound = roundId;
  roundLine.textContent = `Round #${roundId}`;
  answersEl.innerHTML = "";
  questionText.textContent = "Les réponses vont apparaître…";
  clickable = false;
  stopHideTimer();
  stopWinnerSound();
  stopCorrectSound();
  stopWrongSound();
}

function ensureAnswerButton(index, text) {
  let btn = answersEl.querySelector(`button[data-idx="${index}"]`);
  if (!btn) {
    btn = document.createElement("button");
    btn.className = "answerBtn";
    btn.dataset.idx = String(index);
    btn.disabled = true;
    btn.addEventListener("click", () => {
      if (!clickable) return;
      socket.emit("submit_answer", { index });
    });
    answersEl.appendChild(btn);
  }
  btn.textContent = text;
  btn.style.display = "";
  btn.disabled = !clickable;
}

function hideAnswer(index) {
  const btn = answersEl.querySelector(`button[data-idx="${index}"]`);
  if (btn) btn.style.display = "none";
}

function setClickable(on) {
  clickable = !!on;
  for (const btn of answersEl.querySelectorAll(".answerBtn")) {
    btn.disabled = !clickable;
  }
}

function stopHideTimer(text = "Réponses masquées dans —") {
  if (hideTimerHandle) {
    clearInterval(hideTimerHandle);
    hideTimerHandle = null;
  }
  hideTimerDeadline = 0;
  if (hideTimerEl) {
    hideTimerEl.textContent = text;
    hideTimerEl.classList.remove("warn");
  }
}

function tickHideTimer() {
  if (!hideTimerEl || hideTimerDeadline === 0) return;
  const remainingMs = hideTimerDeadline - Date.now();
  const remaining = Math.max(0, remainingMs / 1000);
  hideTimerEl.textContent = `Réponses masquées dans ${remaining.toFixed(1)} s`;
  if (remaining <= 1.5) hideTimerEl.classList.add("warn");
  else hideTimerEl.classList.remove("warn");
  if (remainingMs <= 0) {
    stopHideTimer("Masquage…");
  }
}

function startHideTimer() {
  if (!hideTimerEl) return;
  stopHideTimer();
  hideTimerDeadline = Date.now() + hideInterval * 1000;
  tickHideTimer();
  hideTimerHandle = setInterval(tickHideTimer, 120);
}

function stopWinnerSound() {
  if (winnerAudio) {
    winnerAudio.pause();
    winnerAudio = null;
  }
  if (winnerYouTubeFrame) {
    winnerYouTubeFrame.remove();
    winnerYouTubeFrame = null;
  }
}

function pauseWinnerSound() {
  if (winnerAudio) {
    winnerAudio.pause();
    return;
  }
  if (winnerYouTubeFrame && winnerYouTubeFrame.contentWindow) {
    winnerYouTubeFrame.contentWindow.postMessage(JSON.stringify({
      event: "command",
      func: "pauseVideo",
      args: []
    }), "*");
  }
}

function stopCorrectSound() {
  if (correctAudio) {
    correctAudio.pause();
    correctAudio = null;
  }
  if (correctYouTubeFrame) {
    correctYouTubeFrame.remove();
    correctYouTubeFrame = null;
  }
}

function stopWrongSound() {
  if (wrongAudio) {
    wrongAudio.pause();
    wrongAudio = null;
  }
  if (wrongYouTubeFrame) {
    wrongYouTubeFrame.remove();
    wrongYouTubeFrame = null;
  }
}

function extractYouTubeId(url) {
  try {
    const u = new URL(url);
    if (u.hostname.includes("youtube.com")) {
      if (u.pathname.startsWith("/watch")) return u.searchParams.get("v") || "";
      if (u.pathname.startsWith("/embed/")) return u.pathname.split("/")[2] || "";
    }
    if (u.hostname.includes("youtu.be")) {
      return u.pathname.slice(1);
    }
  } catch (err) {
    return "";
  }
  return "";
}

function playWinnerSound() {
  const url = (winnerSoundUrl || "").trim();
  if (!url) return;
  if (winnerAudio) {
    winnerAudio.play().catch(() => {});
    return;
  }
  if (winnerYouTubeFrame && winnerYouTubeFrame.contentWindow) {
    winnerYouTubeFrame.contentWindow.postMessage(JSON.stringify({
      event: "command",
      func: "playVideo",
      args: []
    }), "*");
    return;
  }
  stopWinnerSound();
  if (url.includes("youtu")) {
    const videoId = extractYouTubeId(url);
    if (!videoId) return;
    winnerYouTubeFrame = document.createElement("iframe");
    winnerYouTubeFrame.style.display = "none";
    winnerYouTubeFrame.src = `https://www.youtube.com/embed/${videoId}?autoplay=1&enablejsapi=1`;
    winnerYouTubeFrame.allow = "autoplay";
    document.body.appendChild(winnerYouTubeFrame);
    return;
  }
  winnerAudio = new Audio(url);
  winnerAudio.play().catch(() => {});
}

function playCorrectSound() {
  const url = CORRECT_SOUND_URL;
  if (!url) return;
  stopCorrectSound();
  if (url.includes("youtu")) {
    const videoId = extractYouTubeId(url);
    if (!videoId) return;
    correctYouTubeFrame = document.createElement("iframe");
    correctYouTubeFrame.style.display = "none";
    correctYouTubeFrame.src = `https://www.youtube.com/embed/${videoId}?autoplay=1`;
    correctYouTubeFrame.allow = "autoplay";
    document.body.appendChild(correctYouTubeFrame);
    return;
  }
  correctAudio = new Audio(url);
  correctAudio.play().catch(() => {});
}

function playWrongSound() {
  const url = WRONG_SOUND_URL;
  if (!url) return;
  stopWrongSound();
  if (url.includes("youtu")) {
    const videoId = extractYouTubeId(url);
    if (!videoId) return;
    wrongYouTubeFrame = document.createElement("iframe");
    wrongYouTubeFrame.style.display = "none";
    wrongYouTubeFrame.src = `https://www.youtube.com/embed/${videoId}?autoplay=1`;
    wrongYouTubeFrame.allow = "autoplay";
    document.body.appendChild(wrongYouTubeFrame);
    return;
  }
  wrongAudio = new Audio(url);
  wrongAudio.play().catch(() => {});
}

// ---- join flow ----
joinBtn.addEventListener("click", () => {
  const name = (nameInput.value || "").trim().slice(0, 20);
  if (!name) {
    joinError.textContent = "Pseudo requis.";
    return;
  }
  socket.emit("join", { name });
});

nameInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") joinBtn.click();
});

// ---- admin UI ----
btnApply.addEventListener("click", () => {
  socket.emit("admin_set_config", {
    difficulty: Number(cfgDifficulty.value),
    answer_reveal_delay: Number(cfgReveal.value),
    hide_bad_interval: Number(cfgHide.value),
    source: cfgSource.value,
    winner_sound_url: cfgSound.value
  });
});

btnStart.addEventListener("click", () => socket.emit("admin_start"));
btnPause.addEventListener("click", () => socket.emit("admin_pause_toggle"));
btnStop.addEventListener("click", () => socket.emit("admin_stop"));
btnSoundPlay?.addEventListener("click", () => {
  if (!winnerSoundUrl.trim()) {
    toast("warn", "Ajoute une URL de son de victoire puis applique.");
    return;
  }
  playWinnerSound();
});
btnSoundPause?.addEventListener("click", () => {
  if (!winnerSoundUrl.trim()) {
    toast("warn", "Aucun son configuré.");
    return;
  }
  pauseWinnerSound();
});
btnSoundStop?.addEventListener("click", () => {
  stopWinnerSound();
});

// ---- socket handlers ----
socket.on("join_result", (data) => {
  if (!data.ok) {
    joinError.textContent = data.error || "Erreur.";
    return;
  }
  you = data.you;
  joinModal.style.display = "none";
  joinError.textContent = "";
  toast("ok", `Connecté : ${you.avatar} ${you.name}`);
});

socket.on("admin_status", (data) => {
  isAdmin = !!data.is_admin;
  adminPanel.style.display = isAdmin ? "" : "none";
});

socket.on("players_update", (data) => {
  renderPlayers(data.players || []);
});

socket.on("config_update", (data) => {
  const c = data.config || {};
  cfgDifficulty.value = c.difficulty ?? 3;
  cfgReveal.value = c.answer_reveal_delay ?? 1.0;
  cfgHide.value = c.hide_bad_interval ?? 3.0;
  cfgSource.value = c.source ?? "auto";
  cfgSound.value = c.winner_sound_url ?? "";
  hideInterval = Number(cfgHide.value) || 3.0;
  winnerSoundUrl = cfgSound.value || "";
  if (!clickable) stopHideTimer();
});

socket.on("game_status", (data) => {
  const running = !!data.running;
  const paused = !!data.paused;
  const phase = data.phase || (running ? "jeu" : "lobby");

  if (!running) {
    statusLine.textContent = "En attente des joueurs…";
    phasePill.textContent = "Lobby";
  } else if (paused) {
    statusLine.textContent = "Partie en pause.";
    phasePill.textContent = "Pause";
  } else {
    statusLine.textContent = "Partie en cours…";
    phasePill.textContent = "Jeu";
  }
});

socket.on("round_reset", (data) => {
  resetRoundUI(data.round_id);
  phasePill.textContent = "Manche";
});

socket.on("show_answer", (data) => {
  ensureAnswerButton(data.index, data.text);
});

socket.on("show_question", (data) => {
  questionText.textContent = data.text || "";
  startHideTimer();
});

socket.on("set_clickable", (data) => {
  setClickable(!!data.clickable);
  if (!data.clickable) stopHideTimer();
});

socket.on("hide_answer", (data) => {
  hideAnswer(data.index);
  startHideTimer();
});

socket.on("answer_feedback", (data) => {
  toast(data.ok ? "ok" : "warn", data.msg || "");
  if (data.ok) {
    playCorrectSound();
    stopWrongSound();
  } else {
    playWrongSound();
    stopCorrectSound();
    if (typeof data.index === "number") {
      const btn = answersEl.querySelector(`button[data-idx="${data.index}"]`);
      if (btn) {
        btn.classList.add("incorrect");
        setTimeout(() => btn.classList.remove("incorrect"), 1500);
      }
    }
  }
});

socket.on("round_end", (data) => {
  const type = data.type;
  const winner = data.winner;
  const correct = data.correct_index;

  setClickable(false);

  // reveal correct visually
  const btn = answersEl.querySelector(`button[data-idx="${correct}"]`);
  if (btn) btn.classList.add("correct");

  if (type === "winner") {
    toast("ok", `✅ ${winner} a trouvé la bonne réponse !`);
    playCorrectSound();
    stopWrongSound();
  } else {
    toast("warn", "⏳ Personne n'a répondu à temps (malus appliqué).");
    stopCorrectSound();
    stopWinnerSound();
    stopWrongSound();
  }
  phasePill.textContent = "Résultat";
  stopHideTimer("Réponses figées.");
});

socket.on("game_over", (data) => {
  const winner = data.winner;
  if (winner) {
    toast("ok", `🏁 Fin de partie. Gagnant : ${winner}`);
    playWinnerSound();
    stopCorrectSound();
  } else {
    toast("warn", "🏁 Fin de partie. Aucun gagnant.");
    stopWinnerSound();
    stopCorrectSound();
  }
  phasePill.textContent = "Lobby";
});

socket.on("toast", (data) => {
  toast(data.type || "info", data.msg || "");
});
