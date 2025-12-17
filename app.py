import os
import csv
import random
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional

from flask import Flask, render_template, send_from_directory, request
from flask_socketio import SocketIO, join_room

# --- eventlet conseillé (Windows inclus) ---
try:
    import eventlet  # type: ignore
    eventlet.monkey_patch()
    ASYNC_MODE = "eventlet"
except Exception:
    ASYNC_MODE = "threading"

APP_ROOM = "main_room"

AVATARS = ["🦊", "🐼", "🐸", "🐵", "🦁", "🐯", "🐶", "🐱", "🐰", "🐨", "🐙", "🦉", "🐝", "🐢", "🦄", "🐲"]

DEFAULT_CONFIG = {
    "difficulty": 3,             # 1..5
    "answer_reveal_delay": 1.0,   # seconds between answers appearing
    "hide_bad_interval": 3.0,     # seconds between hiding a wrong answer
    "source": "auto",            # "csv" or "auto"
    "csv_path": "questions.csv",
    "winner_sound_url": "",
}

# ------------------ Data models ------------------

@dataclass
class Player:
    sid: str
    name: str
    avatar: str
    hp: int = 7
    active_in_round: bool = True  # can click in current round
    eliminated: bool = False      # permanent spectator at hp==0

@dataclass
class Question:
    difficulty: int
    question: str
    answers: List[str]            # length 5
    correct_index: int            # 0..4


# ------------------ App setup ------------------

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-secret"
socketio = SocketIO(app, cors_allowed_origins="*", async_mode=ASYNC_MODE)

players: Dict[str, Player] = {}  # sid -> Player
config = DEFAULT_CONFIG.copy()

state_lock = threading.Lock()
game_state = {
    "running": False,
    "paused": False,
    "phase": "lobby",  # lobby | show_answers | question_live | intermission
    "round_id": 0,
    "current_q": None,               # Question
    "answered": False,
    "winner_sid": None,
    "round_end_emitted": False,
    "stop_requested": False,
    "solo_mode": False,
}

# ------------------ Question sources ------------------

def load_questions_from_csv(path: str) -> List[Question]:
    """
    CSV expected columns (header):
    difficulty,question,a1,a2,a3,a4,a5,correct_index
    correct_index: 1..5 or 0..4 accepted
    """
    if not os.path.exists(path):
        return []

    out: List[Question] = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                diff = int(row.get("difficulty", "3"))
                q = (row.get("question") or "").strip()
                answers = [
                    (row.get("a1") or "").strip(),
                    (row.get("a2") or "").strip(),
                    (row.get("a3") or "").strip(),
                    (row.get("a4") or "").strip(),
                    (row.get("a5") or "").strip(),
                ]
                ci_raw = int(row.get("correct_index", "1"))
                ci = ci_raw - 1 if 1 <= ci_raw <= 5 else ci_raw
                if not q or any(a == "" for a in answers) or not (0 <= ci <= 4):
                    continue
                out.append(Question(difficulty=diff, question=q, answers=answers, correct_index=ci))
            except Exception:
                continue
    return out

def auto_question(difficulty: int) -> Question:
    # Générateur simple (remplaçable). Toujours 5 réponses.
    # Pour un vrai jeu, tu mettras ton CSV.
    base = [
        ("Capital de la France ?", ["Paris", "Lyon", "Marseille", "Toulouse", "Nice"], 0),
        ("2 + 2 = ?", ["3", "4", "5", "22", "0"], 1),
        ("Couleur du ciel par temps clair ?", ["Vert", "Bleu", "Rouge", "Noir", "Jaune"], 1),
        ("Langage du navigateur (front) ?", ["Python", "C", "JavaScript", "Rust", "Go"], 2),
        ("HTTP signifie ?", ["HyperText Transfer Protocol", "High Transfer Text Program", "Home Tool Transfer Port", "Hyper Terminal Text Ping", "Host Transfer Type Path"], 0),
    ]
    q, ans, ci = random.choice(base)

    # Petite variation selon difficulté
    if difficulty >= 4:
        q = q + " (niveau +)"
        # mélange des réponses sans casser correct_index
        pairs = list(enumerate(ans))
        random.shuffle(pairs)
        new_answers = [p[1] for p in pairs]
        new_ci = [p[0] for p in pairs].index(ci)
        return Question(difficulty=difficulty, question=q, answers=new_answers, correct_index=new_ci)

    return Question(difficulty=difficulty, question=q, answers=ans, correct_index=ci)

def get_next_question() -> Question:
    diff = int(config["difficulty"])
    src = config["source"]
    if src == "csv":
        qs = load_questions_from_csv(config["csv_path"])
        # filtre difficulté proche (ou exact si possible)
        exact = [q for q in qs if q.difficulty == diff]
        pool = exact if exact else qs
        if pool:
            return random.choice(pool)
    return auto_question(diff)

# ------------------ Helpers ------------------

def is_admin_sid(sid: str) -> bool:
    p = players.get(sid)
    return bool(p and p.name.strip().lower() == "stephane")

def alive_players() -> List[Player]:
    return [p for p in players.values() if p.hp > 0]

def broadcast_players():
    payload = []
    for p in players.values():
        payload.append({
            "name": p.name,
            "avatar": p.avatar,
            "hp": p.hp,
            "active_in_round": p.active_in_round,
            "eliminated": p.eliminated,
        })
    socketio.emit("players_update", {"players": payload}, to=APP_ROOM)

def set_all_active_for_round():
    for p in players.values():
        if p.hp > 0 and not p.eliminated:
            p.active_in_round = True
        else:
            p.active_in_round = False

def apply_hp_delta(p: Player, delta: int):
    p.hp = max(0, p.hp + delta)
    if p.hp == 0:
        p.eliminated = True
        p.active_in_round = False

def wait_if_paused():
    while True:
        with state_lock:
            paused = game_state["paused"]
            running = game_state["running"]
            stop_req = game_state["stop_requested"]
        if not running or stop_req:
            return False
        if not paused:
            return True
        socketio.sleep(0.15)

def end_game_if_needed():
    alive = alive_players()
    with state_lock:
        solo_mode = game_state["solo_mode"]
    if len(alive) == 0:
        winner = None
    elif len(alive) == 1:
        if solo_mode:
            return False
        winner = alive[0].name
    else:
        return False

    with state_lock:
        game_state["running"] = False
        game_state["phase"] = "lobby"
        game_state["paused"] = False
        game_state["stop_requested"] = False
        game_state["solo_mode"] = False
    socketio.emit("game_over", {"winner": winner}, to=APP_ROOM)
    return True
    return False

# ------------------ Game loop ------------------

def game_loop():
    while True:
        with state_lock:
            if not game_state["running"] or game_state["stop_requested"]:
                break

        if end_game_if_needed():
            break

        # start round
        with state_lock:
            game_state["round_id"] += 1
            rid = game_state["round_id"]
            game_state["phase"] = "show_answers"
            game_state["answered"] = False
            game_state["winner_sid"] = None
            game_state["round_end_emitted"] = False
            q = get_next_question()
            game_state["current_q"] = q

        set_all_active_for_round()
        socketio.emit("round_reset", {"round_id": rid}, to=APP_ROOM)
        broadcast_players()

        # reveal answers one by one (question hidden)
        for i, ans in enumerate(q.answers):
            if not wait_if_paused():
                break
            with state_lock:
                if not game_state["running"] or game_state["stop_requested"]:
                    break
            socketio.emit("show_answer", {"index": i, "text": ans}, to=APP_ROOM)
            socketio.sleep(float(config["answer_reveal_delay"]))

        with state_lock:
            if not game_state["running"] or game_state["stop_requested"]:
                break

        if not wait_if_paused():
            break

        # show question and enable clicks
        with state_lock:
            game_state["phase"] = "question_live"
        socketio.emit("show_question", {"text": q.question}, to=APP_ROOM)
        socketio.emit("set_clickable", {"clickable": True}, to=APP_ROOM)

        wrong_indices = [i for i in range(5) if i != q.correct_index]
        random.shuffle(wrong_indices)

        # hide wrong answers over time unless round ended
        while True:
            if not wait_if_paused():
                break

            with state_lock:
                running = game_state["running"]
                stop_req = game_state["stop_requested"]
                phase = game_state["phase"]
                answered = game_state["answered"]
                already_end = game_state["round_end_emitted"]
            if (not running) or stop_req or phase != "question_live" or answered or already_end:
                break

            if not wrong_indices:
                # nobody answered until only correct remains
                with state_lock:
                    if game_state["round_end_emitted"]:
                        break
                    game_state["round_end_emitted"] = True
                    game_state["phase"] = "intermission"

                # apply -2 to players still active in round (and alive)
                for p in players.values():
                    if p.hp > 0 and p.active_in_round:
                        apply_hp_delta(p, -2)

                broadcast_players()
                socketio.emit("round_end", {
                    "type": "no_winner",
                    "winner": None,
                    "correct_index": q.correct_index
                }, to=APP_ROOM)
                socketio.emit("set_clickable", {"clickable": False}, to=APP_ROOM)
                break

            socketio.sleep(float(config["hide_bad_interval"]))

            with state_lock:
                running = game_state["running"]
                stop_req = game_state["stop_requested"]
                phase = game_state["phase"]
                answered = game_state["answered"]
                already_end = game_state["round_end_emitted"]
            if (not running) or stop_req or phase != "question_live" or answered or already_end:
                break

            idx = wrong_indices.pop()
            socketio.emit("hide_answer", {"index": idx}, to=APP_ROOM)

        # round intermission delay if still running
        with state_lock:
            still_running = game_state["running"] and not game_state["stop_requested"]
        if still_running:
            socketio.sleep(2.0)

    # cleanup on exit
    with state_lock:
        game_state["running"] = False
        game_state["paused"] = False
        game_state["stop_requested"] = False
        game_state["phase"] = "lobby"
        game_state["solo_mode"] = False
    socketio.emit("game_status", {"running": False, "paused": False}, to=APP_ROOM)


# ------------------ Routes ------------------

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/static/<path:filename>")
def static_files(filename):
    return send_from_directory("static", filename)


# ------------------ Socket.IO events ------------------

@socketio.on("connect")
def on_connect():
    sid = request.sid
    join_room(APP_ROOM)
    # push current state
    socketio.emit("config_update", {"config": config}, to=sid)
    with state_lock:
        socketio.emit("game_status", {"running": game_state["running"], "paused": game_state["paused"], "phase": game_state["phase"]}, to=sid)
    broadcast_players()

@socketio.on("disconnect")
def on_disconnect():
    sid = request.sid
    if sid in players:
        del players[sid]
    broadcast_players()
    # si le jeu tourne et plus assez de joueurs, fin auto
    with state_lock:
        running = game_state["running"]
    if running:
        end_game_if_needed()

@socketio.on("join")
def on_join(data):
    sid = request.sid
    name = (data.get("name") or "").strip()[:20]
    if not name:
        socketio.emit("join_result", {"ok": False, "error": "Pseudo requis (1..20 caractères)."}, to=sid)
        return

    # si pseudo déjà pris, on autorise quand même (petit jeu LAN), mais tu peux le bloquer ici.
    avatar = random.choice(AVATARS)

    players[sid] = Player(sid=sid, name=name, avatar=avatar, hp=7, active_in_round=True, eliminated=False)
    with state_lock:
        if game_state["running"] and game_state["solo_mode"]:
            if len(alive_players()) >= 2:
                game_state["solo_mode"] = False
    socketio.emit("join_result", {"ok": True, "you": {"name": name, "avatar": avatar}}, to=sid)
    broadcast_players()

    # dire au client s'il est admin
    socketio.emit("admin_status", {"is_admin": is_admin_sid(sid)}, to=sid)

@socketio.on("admin_set_config")
def on_admin_set_config(data):
    sid = request.sid
    if not is_admin_sid(sid):
        socketio.emit("toast", {"type": "error", "msg": "Action admin refusée."}, to=sid)
        return

    try:
        diff = int(data.get("difficulty", config["difficulty"]))
        diff = max(1, min(5, diff))
        ard = float(data.get("answer_reveal_delay", config["answer_reveal_delay"]))
        ard = max(0.2, min(5.0, ard))
        hbi = float(data.get("hide_bad_interval", config["hide_bad_interval"]))
        hbi = max(1.0, min(15.0, hbi))
        src = data.get("source", config["source"])
        if src not in ("csv", "auto"):
            src = "auto"
        sound = (data.get("winner_sound_url") or "").strip()

        config["difficulty"] = diff
        config["answer_reveal_delay"] = ard
        config["hide_bad_interval"] = hbi
        config["source"] = src
        config["winner_sound_url"] = sound
    except Exception:
        socketio.emit("toast", {"type": "error", "msg": "Config invalide."}, to=sid)
        return

    socketio.emit("config_update", {"config": config}, to=APP_ROOM)

@socketio.on("admin_start")
def on_admin_start():
    sid = request.sid
    if not is_admin_sid(sid):
        socketio.emit("toast", {"type": "error", "msg": "Action admin refusée."}, to=sid)
        return
    alive_count = len(alive_players())

    with state_lock:
        if game_state["running"]:
            socketio.emit("toast", {"type": "info", "msg": "Partie déjà en cours."}, to=sid)
            return
        game_state["running"] = True
        game_state["paused"] = False
        game_state["stop_requested"] = False
        game_state["phase"] = "show_answers"
        game_state["answered"] = False
        game_state["winner_sid"] = None
        game_state["round_end_emitted"] = False
        game_state["solo_mode"] = alive_count <= 1

    socketio.emit("game_status", {"running": True, "paused": False}, to=APP_ROOM)
    socketio.start_background_task(game_loop)

@socketio.on("admin_pause_toggle")
def on_admin_pause_toggle():
    sid = request.sid
    if not is_admin_sid(sid):
        socketio.emit("toast", {"type": "error", "msg": "Action admin refusée."}, to=sid)
        return

    with state_lock:
        if not game_state["running"]:
            socketio.emit("toast", {"type": "info", "msg": "Partie non démarrée."}, to=sid)
            return
        game_state["paused"] = not game_state["paused"]
        paused = game_state["paused"]

    socketio.emit("game_status", {"running": True, "paused": paused}, to=APP_ROOM)

@socketio.on("admin_stop")
def on_admin_stop():
    sid = request.sid
    if not is_admin_sid(sid):
        socketio.emit("toast", {"type": "error", "msg": "Action admin refusée."}, to=sid)
        return

    with state_lock:
        if not game_state["running"]:
            return
        game_state["stop_requested"] = True
        game_state["paused"] = False

    socketio.emit("game_status", {"running": False, "paused": False}, to=APP_ROOM)

@socketio.on("submit_answer")
def on_submit_answer(data):
    sid = request.sid
    idx = data.get("index", None)

    p = players.get(sid)
    if p is None:
        return

    with state_lock:
        running = game_state["running"]
        paused = game_state["paused"]
        phase = game_state["phase"]
        answered = game_state["answered"]
        q: Optional[Question] = game_state["current_q"]

    if (not running) or paused or phase != "question_live" or answered or q is None:
        return

    if p.hp <= 0 or p.eliminated or (not p.active_in_round):
        return

    try:
        idx = int(idx)
    except Exception:
        return
    if idx < 0 or idx > 4:
        return

    if idx != q.correct_index:
        # wrong: -1 hp + spectator for this round
        apply_hp_delta(p, -1)
        p.active_in_round = False
        broadcast_players()
        socketio.emit("answer_feedback", {"ok": False, "msg": "Mauvaise réponse (-1 PV).", "index": idx}, to=sid)
        end_game_if_needed()
        return

    # correct: immediate round end
    with state_lock:
        if game_state["answered"] or game_state["round_end_emitted"]:
            return
        game_state["answered"] = True
        game_state["winner_sid"] = sid
        game_state["round_end_emitted"] = True
        game_state["phase"] = "intermission"

    winner_name = p.name

    # all other alive players lose -1
    for other in players.values():
        if other.sid != sid and other.hp > 0 and not other.eliminated:
            apply_hp_delta(other, -1)
        other.active_in_round = False

    broadcast_players()
    socketio.emit("round_end", {
        "type": "winner",
        "winner": winner_name,
        "correct_index": q.correct_index
    }, to=APP_ROOM)
    socketio.emit("set_clickable", {"clickable": False}, to=APP_ROOM)

    end_game_if_needed()


if __name__ == "__main__":
    # LAN: host=0.0.0.0
    socketio.run(app, host="0.0.0.0", port=5000, debug=True)
