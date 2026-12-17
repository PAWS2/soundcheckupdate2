#!/usr/bin/env python3
"""Sound Check: spectrum, EQ advice, feedback detection, meters, room check and saved sounds,
to run beside X Air Edit. Keep stagehand_mixer.py in the same folder.
Usage: python soundcheck.py MIXER_IP XR18  (or: demo XR18)"""
import json, math, re, struct, threading, time
from pathlib import Path
import numpy as np
import stagehand_mixer as m

m.STRIPS.update({f"fx{i}": (f"/rtn/{i}", 4) for i in range(1, 5)})
m.READONLY = True          # switched off only by the "Allow changes" box, and only to load a saved sound
MICS = {"XR12": 4, "MR12": 4, "XR16": 8}.get(m.MODEL, 16)
SAVES = Path.home() / "SoundCheck"
XS = m.GRID                                # the 400 frequencies every graph line uses
ROOM_SECS = 30
TYPE_NAMES = {0: "Low cut", 1: "Low shelf", 2: "Peak", 3: "VEQ", 4: "High shelf", 5: "High cut"}
RATIOS = [1.1, 1.3, 1.5, 2, 2.5, 3, 4, 5, 7, 10, 20, 100]

def r1(a): return [round(float(x), 1) for x in a]

# ---------- demo mode: pretend settings so every screen has something to show ----------
if m.DEMO and not m.MIC:
    for i, nm in enumerate(["Lead Vox", "Kick", "Snare", "Bass", "Guitar", "Keys", "Backing", "Overhead"], 1):
        m.state[f"/ch/{i:02}/config/name"] = nm
    m.state.update({"/ch/01/eq/on": 1, "/ch/01/eq/1/type": 0, "/ch/01/eq/1/f": m.f_to_x(100),
                    "/ch/01/eq/2/type": 2, "/ch/01/eq/2/f": m.f_to_x(250), "/ch/01/eq/2/g": (-4 + 15) / 30,
                    "/ch/01/eq/2/q": m.q_to_x(2)})

# ---------- gain ----------
def gain_check(d):
    """Watch a channel's input meter for 8 s and suggest a preamp gain for -12 dBFS peaks."""
    ch = int(d["strip"][2:]) if d["strip"].startswith("ch") else 99
    if ch > MICS: raise ValueError("Auto gain works on mic preamp channels only.")
    addr = f"/headamp/{ch:02}/gain"
    if m.DEMO: peak = -24.0; m.state.setdefault(addr, 32/72)
    else:
        m.send(addr); m.state.pop("/meters/1", None); peak = -128.0
        for i in range(160):
            if i % 100 == 0: m.send_raw("/meters", "/meters/1")
            time.sleep(0.05)
            blob = m.state.get("/meters/1", b"")
            if len(blob) >= 4 + 2*ch: peak = max(peak, struct.unpack_from("<h", blob, 4 + 2*(ch-1))[0] / 256)
    if addr not in m.state or peak <= -127: raise ValueError("No meter or gain reading from the mixer.")
    if peak < -50: raise ValueError("Too quiet. Check the source, cable and input, then try again.")
    now = m.state[addr]*72 - 12
    new = max(-12, min(60, now + max(-12, min(6, -12 - peak))))
    return {"peak": round(peak), "now": round(now, 1), "new": round(new, 1)}

# ---------- EQ maths (used to draw curves and previews) ----------
def biquad(kind, f, g, q, w):
    """Response in dB of one EQ band (kind as on the mixer: 0 low cut, 1 low shelf, 2 peak,
    3 VEQ, 4 high shelf, 5 high cut) at the frequencies in w."""
    fs = m.RATE
    A = 10 ** (g / 40)
    w0 = 2 * math.pi * min(f, fs * 0.45) / fs
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / (2 * max(q, 0.1))
    if kind in (2, 3):
        b = (1 + alpha*A, -2*cw, 1 - alpha*A); a = (1 + alpha/A, -2*cw, 1 - alpha/A)
    elif kind in (1, 4):
        sq = 2 * math.sqrt(A) * alpha
        if kind == 1:
            b = (A*((A+1) - (A-1)*cw + sq), 2*A*((A-1) - (A+1)*cw), A*((A+1) - (A-1)*cw - sq))
            a = ((A+1) + (A-1)*cw + sq, -2*((A-1) + (A+1)*cw), (A+1) + (A-1)*cw - sq)
        else:
            b = (A*((A+1) + (A-1)*cw + sq), -2*A*((A-1) + (A+1)*cw), A*((A+1) + (A-1)*cw - sq))
            a = ((A+1) - (A-1)*cw + sq, 2*((A-1) - (A+1)*cw), (A+1) - (A-1)*cw - sq)
    else:                                     # low cut (high pass) or high cut (low pass)
        alpha = sw / (2 * 0.707)
        if kind == 0: b = ((1 + cw)/2, -(1 + cw), (1 + cw)/2)
        else: b = ((1 - cw)/2, 1 - cw, (1 - cw)/2)
        a = (1 + alpha, -2*cw, 1 - alpha)
    z = np.exp(-1j * 2 * np.pi * np.asarray(w, float) / fs)
    h = (b[0] + b[1]*z + b[2]*z**2) / (a[0] + a[1]*z + a[2]*z**2)
    return 20 * np.log10(np.abs(h) + 1e-9)

def eq_curve(strip, get=lambda a, d: m.state.get(a, d)):
    """The channel's combined EQ response, read from the mixer's current settings."""
    base, bands = m.STRIPS[strip]
    total = np.zeros(len(XS))
    if not get(f"{base}/eq/on", 1): return total
    for i in range(1, bands + 1):
        p = f"{base}/eq/{i}"
        kind = int(get(p + "/type", 2))
        f = m.x_to_f(get(p + "/f", 0.5)); g = get(p + "/g", 0.5) * 30 - 15
        q = 10 * (0.3 / 10) ** get(p + "/q", 0.5)
        if kind in (0, 5):
            if (kind == 0 and f > 25) or (kind == 5 and f < 18000): total += biquad(kind, f, 0, 0.707, XS)
        elif abs(g) >= 0.1: total += biquad(kind, f, g, q, XS)
    return total

def preview(d):
    """The combined effect of the suggested changes, so the graph can show before and after."""
    tot = np.zeros(len(XS))
    for c in d.get("cuts", [])[:8]:
        if c.get("kind") == "hpf": tot += biquad(0, float(c["f"]), 0, 0.707, XS)
        else: tot += biquad(2, float(c["f"]), float(c["g"]), float(c["q"]), XS)
    return {"curve": r1(tot)}

def third_octave(avg):
    out = []
    for c in 1000 * 2 ** (np.arange(-14, 13) / 3):          # 40 Hz to 16 kHz
        sel = (m.freqs >= c / 2 ** (1/6)) & (m.freqs < c * 2 ** (1/6))
        if not sel.any():
            sel = np.zeros(len(m.freqs), bool); sel[int(np.argmin(abs(m.freqs - c)))] = True
        out.append({"f": round(float(c)), "db": round(float(10 * np.log10((10 ** (avg[sel] / 10)).mean())), 1)})
    return out

# ---------- tone advice ----------
m.TARGETS.update({
    "backing": [(100, -12), (300, -3), (1000, 0), (3000, -1), (10000, -9)],
    "snare":  [(100, -3), (200, 4), (600, -4), (5000, 1), (10000, -8)],
    "toms":   [(100, 6), (500, -5), (4000, -2), (10000, -14)],
    "overheads": [(100, -18), (500, -6), (2000, -1), (10000, 0)],
    "keys":   [(100, -1), (500, 0), (2000, 0), (10000, -8)],
    "acoustic": [(100, -8), (250, -2), (1000, 0), (5000, 0), (10000, -7)],
    "fx":     [(100, -12), (400, -2), (1000, 0), (4000, -3), (10000, -14)],
    "kick":   [(100, 8), (400, -6), (1000, -4), (3500, 0), (10000, -12)],
    "bass":   [(100, 8), (400, 0), (1000, -4), (3000, -8), (10000, -20)],
    "guitar": [(100, -8), (250, 0), (1000, 0), (3000, 1), (10000, -10)],
    "hihat":  [(100, -24), (500, -12), (3000, -2), (8000, 2), (12000, 0)],
    "percussion": [(100, -8), (400, 0), (1000, 0), (4000, 0), (10000, -8)],
    "strings": [(100, -6), (300, 0), (1000, 0), (3000, 0), (8000, -6), (12000, -12)],
    "brass":  [(100, -8), (300, 0), (1000, 1), (3000, 0), (8000, -8), (12000, -14)],
    "piano": [(100, 0), (300, 0), (1000, -1), (4000, -2), (10000, -9)],
    "organ": [(100, 0), (300, 1), (1000, 0), (3000, -2), (8000, -10)],
    "synth": [(100, 0), (500, 0), (2000, 0), (6000, -3), (12000, -10)],
    "sax": [(100, -10), (300, 1), (1000, 1), (3000, -1), (8000, -9), (12000, -15)],
    "woodwind": [(100, -14), (400, 0), (1500, 1), (4000, -1), (8000, -9), (12000, -16)],
    "trumpet": [(100, -12), (400, 0), (1500, 1), (4000, 0), (8000, -8), (12000, -15)],
    "violin": [(100, -14), (400, 0), (1500, 1), (4000, 0), (8000, -7), (12000, -14)],
    "cello": [(100, -2), (300, 1), (1000, 0), (3000, -3), (8000, -12)],
    "accordion": [(100, -6), (400, 1), (1500, 0), (4000, -2), (10000, -10)],
    "harmonica": [(100, -14), (500, 0), (2000, 2), (5000, -1), (10000, -10)],
    "banjo": [(100, -12), (300, 0), (1500, 1), (4000, 1), (10000, -8)],
    "choir": [(100, -12), (300, -2), (1000, 0), (3000, -1), (10000, -10)],
    "room": [(100, -6), (400, -2), (1500, 0), (5000, -2), (12000, -10)],
    "track": [(100, 2), (500, 0), (2000, 0), (6000, -2), (12000, -8)],
})
# Starting points for a high-pass filter. Kick, bass and full mix are left alone on purpose.
HPF = {"vocal": 100, "backing": 120, "speech": 100, "snare": 80, "toms": 60, "overheads": 200, "hihat": 300,
       "percussion": 100, "strings": 80, "brass": 80, "keys": 50, "acoustic": 80, "guitar": 80, "fx": 150,
       "piano": 40, "synth": 40, "sax": 100, "woodwind": 150, "trumpet": 120, "violin": 150, "cello": 50, "accordion": 80, "harmonica": 150, "banjo": 100, "choir": 120, "room": 80, "organ": 40}
TOO_MUCH = [(60, "sub-bass rumble"), (120, "boom"), (250, "boominess"), (500, "mud"), (1000, "boxiness"),
            (2000, "a nasal honk"), (4000, "harshness"), (8000, "edge and sibilance"), (1e9, "fizz")]
TOO_LITTLE = [(120, "thin, without weight"), (250, "cold, without warmth"), (500, "lacking body"), (1000, "hollow"),
              (2000, "unclear"), (4000, "lacking presence"), (8000, "dull, without air"), (1e9, "dull")]

def zone(table, f): return next(t for lim, t in table if f < lim)

def advise(target):
    """Compare the averaged spectrum with a target shape: up to 3 cuts, 2 boosts and a high-pass tip."""
    if m.DEMO and not m.MIC and m.spectrum_avg is None: m.analyse()
    if m.spectrum_avg is None or (not m.audio["on"] and (not m.DEMO or m.MIC)):
        raise ValueError("Start listening first, then play or speak for 10 seconds.")
    centres = 100 * 2 ** (np.arange(0, 41) / 6)                    # 100 Hz to 10 kHz
    power = 10 ** (m.spectrum_avg / 10)
    level = np.array([10 * np.log10(power[(m.freqs >= c/1.12) & (m.freqs < c*1.12)].mean()) for c in centres])
    if level.max() < -75: raise ValueError("The signal is too quiet to judge.")
    pts = m.TARGETS[target]
    want = np.interp(np.log(centres), np.log([p[0] for p in pts]), [p[1] for p in pts])
    excess = level + 3 * np.log2(centres / 1000) - want            # pink-noise corrected
    excess -= np.median(excess)
    out, ex = [], excess.copy()
    for _ in range(3):
        i = int(np.argmax(ex))
        if ex[i] < 3: break
        f = round(float(centres[i])); depth = -round(float(min(6, ex[i] * 0.6)), 1)
        out.append({"f": f, "g": depth, "q": 2, "kind": "cut",
                    "why": f"About {ex[i]:.0f} dB more energy than expected around {f} Hz. That usually sounds like {zone(TOO_MUCH, f)}."})
        ex[max(0, i - 5):i + 6] = 0
    lack = -excess
    lack[(centres < 120) | (centres > 8000)] = 0
    for _ in range(2):
        i = int(np.argmax(lack))
        if lack[i] < 4: break
        f = round(float(centres[i])); lift = round(float(min(4, lack[i] * 0.4)), 1)
        out.append({"f": f, "g": lift, "q": 1.5, "kind": "boost",
                    "why": f"About {lack[i]:.0f} dB less energy than expected around {f} Hz. The sound may feel {zone(TOO_LITTLE, f)}."})
        lack[max(0, i - 5):i + 6] = 0
    hp = HPF.get(target)
    if hp:
        low = power[(m.freqs >= 25) & (m.freqs < hp * 0.7)].sum(); mid = power[(m.freqs >= 250) & (m.freqs < 1000)].sum()
        ratio = 10 * np.log10(low / max(mid, 1e-12) + 1e-12)
        if ratio > -25:
            out.append({"f": hp, "g": 0, "q": 0.7, "kind": "hpf",
                        "why": f"There is a lot of energy below {hp} Hz ({ratio:.0f} dB compared with the mids). That is usually rumble or handling noise."})
    return out
m.auto_eq = advise

_start_audio = m.start_audio
def start_audio(device, channel):
    """In demo mode a missing sound card is fine: the demo makes its own signal."""
    try: _start_audio(device, channel)
    except Exception:
        if not m.DEMO: raise
m.start_audio = start_audio

# ---------- live graph data ----------
ringlog, rlock, session = {}, threading.Lock(), [time.time()]

def log_ring(ring):
    now = time.time()
    with rlock:
        for r in ring:
            e = ringlog.setdefault(round(6 * math.log2(r["f"] / 20)), {"f": r["f"], "n": 0, "db": -200, "first": now})
            e["n"] += 1; e["db"] = max(e["db"], r["db"]); e["f"] = r["f"]

def ring_list():
    with rlock: rows = sorted(ringlog.values(), key=lambda e: e["first"])[:12]
    return [{"f": e["f"], "db": e["db"], "secs": round(e["n"] * 0.2, 1), "t": round(e["first"] - session[0], 1)} for e in rows]

def ringmode(d):
    """Ring-out mode listens for sharper, earlier ringing and keeps a log in order of arrival."""
    m.RING_DB = 14 if d.get("on") else 22
    m.track = {}
    with rlock: ringlog.clear(); session[0] = time.time()
    return {}

# ---------- problems found while listening (mic, cable or room) ----------
issues, ilock = {}, threading.Lock()
istate = {"t0": None, "last": 0.0, "dt": 0.2, "hits": {}, "seen": set(), "rms": []}

def _flag(key, title, detail, worst=None, need=1):
    """Logs a problem once it has been seen on `need` checks in a row, then keeps timing it."""
    h = istate["hits"]; h[key] = h.get(key, 0) + 1; istate["seen"].add(key)
    if h[key] < need: return
    now = time.time()
    with ilock:
        e = issues.setdefault(key, {"title": title, "detail": detail, "first": now, "secs": 0.0, "worst": worst, "last": now})
        e["secs"] += istate["dt"]; e["last"] = now; e["detail"] = detail
        if worst is not None: e["worst"] = worst if e["worst"] is None else max(e["worst"], worst)

def _band(arr, lo, hi):
    sel = (m.freqs >= lo) & (m.freqs < hi)
    return 10 * np.log10(np.mean(10 ** (arr[sel] / 10)) + 1e-12)

def scan_issues(db):
    """Looks at what the microphone or channel is giving us and records anything that sounds wrong."""
    if not m.audio["on"]: return
    now = time.time()
    if istate["t0"] is None: istate["t0"] = now
    istate["dt"] = min(max(now - istate["last"], 0.05), 1.0) if istate["last"] else 0.2
    istate["last"] = now; istate["seen"] = set()
    buf = m.audio["buf"]; peak = float(np.max(np.abs(buf))); rms = float(np.sqrt(np.mean(buf ** 2)))
    pdb, rdb = 20 * math.log10(peak + 1e-9), 20 * math.log10(rms + 1e-9)
    w = istate["rms"]; w.append((now, rdb)); istate["rms"] = w = [x for x in w if now - x[0] < 8]
    if peak >= 0.89:
        _flag("clip", "Clipping (distorted)", f"The signal hit {pdb:.1f} dBFS. Turn the gain down or move the microphone back.", pdb)
    d = np.abs(np.diff(buf))
    if d.size and d.max() > 0.4 and rms < 0.1 and peak < 0.89:
        _flag("crackle", "Crackle or pops", "Sudden clicks while the level is low. Often a loose or damaged cable, plug or microphone.", None, 2)
    if w[-1][0] - w[0][0] >= 6:
        top = max(x[1] for x in w)
        if top < -75: _flag("dead", "No signal", "Silent. Check the microphone is plugged in, switched on, not muted and that the right input is chosen.")
        elif top < -50: _flag("quiet", "Very quiet signal", f"The loudest it got was {top:.0f} dBFS. Move the microphone closer or raise the gain.", -top)
    ok = rdb > -70
    h = (m.freqs[1] - m.freqs[0]); 
    for f0 in (50, 60):
        n = 0
        for k in (1, 2, 3, 4):
            i = int(round(k * f0 / h)); a = db[i - 1:i + 2].max()
            if a > -70 and a - np.median(np.r_[db[i - 12:i - 4], db[i + 5:i + 13]]) >= 15: n += 1
        if n >= 3: istate["hum"] = True; _flag("hum", "Mains hum", f"Steady buzz at {f0} Hz and its harmonics. Usually a ground loop or a bad or unbalanced cable. Try another cable or socket, or a DI box.", None, 15)
    humming = istate.pop("hum", False)
    avg = m.spectrum_avg
    if avg is not None and ok:
        mid = _band(avg, 1000, 4000)
        if mid > -70 and _band(avg, 8000, 16000) - mid > -12:
            _flag("hiss", "Hiss / noisy microphone", "A lot of energy at high frequencies, like hiss. A noisy or cheap microphone, a high gain setting or a bad cable.", None, 25)
        low = _band(avg, 20, 60)
        if not humming and low > -65 and low > _band(avg, 200, 2000) + 3:
            _flag("rumble", "Low rumble", "More energy below 60 Hz than in the middle. Handling noise, wind or stage vibration. Switch on the low cut (80 to 100 Hz).", None, 15)
    for k in list(istate["hits"]):
        if k not in istate["seen"]: istate["hits"][k] = 0

def issue_list():
    t0 = istate["t0"] or time.time(); now = time.time()
    with ilock: rows = sorted(issues.values(), key=lambda e: e["first"])
    return [{"title": e["title"], "detail": e["detail"], "t": round(e["first"] - t0, 1), "secs": round(e["secs"], 1),
             "now": now - e["last"] < 3, "worst": None if e["worst"] is None else round(e["worst"], 1)} for e in rows]

def issues_clear(d):
    with ilock: issues.clear()
    istate["t0"] = time.time(); istate["hits"] = {}
    return {}

last_meter_req = [0.0]

def meter_levels():
    """Input meter of every mic and line channel in dBFS, or None where nothing is read."""
    if m.MIC:                                   # only the microphone level means anything here
        rms = float(np.sqrt(np.mean(m.audio["buf"][-4800:] ** 2))) if m.audio["on"] else 0
        return [round(20 * math.log10(rms + 1e-6), 1) if i == 0 else None for i in range(m.CHANNELS)]
    if m.DEMO:
        t = time.time()
        return [round(min(0, (-3 + 4 * math.sin(t * 1.3)) if i == 2 else (-28 + 10 * math.sin(t * (1 + i * 0.3) + i)) if i < 8 else -90), 1)
                for i in range(m.CHANNELS)]
    now = time.time()
    if now - last_meter_req[0] > 4:
        last_meter_req[0] = now; m.send_raw("/meters", "/meters/1")
    blob = m.state.get("/meters/1", b"")
    out = [struct.unpack_from("<h", blob, 4 + 2*(i-1))[0] / 256 if len(blob) >= 4 + 2*i else None
           for i in range(1, m.CHANNELS + 1)]
    return out

def target_curve(target, a):
    pts = m.TARGETS[target]
    want = np.interp(np.log(XS), np.log([p[0] for p in pts]), [p[1] for p in pts])
    shape = want - 3 * np.log2(XS / 1000)
    mask = (XS >= 100) & (XS <= 10000)
    return shape + np.median(a[mask] - shape[mask])

room = {"state": "idle", "left": 0, "result": None, "error": None, "cancel": False}

def live(d):
    strip = d.get("strip") if d.get("strip") in m.STRIPS else "ch01"
    target = d.get("target") if d.get("target") in m.TARGETS else "vocal"
    db, ring = m.analyse()                        # keeps the averages moving
    log_ring(ring)
    try: scan_issues(db)
    except Exception: pass
    out = {"ok": bool(m.DEMO or time.time() - m.last_rx[0] < 8), "mic": bool(m.MIC), "micon": bool(m.audio["on"]), "room": dict(room),
           "meters": meter_levels(), "ringlog": ring_list(), "issues": issue_list(), "eq": r1(eq_curve(strip)),
           "avg": [], "target": [], "bars": []}
    base, nb = m.STRIPS[strip]
    out["eqon"] = bool(m.state.get(f"{base}/eq/on", 1))
    out["bands"] = [{"n": i, "t": int(m.state.get(f"{base}/eq/{i}/type", 2)),
                     "f": round(m.x_to_f(m.state.get(f"{base}/eq/{i}/f", 0.5))),
                     "g": round(m.state.get(f"{base}/eq/{i}/g", 0.5) * 30 - 15, 1),
                     "q": round(10 * (0.3 / 10) ** m.state.get(f"{base}/eq/{i}/q", 0.5), 1)} for i in range(1, nb + 1)]
    if m.spectrum_avg is not None and (m.audio["on"] or (m.DEMO and not m.MIC)):
        a = m.to_grid(m.spectrum_avg)
        out.update(avg=r1(a), target=r1(target_curve(target, a)), bars=third_octave(m.spectrum_avg))
    return out

# ---------- changing the mixer (only ever with "Allow changes" ticked) ----------
wlock = threading.Lock()

class writing:
    """Lets one request change the mixer, then goes back to listen-only."""
    def __init__(self, d):
        if m.MIC: raise ValueError("No mixer is connected, so nothing can be changed.")
        if not d.get("allow"): raise ValueError("Tick Allow changes first. Until then this app only reads from the mixer.")
    def __enter__(self): wlock.acquire(); m.READONLY = False
    def __exit__(self, *a): m.READONLY = True; wlock.release()

def apply_cuts(d):
    with writing(d):
        cuts = [c for c in d["cuts"] if c.get("kind", "cut") == "cut"]
        if not cuts: raise ValueError("Only cuts can be applied from here. Set boosts and the low cut yourself on the mixer.")
        return {"count": m.apply_cuts(d["strip"], cuts)}

def gain_set(d):
    ch = int(d["strip"][2:]); addr = f"/headamp/{ch:02}/gain"
    if ch > MICS or addr not in m.state: raise ValueError("Run the gain check first.")
    with writing(d):
        old = m.state[addr]
        new = max(-12, min(float(d["gain"]), old*72 - 12 + 6, 60))    # never more than 6 dB up at once
        m.history.append([(addr, old)]); m.send(addr, (new + 12) / 72)
    return {"gain": round(new, 1)}

def undo(d):
    with writing(d):
        if not m.history: raise ValueError("Nothing to undo.")
        for addr, val in reversed(m.history.pop()):
            if val is not None: m.send(addr, val)
            elif m.DEMO: m.state.pop(addr, None)
    return {}

# ---------- reading dynamics, low cut and noise ----------
def dyn_keys(strip):
    if not strip.startswith("ch"): return []
    b = m.STRIPS[strip][0]
    return [b + k for k in ("/dyn/on", "/dyn/thr", "/dyn/ratio", "/gate/on", "/gate/thr", "/gate/range", "/preamp/hpon", "/preamp/hpf")]

if m.DEMO:
    m.state.update({"/ch/01/dyn/on": 1, "/ch/01/dyn/thr": (60 - 18) / 60, "/ch/01/dyn/ratio": 5,
                    "/ch/01/gate/on": 1, "/ch/01/gate/thr": (80 - 65) / 80, "/ch/01/gate/range": (45 - 3) / 57,
                    "/ch/01/preamp/hpon": 0, "/ch/01/preamp/hpf": 0.3})

def inspect(d):
    """Read a channel's compressor, gate, low cut and EQ boosts and say what stands out."""
    strip = d["strip"]; base = m.STRIPS[strip][0]; out = []
    if not m.DEMO:
        for a in m.params(strip) + dyn_keys(strip): m.send(a); time.sleep(0.003)
        time.sleep(0.6)
    g = lambda k, dflt=None: m.state.get(base + k, dflt)
    if not strip.startswith("ch"):
        out.append(("info", "Compressor, gate and low cut are checked on input channels only."))
    else:
        hpf = 20 * 20 ** g("/preamp/hpf", 0) if g("/preamp/hpf") is not None else None   # about 20-400 Hz
        hint = HPF.get(d.get("target"), 0)
        if not g("/preamp/hpon", 0):
            out.append(("warn" if hint else "info", f"Low cut is off.{f' Try about {hint} Hz for this source.' if hint else ''}"))
        elif hpf: out.append(("ok", f"Low cut is on at about {hpf:.0f} Hz."))
        if g("/dyn/on", 0):
            thr = g("/dyn/thr", 0) * 60 - 60; ratio = RATIOS[max(0, min(11, int(g("/dyn/ratio", 3))))]
            line = f"Compressor on: threshold {thr:.0f} dB, ratio {ratio:g}:1."
            if thr > -6 or ratio < 1.5: out.append(("warn", line + " This is barely doing anything."))
            elif ratio >= 10 and thr < -30: out.append(("warn", line + " This acts like a limiter and may squash the sound."))
            else: out.append(("ok", line))
        else: out.append(("info", "Compressor is off."))
        if g("/gate/on", 0):
            thr = g("/gate/thr", 0) * 80 - 80; rng = g("/gate/range", 0) * 57 + 3
            line = f"Gate on: threshold {thr:.0f} dB, range {rng:.0f} dB."
            if thr > -35: out.append(("warn", line + " The threshold is high and may cut quiet notes and word endings."))
            elif rng > 40: out.append(("warn", line + " A deep range can sound chopped. 10 to 20 dB is gentler."))
            else: out.append(("ok", line))
        else: out.append(("info", "Gate is off."))
    base_eq = [(i, m.state.get(f"{base}/eq/{i}/g", 0.5) * 30 - 15) for i in range(1, m.STRIPS[strip][1] + 1)
               if int(m.state.get(f"{base}/eq/{i}/type", 2)) not in (0, 5)]
    for i, gn in base_eq:
        if gn >= 6: out.append(("warn", f"EQ{i} boosts {gn:+.1f} dB. Big boosts raise the risk of feedback."))
    if not m.state.get(f"{base}/eq/on", 1) and any(abs(gn) >= 0.5 for _, gn in base_eq):
        out.append(("warn", "The EQ is switched off, so its settings do nothing."))
    return {"lines": [{"level": l, "text": t} for l, t in out]}

def noise_check(d):
    """Measure the quiet level of a channel with nothing playing, and look for mains hum."""
    strip = d["strip"]; ch = int(strip[2:]) if strip.startswith("ch") else 99
    res = {"lines": []}
    if m.DEMO:
        med, top = -78.0, -71.0
    else:
        if ch > m.CHANNELS: raise ValueError("The noise check works on input channels only.")
        m.state.pop("/meters/1", None); vals = []
        for i in range(100):
            if i % 60 == 0: m.send_raw("/meters", "/meters/1")
            time.sleep(0.05)
            blob = m.state.get("/meters/1", b"")
            if len(blob) >= 4 + 2*ch: vals.append(struct.unpack_from("<h", blob, 4 + 2*(ch-1))[0] / 256)
        vals = [v for v in vals if v > -127]
        if not vals: raise ValueError("No meter reading from the mixer.")
        med, top = float(np.median(vals)), max(vals)
    verdict = ("very quiet" if med < -75 else "fine" if med < -60 else "a little noisy" if med < -50
               else "noisy. Is something still playing, or is the gain very high?")
    res["lines"].append({"level": "ok" if med < -60 else "warn",
                         "text": f"With nothing playing, this input sits at {med:.0f} dBFS (peaks {top:.0f}). That is {verdict}."})
    if m.DEMO or (m.audio["on"] and m.spectrum_avg is not None):
        avg = m.spectrum_avg
        if avg is None and m.DEMO:
            m.analyse(); avg = m.spectrum_avg
        found = []
        binw = m.RATE / m.N
        for base in (50, 60):
            for k in range(1, 5):
                i = int(round(base * k / binw))
                if i + 12 >= len(avg): continue
                around = np.r_[avg[i-10:i-3], avg[i+4:i+11]]
                if avg[i-1:i+2].max() - np.median(around) >= 12: found.append(base * k)
        if m.DEMO: found = [50, 100]
        if found:
            res["lines"].append({"level": "warn", "text": "Hum at " + ", ".join(f"{f} Hz" for f in found) +
                                 ". Check for a ground loop, an unbalanced cable or a dimmer on the same power."})
        else: res["lines"].append({"level": "ok", "text": "No mains hum seen in the listening input."})
    return res

# ---------- room check with pink noise ----------
def pink_loop(seconds=10):
    n = seconds * m.RATE
    spec = np.fft.rfft(np.random.randn(n))
    f = np.fft.rfftfreq(n, 1 / m.RATE); f[0] = f[1]
    x = np.fft.irfft(spec / np.sqrt(f), n)         # an exact loop, so it repeats without a click
    return x / np.sqrt(np.mean(x ** 2))

def bands_of(avg):
    cs, lv = [], []
    for c in 1000 * 2 ** (np.arange(-14, 13) / 3):
        sel = (m.freqs >= c / 2 ** (1/6)) & (m.freqs < c * 2 ** (1/6))
        if not sel.any(): continue
        cs.append(float(c)); lv.append(10 * np.log10((10 ** (avg[sel] / 10)).sum() + 1e-12))
    return np.array(cs), np.array(lv)

def room_result(cs, lv):
    ref = np.median(lv[(cs >= 100) & (cs <= 8000)])
    dev = lv - ref
    rows = []
    for i, (c, dv) in enumerate(zip(cs, dev)):
        nb = np.r_[dev[max(0, i-2):i], dev[i+1:i+3]]
        sharp = dv - nb.mean()
        if dv >= 6 and sharp >= 4:
            rows.append({"f": round(c), "dev": round(float(dv), 1), "kind": "peak",
                         "text": f"{round(c)} Hz is {dv:.0f} dB above the average." + (" This low down it is probably a room mode. Cut it on the main left and right EQ, not on the channels." if c < 300 else " Try a gentle cut on the main EQ."),
                         "cut": {"f": round(c), "g": -round(float(min(6, dv * 0.5)), 1), "q": 4}})
        elif dv <= -8 and sharp <= -4:
            rows.append({"f": round(c), "dev": round(float(dv), 1), "kind": "dip",
                         "text": f"{round(c)} Hz is {-dv:.0f} dB below the average. Do not boost it. A dip like this is usually a cancellation, and moving the speaker or microphone helps more."})
    rows.sort(key=lambda r: -abs(r["dev"]))
    return {"rows": rows[:6], "bands": [{"f": round(c), "dev": round(float(v), 1)} for c, v in zip(cs, dev)]}

def room_run(dev, level):
    room.update(state="running", left=ROOM_SECS + 3, result=None, error=None, cancel=False)
    m.spectrum_avg = None
    stream = None
    try:
        if not m.DEMO:
            buf = pink_loop(); pos = [0]; done = [0]; ramp = 3 * m.RATE
            def cb(out, frames, t, status):
                idx = (pos[0] + np.arange(frames)) % len(buf); pos[0] += frames
                r = np.minimum(1, (done[0] + np.arange(frames)) / ramp); done[0] += frames
                out[:] = np.clip(buf[idx] * r * 10 ** (level / 20), -1, 1)[:, None]
            stream = m.sd.OutputStream(device=dev, channels=1, samplerate=m.RATE, callback=cb); stream.start()
        t0 = time.time()
        while time.time() - t0 < ROOM_SECS + 3 and not room["cancel"]:
            m.analyse(); room["left"] = max(0, round(ROOM_SECS + 3 - (time.time() - t0))); time.sleep(0.2)
    except Exception as e:
        room["error"] = str(e)
    finally:
        if stream:
            try: stream.stop(); stream.close()
            except Exception: pass
    if room["error"] or room["cancel"] or m.spectrum_avg is None:
        room.update(state="idle", left=0); return
    if m.DEMO:
        cs = 1000 * 2 ** (np.arange(-14, 13) / 3)
        lv = -40 + np.random.randn(len(cs)) * 0.6; lv[np.argmin(abs(cs - 63))] += 9; lv[np.argmin(abs(cs - 250))] += 7; lv[np.argmin(abs(cs - 125))] -= 10
    else: cs, lv = bands_of(m.spectrum_avg)
    room.update(state="done", left=0, result=room_result(cs, lv))

def room_start(d):
    if room["state"] == "running": raise ValueError("The room check is already running.")
    if not m.DEMO:
        if not m.audio["on"]: raise ValueError("Start listening first, using a measurement microphone placed where the audience sits.")
    level = max(-60.0, min(-15.0, float(d.get("level", -35))))
    threading.Thread(target=room_run, args=(d.get("device"), level), daemon=True).start()
    return {}

def room_stop(d): room["cancel"] = True; return {}

def out_devices(d):
    found = m.sd.query_devices() if m.sd else []
    return {"devices": [(i, x["name"]) for i, x in enumerate(found) if x["max_output_channels"]]}

# ---------- saved sounds ----------
def keys():
    out = [a for s in m.STRIPS for a in m.params(s) + dyn_keys(s)]
    return out + [f"/headamp/{i:02}/gain" for i in range(1, MICS + 1)]

def save_file(name):
    name = re.sub(r"[^\w -]", "", name or "").strip()
    if not name: raise ValueError("Type a name for this sound.")
    return SAVES / (name + ".json")

def load_file(name):
    p = save_file(name)
    if not p.exists(): raise ValueError("There is no saved sound called " + name)
    return json.loads(p.read_text())

def save(d):
    path = save_file(d["name"])
    for a in keys(): m.send(a); time.sleep(0.003)
    time.sleep(0.4 if not m.DEMO else 0)
    SAVES.mkdir(exist_ok=True)
    path.write_text(json.dumps({"model": m.MODEL, "notes": d.get("notes", ""), "types": d.get("types", {}),
                                "date": time.strftime("%Y-%m-%d %H:%M"),
                                "mixer": {a: m.state[a] for a in keys() if a in m.state}}, indent=1))
    return {"count": len(json.loads(path.read_text())["mixer"])}

def describe(v, strip):
    """Plain-language list of one strip's settings from a saved sound."""
    base, bands = m.STRIPS[strip]; out = []
    if strip.startswith("ch"):
        n = int(strip[2:]); gk = f"/headamp/{n:02}/gain"
        if n <= MICS and gk in v: out.append(f"Gain {v[gk]*72-12:.1f} dB")
        if v.get(base + "/preamp/hpon"): out.append(f"Low cut {20 * 20 ** v.get(base + '/preamp/hpf', 0):.0f} Hz")
    eq_on = v.get(base + "/eq/on", 1)
    for i in range(1, bands + 1):
        p = f"{base}/eq/{i}"; kind = int(v.get(p + "/type", 2)); f = m.x_to_f(v.get(p + "/f", 0.5))
        g = v.get(p + "/g", 0.5) * 30 - 15; q = 10 * (0.3/10) ** v.get(p + "/q", 0.5)
        if kind in (0, 5):
            if (kind == 0 and f > 25) or (kind == 5 and f < 18000): out.append(f"EQ{i}: {TYPE_NAMES[kind]} {f:.0f} Hz")
        elif abs(g) >= 0.5: out.append(f"EQ{i}: {TYPE_NAMES.get(kind, 'Band')} {f:.0f} Hz, {g:+.1f} dB, Q {q:.1f}")
    if out and not eq_on: out.append("(EQ switched off)")
    if strip.startswith("ch"):
        if v.get(base + "/dyn/on"):
            out.append(f"Compressor {v.get(base+'/dyn/thr',0)*60-60:.0f} dB, {RATIOS[max(0, min(11, int(v.get(base+'/dyn/ratio', 3))))]:g}:1")
        if v.get(base + "/gate/on"):
            out.append(f"Gate {v.get(base+'/gate/thr',0)*80-80:.0f} dB, range {v.get(base+'/gate/range',0)*57+3:.0f} dB")
    return out

def view(d):
    data = load_file(d["name"]); lines = describe(data["mixer"], d["strip"])
    return {"notes": data["notes"], "types": data["types"], "text": " | ".join(lines) or "Flat EQ, nothing else set"}

def saved(d):
    SAVES.mkdir(exist_ok=True)
    return {"names": sorted(p.stem for p in SAVES.glob("*.json"))}

def compare(d):
    a, b = load_file(d["a"]), load_file(d["b"])
    rows = []
    for s, (base, _) in m.STRIPS.items():
        ta, tb = describe(a["mixer"], s), describe(b["mixer"], s)
        if ta != tb:
            name = a["mixer"].get(base + "/config/name") or b["mixer"].get(base + "/config/name") or s
            rows.append({"strip": s, "name": name, "a": " | ".join(ta) or "Flat", "b": " | ".join(tb) or "Flat"})
    s = d.get("strip") if d.get("strip") in m.STRIPS else "ch01"
    ga = lambda v: (lambda k, dflt: v.get(k, dflt))
    return {"rows": rows, "curves": {"a": r1(eq_curve(s, ga(a["mixer"]))), "b": r1(eq_curve(s, ga(b["mixer"])))},
            "same": not rows}

def apply_saved(d):
    data = load_file(d["name"])
    if data["model"] != m.MODEL: raise ValueError("That sound was saved on a " + data["model"])
    allowed = set(keys()); only = m.STRIPS[d["only"]][0] + "/" if d.get("only") else None
    count, undo_list = 0, []
    with writing(d):
        for a, v in data["mixer"].items():
            if a not in allowed: continue
            if only and not a.startswith(only): continue
            if "/headamp/" in a and not d.get("gains"): continue
            if not d.get("faders") and "/mix/" in a: continue
            undo_list.append((a, m.state.get(a))); m.send(a, v); count += 1; time.sleep(0.003)
        if undo_list: m.history.append(undo_list)
    return {"count": count, "notes": data["notes"], "types": data["types"]}

def export(d):
    """A one-page summary of a saved sound that can be printed from the browser."""
    import html
    data = load_file(d["name"]); v = data["mixer"]; rows = []
    for s, (base, _) in m.STRIPS.items():
        lines = describe(v, s)
        name = v.get(base + "/config/name") or ""
        if lines or name:
            kind = data["types"].get(s, "")
            rows.append(f"<tr><td>{html.escape(s)}</td><td>{html.escape(str(name))}</td><td>{html.escape(kind)}</td><td>{html.escape(' | '.join(lines) or 'Flat')}</td></tr>")
    page = (f"<!doctype html><meta charset=utf-8><title>{html.escape(d['name'])}</title>"
            "<style>body{font:13px system-ui,sans-serif;margin:24px;color:#111}h1{margin:0 0 4px}td,th{border:1px solid #bbb;padding:4px 6px;text-align:left;vertical-align:top}"
            "table{border-collapse:collapse;width:100%;margin-top:12px}@page{size:A4;margin:12mm}</style>"
            f"<h1>{html.escape(d['name'])}</h1><div>{html.escape(data['model'])} - saved {html.escape(data.get('date', ''))}</div>"
            f"<p><b>Notes:</b> {html.escape(data['notes'] or '-')}</p>"
            "<table><tr><th>Strip</th><th>Name</th><th>Type</th><th>Settings</th></tr>" + "".join(rows) + "</table>")
    return {"html": page}

m.send_raw = lambda a, v: m.sock.sendto(m.encode(a, v), (m.MIXER, 10024))
import base64

def mic_pcm(d):
    """Audio from the browser's microphone (16-bit, base64). Feeds the same analysis as a sound card."""
    x = np.frombuffer(base64.b64decode(d["pcm"]), dtype="<i2").astype(np.float64) / 32768
    rate = float(d.get("rate") or m.RATE)
    if abs(rate - m.RATE) > 1:                              # Safari may not give 48 kHz
        n = int(len(x) * m.RATE / rate)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    fresh = not m.audio["on"] or time.time() - istate.get("pcm_t", 0) > 2
    istate["pcm_t"] = time.time()
    if fresh:                                               # a fresh start: forget the last session's audio
        m.audio["buf"] = np.zeros(m.N); istate["rms"] = []; istate["hits"] = {}; istate["last"] = 0.0
    m.audio["buf"] = np.concatenate((m.audio["buf"], x))[-m.N:]
    m.audio["on"] = True
    return {}

def mic_stop(d):
    m.audio["on"] = False
    return {}

def mic_mac(d):
    """Use this computer's own default microphone (for when the phone's browser blocks its microphone)."""
    dev = d.get("device")
    m.start_audio(None if dev is None else int(dev), int(d.get("channel") or 0))
    return {}

m.EXTRA.update({
    "/api/pcm": mic_pcm, "/api/issuesclear": issues_clear, "/api/micstop": mic_stop, "/api/micmac": mic_mac,
    "/api/live": live, "/api/preview": preview, "/api/ringmode": ringmode, "/api/gain": gain_check,
    "/api/gainset": gain_set, "/api/applycuts": apply_cuts, "/api/undo2": undo,
    "/api/inspect": inspect, "/api/noise": noise_check, "/api/roomstart": room_start, "/api/roomstop": room_stop,
    "/api/outdevs": out_devices, "/api/save": save, "/api/view": view, "/api/saved": saved,
    "/api/compare": compare, "/api/applysaved": apply_saved, "/api/export": export})

m.PAGE = r"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name=apple-mobile-web-app-capable content=yes><meta name=mobile-web-app-capable content=yes><meta name=apple-mobile-web-app-title content="Sound Check"><meta name=apple-mobile-web-app-status-bar-style content=black-translucent><meta name=theme-color content="#161b20">
<title>Sound Check</title><style>
:root{--bg:#161b20;--panel:#1f262c;--panel2:#2a333a;--line:#38434b;--ink:#edf1f2;--mut:#93a1ab;--teal:#5fc6b8;--hot:#ff6b5e;--amber:#ffb454;--vio:#b79cff;--tape:#e9dfa8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.4 system-ui,-apple-system,sans-serif;-webkit-text-size-adjust:100%}
button,select,input{font:inherit;font-size:14px;min-height:34px;padding:5px 10px;border-radius:6px;border:1px solid var(--line);background:var(--panel2);color:var(--ink);cursor:pointer;touch-action:manipulation}
button:hover,select:hover{border-color:#5a6a75}input[type=text],input[type=number]{cursor:text}
input[type=checkbox]{min-height:0;width:18px;height:18px;padding:0;vertical-align:middle;accent-color:var(--teal)}
button.pri{background:var(--teal);color:#0d1517;border-color:var(--teal);font-weight:600}
.hot{background:var(--hot);color:#111;border-color:var(--hot)}.on{background:#285650;border-color:var(--teal)}
.mute{color:var(--mut);font-size:13px}.ok{color:var(--teal)}.warn{color:var(--amber)}
#top{position:sticky;top:0;z-index:5;display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:10px 14px;padding-top:max(10px,env(safe-area-inset-top));padding-left:max(14px,env(safe-area-inset-left));padding-right:max(14px,env(safe-area-inset-right));background:rgba(22,27,32,.94);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);border-bottom:1px solid var(--line)}
#top b{font-size:17px;letter-spacing:.2px}#dot{font-size:12px;color:var(--mut)}#dot:before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;background:currentColor;margin-right:6px}
.sp{flex:1}.sw{display:flex;align-items:center;gap:6px;font-size:14px;cursor:pointer;padding:4px 8px;border:1px solid var(--line);border-radius:6px;background:var(--panel2)}
main{padding:14px;padding-left:max(14px,env(safe-area-inset-left));padding-right:max(14px,env(safe-area-inset-right));padding-bottom:max(30px,env(safe-area-inset-bottom))}
#msg{color:var(--tape);min-height:1.4em;margin:0 0 8px}#bad{display:none;background:#7a2a24;padding:8px 12px;border-radius:8px;margin-bottom:10px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin-bottom:14px}
.panel h3,details.panel summary{margin:0 0 8px;font-size:13px;font-weight:700;letter-spacing:.8px;text-transform:uppercase;color:var(--mut)}
details.panel summary{cursor:pointer;margin:0;list-style:none}details.panel summary:before{content:"\25B8  "}details[open].panel summary:before{content:"\25BE  "}details[open].panel summary{margin-bottom:8px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0}
.hbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}.seg button{border:0;border-radius:0;border-right:1px solid var(--line)}.seg button:last-child{border-right:0}
.ctl{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--mut)}
#pk{margin-left:auto;font-variant-numeric:tabular-nums;color:var(--tape);font-weight:600}
.stage{position:relative}
canvas{display:block;width:100%;background:#10151a;border-radius:8px}
#cv{height:clamp(320px,58vh,720px);cursor:crosshair;touch-action:pan-y}#cv2{height:170px;margin-top:10px}
#place{min-height:1.3em;margin-top:6px;font-variant-numeric:tabular-nums;color:var(--ink);font-size:13px}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--mut);margin-top:4px}.legend i{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:5px;vertical-align:middle}
#bandrow{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}
.chip{display:inline-flex;align-items:center;gap:6px;padding:4px 10px 4px 5px;border:1px solid #6b6a4d;border-radius:99px;background:#2b2c22;font-size:13px;font-variant-numeric:tabular-nums}
.chip i{display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:50%;background:var(--tape);color:#222;font:700 12px system-ui}
.chip.off{border-color:var(--line);background:transparent;color:var(--mut)}.chip.off i{background:transparent;border:1px solid #55626b;color:var(--mut)}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:14px;align-items:start}
#meters{display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:5px}
.mt{background:var(--panel2);border-radius:6px;padding:4px 7px;font-size:12px;overflow:hidden;white-space:nowrap}
.mt i{display:block;height:6px;background:#161a1e;margin-top:3px;border-radius:3px;overflow:hidden}.mt b{display:block;height:6px;width:0}
.mt.clip{outline:2px solid var(--hot)}.mt .cl{color:var(--hot);font-weight:700}
.card{background:var(--panel2);border-radius:8px;padding:9px 12px;margin:6px 0}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border-bottom:1px solid var(--line);padding:5px 6px;text-align:left;vertical-align:top}
.tag{display:inline-block;padding:1px 7px;border-radius:4px;font-size:11px;font-weight:700;margin-right:8px;color:#111}
.tag.cut{background:var(--vio)}.tag.boost{background:var(--teal)}.tag.hpf{background:var(--tape)}
body.miconly #chs,body.miconly #srcNote,body.miconly .sw,body.miconly #bUndo,body.miconly #cv2,body.miconly #eqHead,body.miconly #chkPanel,body.miconly #eqNote,body.miconly .row:has([onclick=gain\(\)]),body.miconly #meters .mt:not(:first-child),body.miconly #bandrow,body.miconly [onclick^="ch.selectedIndex"]{display:none!important}
#bMic.on{background:#c0392b;border-color:#c0392b;color:#fff}
#chs{flex-basis:100%;display:flex;gap:6px;overflow-x:auto;padding:2px 0 4px;scrollbar-width:thin;-webkit-overflow-scrolling:touch}
#chs button{flex:0 0 auto;display:flex;align-items:center;gap:7px;white-space:nowrap;padding:5px 12px 5px 6px}
#chs button .num{display:inline-flex;align-items:center;justify-content:center;min-width:22px;height:22px;padding:0 4px;border-radius:11px;background:#3a4650;font:700 12px system-ui;color:#dfe7ec}
#chs button.sel{background:var(--teal);color:#0d1517;border-color:var(--teal);font-weight:600}#chs button.sel .num{background:#0d1517;color:var(--teal)}
#chs button.clip{outline:2px solid var(--hot)}#chs .gap{flex:0 0 10px}#srcNote{flex-basis:100%;margin-top:-4px}#srcNote:empty{display:none}
@media (pointer:coarse){button,select,input{font-size:16px;min-height:44px}input[type=checkbox]{min-height:0}}
@media (max-width:700px){main{padding:10px}.panel{padding:10px}#cv{height:clamp(280px,46vh,520px)}.card button{width:100%;margin-top:6px}td,th{padding:4px 3px}#top{position:static;gap:6px}#top select,#top input,#top button{min-height:40px;font-size:15px}.hbar{gap:6px}#pk{margin-left:0;width:100%}}
</style>
<div id=top><b>Sound Check</b><span id=dot>connecting</span>
<select id=ch hidden></select><select id=shape title="What this channel is. Chosen from the channel name; change it if it is wrong."><option value=vocal>Lead vocal<option value=backing>Backing vocal<option value=speech>Speech<option value=kick>Kick drum<option value=snare>Snare<option value=toms>Toms<option value=hihat>Hi-hat<option value=overheads>Overheads<option value=percussion>Percussion<option value=bass>Bass<option value=guitar>Electric guitar<option value=acoustic>Acoustic guitar<option value=keys>Keys<option value=piano>Piano<option value=organ>Organ<option value=synth>Synth<option value=accordion>Accordion<option value=strings>Strings<option value=violin>Violin<option value=cello>Cello<option value=banjo>Banjo / mandolin<option value=brass>Brass<option value=trumpet>Trumpet<option value=sax>Saxophone<option value=woodwind>Flute / clarinet<option value=harmonica>Harmonica<option value=choir>Choir<option value=room>Room / ambient mic<option value=track>Backing track / playback<option value=fx>FX return<option value=full>Full mix</select>
<select id=dev title="Audio input"></select><label class=ctl>Input <input id=inp type=number min=1 value=1 style=width:4em></label>
<button class=pri onclick=check()>Check this channel (10 s)</button><button id=bMic onclick=micToggle() title="Use this device's microphone instead of the mixer, for a quick sound check">&#127908; Listen with this device's mic</button><select id=micSel title="Microphone in this browser: the built-in one, or a USB mic you plug in" hidden></select><span id=micLvl class=mute></span><button onclick="ch.selectedIndex=(ch.selectedIndex+1)%ch.length;pick()">Next channel</button>
<span class=sp></span><button id=bUndo onclick=undo() style="display:none">Undo last change</button><label class=sw title="Off: this app only reads from the mixer"><input type=checkbox id=allow onchange=sync()> Allow changes</label>
<div id=chs></div><div id=srcNote class=mute></div></div>
<main>
<div id=bad></div><div id=msg></div>
<section class=panel>
<div class=hbar>
<div class=seg><button id=bLine class=on onclick="mode='line';sync()">Line</button><button id=bBars onclick="mode='bars';sync()">1/3 oct bars</button><button id=bCurve onclick="mode='curve';sync()">1/3 oct curve</button></div>
<label class=ctl>Smoothing <select id=sm onchange="smoothOct=+this.value;draw()"><option value=0>Off<option value=0.0833 selected>1/12 oct<option value=0.1667>1/6 oct<option value=0.3333>1/3 oct</select></label>
<label class=ctl>Show <select id=srs onchange="series=this.value;draw()"><option value=live>Live<option value=avg>Average<option value=both>Both</select></label>
<label class=ctl>Range <select id=scl onchange="scaleSel=this.value;draw()"><option value=100>0 to -100 dB<option value=80>0 to -80 dB<option value=60>0 to -60 dB<option value=auto>Auto fit</select></label>
<button id=bPeak onclick="peakOn=!peakOn;peak=[];sync()">Peak hold</button><button id=bFreeze onclick="frozen=!frozen;sync()">Freeze</button>
<span id=pk></span></div>
<div class=stage><canvas id=cv></canvas></div>
<div id=place class=mute>Move over the graph, or touch it, to read a frequency and level.</div>
<div class=legend><span><i style="background:#5fc6b8"></i>Live</span><span><i style="background:#ffb454"></i>Average</span><span><i style="background:repeating-linear-gradient(90deg,#fff 0 6px,transparent 6px 11px)"></i>Target</span><span><i style="background:#b79cff"></i>After the suggested changes</span><span><i style="background:#ff6b5e"></i>Ringing</span></div>
<div id=eqHead><h3 style="margin-top:14px">EQ bands on this channel</h3></div>
<div id=bandrow></div>
<canvas id=cv2></canvas>
<div id=eqNote class=mute style="margin-top:4px">Yellow: the mixer's EQ now. Purple: with the suggested changes added. The numbered circles mark each EQ band, and are the same on the graph above.</div>
</section>
<section class=panel id=issPanel><h3>Problems found while listening</h3>
<div class=row><button onclick=issClear()>Clear list</button><button onclick=issSave()>Save list (.txt)</button><span class=mute>Feedback, clipping, hum, hiss, rumble, crackle and a silent or very quiet microphone are noted here with the time they started.</span></div>
<div id=iss class=mute>Nothing found yet.</div></section>
<div class=cols>
<div>
<section class=panel><h3>Suggestions</h3>
<div class=row><button onclick=gain()>Auto gain (8 s)</button><span id=gn></span></div><div id=sug><span class=mute>Press Check this channel, then play or sing for 10 seconds.</span></div></section>
<section class=panel id=chkPanel><h3>Channel checks</h3>
<div class=row><button onclick=inspectCh()>Compressor, gate and low cut</button><button onclick=noise()>Noise floor (5 s, nothing playing)</button></div><div id=chk></div></section>
</div>
<div>
<section class=panel><h3>Levels</h3><div id=meters></div><div class=mute style="margin-top:6px">Red outline: this input touched -1 dBFS in the last 30 seconds. Lower its gain.</div></section>
<section class=panel><h3>Feedback</h3>
<div class=row><button id=bRing onclick=ringmode()>Ring-out mode (more sensitive)</button><span class=mute>Start it, then raise the monitor slowly. The log keeps what rang first.</span></div>
<div id=fb class=row></div><div id=rlog></div></section>
</div></div>
<details class=panel><summary>Room check with pink noise</summary>
<div class=mute>Plays pink noise through the PA, so warn people first. Put a measurement microphone where the audience sits, start listening with Check this channel, and keep the fader down until you hear it at a safe level.</div>
<div class=row><select id=odev></select><label class=ctl>Level <input id=olev type=number min=-60 max=-15 value=-35 style=width:4.5em> dB</label>
<button id=bRoom onclick=room()>Start room check (30 s)</button></div><div id=rm></div></details>
<details class=panel><summary>Saved sounds</summary>
<div class=row><input type=text id=nm placeholder="Friday band"><input type=text id=nt placeholder="Notes: venue, mics"><button onclick=save()>Save</button></div>
<div class=row><select id=list></select><button onclick=show()>Show settings for this channel</button><button onclick=exportIt()>Export one page</button></div>
<div class=row><select id=lb></select><button onclick=compare()>Compare with the one above</button></div><div id=cmp></div>
<div class=row id=wr style=display:none>
<button onclick=applySaved(false)>Load this channel from the saved sound</button><button onclick=applySaved(true)>Load every channel</button>
<label class=ctl><input type=checkbox id=gf> include faders</label><label class=ctl><input type=checkbox id=gg> include preamp gains</label>
<button onclick=undo()>Undo last change</button></div>
<div class=mute>Loading a sound and undo need Allow changes (top right).</div></details>
</main>
<script>
let types={},cuts=[],preview=[],mode='line',peakOn=false,peak=[],frozen=false,last=null,lastLive=null,busy=false,busy2=false,timer,seen='',ringOn=false,meterHold={},rmBtn=0,cmpData=null;
const $=id=>document.getElementById(id),say=t=>msg.textContent=t;
async function api(p,b){const r=await fetch('/api/'+p,b&&{method:'POST',headers:{'X-Stagehand':'1'},body:JSON.stringify(b)});
const j=await r.json();if(j.error){say(j.error);throw j.error}return j}
const A=o=>Object.assign({allow:allow.checked},o);
function el(tag,text,cls){const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e}
function sync(){bLine.className=mode=='line'?'on':'';bBars.className=mode=='bars'?'on':'';bCurve.className=mode=='curve'?'on':'';bPeak.className=peakOn?'on':'';bFreeze.className=frozen?'on':'';
wr.style.display=allow.checked?'flex':'none';bUndo.style.display=allow.checked?'':'none';draw();render()}
function lines(box,list){box.textContent='';for(const l of list){const d=el('div',l.text,'card '+l.level);box.append(d)}}
// ----- tone advice -----
const GUESS=[[/kick|bass ?drum|\bbd\b/i,'kick'],[/snare|\bsn\b/i,'snare'],[/\btoms?\b|floor/i,'toms'],[/hi-?hat|\bhh\b|\bhats?\b/i,'hihat'],[/overhead|\boh\b/i,'overheads'],
[/perc|conga|bongo|cajon|shaker|tamb/i,'percussion'],[/acoustic|\bac\b|\bag\b/i,'acoustic'],[/bass|\bbs\b/i,'bass'],[/guitar|\bgtr\b|\beg\b/i,'guitar'],
[/piano|\bpno\b|rhodes|wurli/i,'piano'],[/organ|hammond|\bb3\b/i,'organ'],[/synth|\bpad\b|\bmoog\b/i,'synth'],[/accordion/i,'accordion'],[/keys|\bkb\b|keyboard/i,'keys'],[/violin|fiddle|viola/i,'violin'],[/cello/i,'cello'],[/string/i,'strings'],[/banjo|mandolin|ukulele|\buke\b/i,'banjo'],[/trumpet|\btpt\b|trombone|\btbn\b/i,'trumpet'],[/\bsax|saxophone/i,'sax'],[/flute|clarinet|oboe|bassoon|recorder|whistle/i,'woodwind'],[/brass|horn/i,'brass'],[/harmonica|mouth ?harp/i,'harmonica'],[/choir|chorus|gospel/i,'choir'],[/\broom\b|ambient|crowd|audience/i,'room'],[/track|playback|\bpb\b|\bclick\b|laptop|\bdj\b|\bcd\b/i,'track'],[/backing|\bbv|bgv|harmony|choir/i,'backing'],
[/speech|talk|pastor|\bmc\b|podium|lectern|presenter|announce/i,'speech'],[/vox|vocal|singer|lead|\bmic\b/i,'vocal'],[/\bfx\b|reverb|delay|echo/i,'fx'],[/main|\blr\b|master|\bmix\b/i,'full']];
function guessSource(name){for(const [r,v] of GUESS)if(r.test(name))return v;return null}
let chSig='';
function buildStrip(scroll){const opts=[...ch.options],sig=opts.map(o=>o.value+':'+o.text).join('|');
if(sig!==chSig){chSig=sig;chs.textContent='';let prev='';
for(const o of opts){const m=/^ch(\d+)$/.exec(o.value),grp=m?'ch':'other';if(prev&&grp!==prev)chs.append(el('span','','gap'));prev=grp;
const b=el('button',null);b.dataset.id=o.value;let label=o.text;
if(label==o.value)label=m?'':o.value=='lr'?'LR':o.value.replace(/^bus(\d)/,'Bus $1').replace(/^fx(\d)/,'FX $1');b.title=o.value;
if(m){b.append(el('span',String(+m[1]),'num'));if(label)b.append(document.createTextNode(label))}else b.append(document.createTextNode(label));
b.onclick=()=>{ch.value=o.value;pick(true)};chs.append(b)}}
for(const b of chs.querySelectorAll('button'))b.classList.toggle('sel',b.dataset.id==ch.value);
const s=chs.querySelector('.sel');if(s&&scroll)chs.scrollLeft=s.offsetLeft-chs.clientWidth/2+s.clientWidth/2}
function pick(scroll){clearTimeout(timer);gn.textContent='';
const nm0=ch.selectedIndex>=0?ch.options[ch.selectedIndex].text:'';
if(types[ch.value]){shape.value=types[ch.value];srcNote.textContent=''}
else{const g=guessSource(nm0);if(g){shape.value=g;srcNote.textContent='Source set to '+shape.options[shape.selectedIndex].text+' from the channel name. Change it above if that is wrong.'}else srcNote.textContent=''}
cuts=[];preview=[];sug.textContent='';chk.textContent='';buildStrip(scroll!==false);api('select',{strip:ch.value})}
document.addEventListener('keydown',e=>{if(/INPUT|SELECT|TEXTAREA/.test((e.target.tagName||'')))return;
if(e.key=='ArrowRight'||e.key=='ArrowLeft'){ch.selectedIndex=(ch.selectedIndex+(e.key=='ArrowRight'?1:ch.length-1))%ch.length;pick(true)}})
ch.onchange=()=>pick(true);shape.onchange=()=>types[ch.value]=shape.value;
let mic=null,micMacOn=false;
function micMac(){return micMacOn||document.body.classList.contains('miconly')&&micLvl.textContent=='Mac mic'}
function f2i(x){const o=new Int16Array(x.length);for(let i=0;i<x.length;i++){const v=Math.max(-1,Math.min(1,x[i]));o[i]=v<0?v*32768:v*32767}return o}
function b64(i16){const u=new Uint8Array(i16.buffer);let s='';for(let i=0;i<u.length;i+=0x8000)s+=String.fromCharCode.apply(null,u.subarray(i,i+0x8000));return btoa(s)}
function micUi(on){bMic.classList.toggle('on',on);bMic.textContent=on?'Stop listening (mic)':'\u{1F3A4} Listen with this device\'s mic';if(!on)micLvl.textContent=''}
async function listMics(){
if(window.SC_DEMO){micSel.innerHTML='<option value=d1>Built-in microphone<option value=d2>USB microphone (demo)';micSel.hidden=false;return}
if(!navigator.mediaDevices||!navigator.mediaDevices.enumerateDevices){micSel.hidden=true;return}
let list=[];try{list=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind=='audioinput'&&d.deviceId!='communications')}catch(e){}
const keep=micSel.value;micSel.innerHTML='';let n=0;
for(const d of list){n++;micSel.add(new Option(d.label||(d.deviceId=='default'?'Default microphone':'Microphone '+n),d.deviceId))}
if([...micSel.options].some(o=>o.value==keep))micSel.value=keep;micSel.hidden=list.length<2&&!list.some(d=>d.label)}
if(navigator.mediaDevices&&navigator.mediaDevices.addEventListener)navigator.mediaDevices.addEventListener('devicechange',listMics);
listMics();
micSel.onchange=async()=>{if(mic){await stopMic();micToggle()}};
async function stopMic(){if(!mic)return;const k=mic;mic=null;try{k.proc.disconnect();k.src.disconnect();k.st.getTracks().forEach(t=>t.stop());k.ac.close()}catch(e){}micUi(false);await api('micstop',{});say('Microphone off.')}
async function micToggle(){
if(mic||window.SC_MIC_FAKE){if(window.SC_MIC_FAKE){window.SC_MIC_FAKE=false;micUi(false);say('Microphone off.');return}return stopMic()}
if(window.SC_DEMO){window.SC_MIC_FAKE=true;micUi(true);micLvl.textContent='demo';say('Demo: on a real device this uses the microphone. Now press Check this channel.');return}
if(!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia){
 say('This browser blocks the microphone on a plain http address. Using the Mac\'s sound input instead (pick it in the list). To use this phone\'s microphone, use the iPhone/iPad app.');
 try{await api('micmac',{device:dev.value===''?null:+dev.value,channel:inp.value-1});await api('reset',{});micUi(false);micLvl.textContent='Mac mic';micMacOn=true;say('Listening with the Mac\'s microphone. Make some sound, then press Check this channel.')}catch(e){say('Could not start the microphone: '+e.message)}
 return}
let st;try{st=await navigator.mediaDevices.getUserMedia({audio:Object.assign({echoCancellation:false,noiseSuppression:false,autoGainControl:false,channelCount:1},micSel.value&&!micSel.hidden?{deviceId:{exact:micSel.value}}:{})})}
catch(e){say('The microphone was not allowed. Allow it in the browser (or in System Settings > Privacy & Security > Microphone), then try again.');return}
listMics();   // names are only available once the microphone is allowed
let ac;try{ac=new (window.AudioContext||window.webkitAudioContext)({sampleRate:48000})}catch(e){ac=new (window.AudioContext||window.webkitAudioContext)()}
if(ac.state=='suspended')await ac.resume();
const src=ac.createMediaStreamSource(st),proc=ac.createScriptProcessor(4096,1,1);let inflight=0;
proc.onaudioprocess=e=>{const x=e.inputBuffer.getChannelData(0);let s2=0;for(let i=0;i<x.length;i+=8)s2+=x[i]*x[i];
 const db=10*Math.log10(s2/(x.length/8)+1e-12);micLvl.textContent='mic '+Math.round(db+3)+' dB';
 if(inflight>3)return;inflight++;api('pcm',{rate:ac.sampleRate,pcm:b64(f2i(x))}).finally(()=>inflight--)};
src.connect(proc);proc.connect(ac.destination);mic={ac,st,src,proc};micUi(true);await api('reset',{});
say('Listening with this device\'s microphone. Make some sound, then press Check this channel.')}
async function check(){pick();if(!mic&&!window.SC_MIC_FAKE&&!micMac())await api('listen',{device:+dev.value,channel:inp.value-1});await api('reset',{});say('Play or sing now...');
timer=setTimeout(async()=>{cuts=(await api('suggest',{target:shape.value})).cuts;say(cuts.length?'Suggestions are below and marked on the graph.':'Sounds balanced. No changes suggested.');
preview=(await api('preview',{cuts})).curve;render()},10000)}
function render(){sug.textContent='';for(const c of cuts){const d=el('div',null,'card');d.append(el('span',c.kind=='hpf'?'Low cut':c.kind=='boost'?'Boost':'Cut','tag '+c.kind));
d.append(el('b',c.kind=='hpf'?'High-pass at '+c.f+' Hz':(c.kind=='boost'?'Boost ':'Cut ')+c.f+' Hz by '+Math.abs(c.g)+' dB (Q '+c.q+')'));
d.append(el('div',c.why,'mute'));
if(allow.checked&&c.kind=='cut'){const b=el('button','Apply this cut');b.onclick=()=>api('applycuts',A({strip:ch.value,cuts:[c]})).then(j=>say('Applied '+j.count+' cut to '+ch.value));d.append(b)}
sug.append(d)}
if(allow.checked&&cuts.some(c=>c.kind=='cut')){const b=el('button','Apply all cuts','hot');b.onclick=()=>api('applycuts',A({strip:ch.value,cuts})).then(j=>say('Applied '+j.count+' cut(s) to '+ch.value));sug.append(b)}}
async function gain(){gn.textContent='';say('Play or sing as loud as you will in the show...');const j=await api('gain',{strip:ch.value});
say('Peak '+j.peak+' dB. Gain is '+j.now+' dB. Try '+j.new+' dB.');gn.textContent='';
if(allow.checked){const b=el('button','Set gain to '+j.new+' dB');b.onclick=()=>api('gainset',A({strip:ch.value,gain:j.new})).then(r=>say('Gain set to '+r.gain+' dB'));gn.append(b)}}
async function inspectCh(){chk.textContent='';lines(chk,(await api('inspect',{strip:ch.value,target:shape.value})).lines)}
async function noise(){say('Keep everything quiet for 5 seconds...');const j=await api('noise',{strip:ch.value});say('');lines(chk,j.lines)}
// ----- feedback -----
async function ringmode(){ringOn=!ringOn;bRing.className=ringOn?'on':'';await api('ringmode',{on:ringOn});say(ringOn?'Ring-out mode on. Raise the monitor slowly.':'Ring-out mode off.')}
function ringLog(list){rlog.textContent='';if(!list.length)return;const t=el('table');t.innerHTML='<tr><th>Frequency</th><th>Peak level</th><th>Rang for</th><th>First seen</th><th></th></tr>';
for(const r of list){const tr=el('tr');for(const v of[r.f+' Hz',r.db+' dB',r.secs+' s','+'+r.t+' s'])tr.append(el('td',v));
const td=el('td');if(allow.checked){const b=el('button','Cut');b.onclick=()=>api('applycuts',A({strip:ch.value,cuts:[{f:r.f,g:-6,q:8}]})).then(j=>say('Cut '+r.f+' Hz on '+ch.value));td.append(b)}tr.append(td);t.append(tr)}rlog.append(t)}
// ----- problems found -----
let issList=[];
function issShow(list){issList=list;iss.textContent='';if(!list.length){iss.className='mute';iss.textContent=(mic||window.SC_MIC_FAKE)?'Nothing wrong so far. Listening...':'Nothing found yet.';return}
iss.className='';const t=el('table');t.innerHTML='<tr><th>Problem</th><th>What to do</th><th>Started</th><th>Lasted</th><th>Now</th></tr>';
for(const r of list){const tr=el('tr');tr.append(el('td',r.title));tr.append(el('td',r.detail));tr.append(el('td','+'+r.t+' s'));tr.append(el('td',r.secs+' s'));
const n=el('td',r.now?'happening':'stopped');n.style.color=r.now?'#ff6b5e':'#8795a0';tr.append(n);t.append(tr)}iss.append(t)}
async function issClear(){await api('issuesclear',{});issShow([])}
function issSave(){if(!issList.length){say('Nothing to save yet.');return}
const lines=['Sound Check: problems found','Saved '+new Date().toLocaleString(),'',...issList.map(r=>'+'+r.t+' s  '+r.title+' (lasted '+r.secs+' s, '+(r.now?'still happening':'stopped')+')\n    '+r.detail)];
const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([lines.join('\n')],{type:'text/plain'}));a.download='SoundCheck-problems.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)}
// ----- room -----
async function room(){const s=lastLive&&lastLive.room.state;
if(s=='running'){await api('roomstop',{});return}
if(rmBtn==0){rmBtn=1;bRoom.textContent='Tap again to play pink noise through the PA';bRoom.className='hot';setTimeout(()=>{rmBtn=0;if(!(lastLive&&lastLive.room.state=='running')){bRoom.textContent='Start room check (30 s)';bRoom.className=''}},6000);return}
rmBtn=0;await api('roomstart',{device:odev.value?+odev.value:null,level:+olev.value});say('Room check running...')}
function roomShow(r){if(r.state=='running'){bRoom.textContent='Stop ('+r.left+' s left)';bRoom.className='hot';rm.textContent='';return}
if(rmBtn==0){bRoom.textContent='Start room check (30 s)';bRoom.className=''}
if(r.error&&!rm.textContent)say(r.error);
if(r.state=='done'&&r.result&&rm.dataset.done!=JSON.stringify(r.result)){rm.dataset.done=JSON.stringify(r.result);rm.textContent='';say('Room check finished.');
if(!r.result.rows.length)rm.append(el('div','No strong problem frequencies found.','card ok'));
for(const x of r.result.rows){const d=el('div',null,'card '+(x.kind=='peak'?'warn':''));d.append(el('b',x.f+' Hz '+x.kind+' ('+(x.dev>0?'+':'')+x.dev+' dB)'));d.append(el('div',x.text,'mute'));rm.append(d)}
const c=el('canvas');c.width=900;c.height=120;rm.append(c);const g=c.getContext('2d');g.fillStyle='#161a1e';g.fillRect(0,0,900,120);
r.result.bands.forEach((b,i,a)=>{const x=40+i*(860/a.length),h=Math.max(-15,Math.min(15,b.dev))*3;g.fillStyle=Math.abs(b.dev)>=6?'#ff6b5e':'#5fc6b8';g.fillRect(x+2,60-Math.max(h,0),860/a.length-4,Math.abs(h)||1);g.fillStyle='#8d9aa3';g.font=Math.round(11*Math.min(2.2,Math.max(1,700/c.clientWidth)))+'px system-ui';if(i%3==0)g.fillText(b.f<1000?b.f:(b.f/1000).toFixed(1).replace('.0','')+'k',x,116)})}}
// ----- saved sounds -----
const refresh=()=>api('saved',{}).then(j=>{for(const s of[list,lb]){s.textContent='';for(const n of j.names)s.add(new Option(n))}});
async function save(){const j=await api('save',{name:nm.value,notes:nt.value,types});say('Saved '+j.count+' settings.');refresh()}
async function show(){if(!list.value)return;const j=await api('view',{name:list.value,strip:ch.value});types=Object.assign(types,j.types);nt.value=j.notes;say(ch.value+': '+j.text)}
async function exportIt(){if(!list.value)return;const j=await api('export',{name:list.value});
const a=el('a');a.href=URL.createObjectURL(new Blob([j.html],{type:'text/html'}));a.download=list.value+'.html';a.click();say('Saved '+list.value+'.html to your downloads. Open it and print.')}
async function compare(){if(!list.value||!lb.value)return;const j=await api('compare',{a:list.value,b:lb.value,strip:ch.value});cmpData=j;cmp.textContent='';
if(j.same)cmp.append(el('div','Both sounds have the same settings.','card ok'));
if(j.rows.length){const t=el('table');t.innerHTML='<tr><th>Strip</th><th></th><th></th></tr>';t.rows[0].cells[1].textContent=list.value;t.rows[0].cells[2].textContent=lb.value;
for(const r of j.rows){const tr=el('tr');tr.append(el('td',r.name));tr.append(el('td',r.a));tr.append(el('td',r.b));t.append(tr)}cmp.append(t)}draw()}
async function applySaved(all){if(!list.value)return;const j=await api('applysaved',A({name:list.value,only:all?null:ch.value,faders:gf.checked,gains:gg.checked}));say('Loaded '+j.count+' settings.')}
async function undo(){await api('undo2',A({}));say('Last change undone')}
// ----- drawing -----
let smoothOct=0.0833,series='live',scaleSel='100',cursor=null,chipKey='';
const L=48,R=14,TYPES=['Low cut','Low shelf','Peak','VEQ','High shelf','High cut'];
const NOM=[20,25,31.5,40,50,63,80,100,125,160,200,250,315,400,500,630,800,1000,1250,1600,2000,2500,3150,4000,5000,6300,8000,10000,12500,16000,20000];
const MAJ=new Set([20,50,100,200,500,1000,2000,5000,10000,20000]);
const fmtHz=f=>f>=1000?(+(f/1000).toFixed(f>=10000?1:2))+'k':String(+f.toFixed(1));
const fmtF=f=>f>=1000?(+(f/1000).toFixed(2))+' kHz':Math.round(f)+' Hz';
const xOf=(f,w)=>L+Math.log(f/20)/Math.log(1000)*(w-L-R),fOf=(x,w)=>20*Math.pow(1000,(x-L)/(w-L-R));
function smooth(a,oct){if(!oct||!a||a.length<3)return a;const k=Math.max(1,Math.round(oct/2/(Math.log2(1000)/(a.length-1)))),o=new Array(a.length);
for(let i=0;i<a.length;i++){let s=0,n=0;for(let j=Math.max(0,i-k);j<=Math.min(a.length-1,i+k);j++){s+=Math.pow(10,a[j]/10);n++}o[i]=10*Math.log10(s/n)}return o}
function geo(c){const dpr=window.devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;
if(c.width!=Math.round(w*dpr)||c.height!=Math.round(h*dpr)){c.width=Math.round(w*dpr);c.height=Math.round(h*dpr)}
const g=c.getContext('2d');g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,w,h);return{g,w,h}}
function axisX(g,w,h,T,B){const placed=[[],[]];g.font='10px system-ui';g.textAlign='center';
for(const f of NOM){g.fillStyle=MAJ.has(f)?'rgba(150,165,175,.30)':'rgba(150,165,175,.12)';g.fillRect(Math.round(xOf(f,w)),T,1,h-B-T)}
const order=NOM.map((f,i)=>[f,i]).sort((p,q)=>(MAJ.has(q[0])-MAJ.has(p[0]))||p[1]-q[1]);
for(const [f,i] of order){const row=i%2,x=xOf(f,w),t=fmtHz(f),tw=g.measureText(t).width;if(placed[row].some(p=>Math.abs(p.x-x)<(p.w+tw)/2+3))continue;placed[row].push({x,w:tw});
g.fillStyle=MAJ.has(f)?'#c3ced6':'#8795a0';g.fillText(t,x,h-B+13+row*12)}
g.textAlign='left'}
const bandOn=b=>b.t==0?b.f>25:b.t==5?b.f<18000:Math.abs(b.g)>=0.5;
function bandMarkers(g,w,h,bands,eqon){if(!bands)return;const r=9,y=h-14,items=bands.map(b=>({b,x:xOf(Math.max(20,Math.min(20000,b.f)),w)})).sort((p,q)=>p.x-q.x);
let prev=-1e9;for(const it of items){it.dx=Math.max(it.x,prev+2*r+3);prev=it.dx}
let lim=w-R-r;for(let i=items.length-1;i>=0;i--){items[i].dx=Math.min(items[i].dx,lim);lim=items[i].dx-2*r-3}
g.font='bold 11px system-ui';g.textAlign='center';
for(const it of items){const on=bandOn(it.b)&&eqon!==false;
g.strokeStyle=on?'#e9dfa8':'#55626b';g.lineWidth=1;g.beginPath();g.moveTo(it.x,y-r-6);g.lineTo(it.dx,y-r);g.stroke();
g.beginPath();g.arc(it.dx,y,r,0,7);g.fillStyle=on?'#e9dfa8':'#1b2227';g.fill();g.stroke();
g.fillStyle=on?'#222':'#8795a0';g.fillText(it.b.n,it.dx,y+4)}
g.textAlign='left'}
function trace(g,arr,Y,PW){g.beginPath();arr.forEach((v,i)=>{const x=L+i/(arr.length-1)*PW,y=Y(v);i?g.lineTo(x,y):g.moveTo(x,y)})}
function draw(){const j=last,k=lastLive;if(!j)return;
const {g,w,h}=geo(cv),T=16,B=64,H=h-T-B,PW=w-L-R;
const live=smooth(j.spectrum,smoothOct),avgS=k&&k.avg.length?smooth(k.avg,smoothOct):null,main=series=='avg'&&avgS?avgS:live;
let yTop=0,span=+scaleSel||100;
if(scaleSel=='auto'){const mx=Math.max(...main.slice(8));yTop=Math.min(10,Math.ceil((mx+8)/10)*10);span=70}
const Y=db=>T+Math.max(0,Math.min(1,(yTop-db)/span))*H;
const step=span>80?20:10;g.font='11px system-ui';g.textAlign='right';
for(let d=yTop;d>=yTop-span;d-=step){const y=Y(d);g.fillStyle='rgba(150,165,175,.18)';g.fillRect(L,Math.round(y),PW,1);g.fillStyle='#93a1ab';g.fillText(d,L-6,y+4)}
g.textAlign='left';g.fillStyle='#93a1ab';g.fillText('dB',8,T+4);axisX(g,w,h,T,B);
if(k&&k.target.length){trace(g,k.target,Y,PW);g.strokeStyle='rgba(255,255,255,.85)';g.lineWidth=1.5;g.setLineDash([6,5]);g.stroke();g.setLineDash([])}
const teal='#5fc6b8';
const drawBars=()=>{const wide=PW/27>34;for(const b of k.bars){const x=xOf(b.f/1.122,w),x2=xOf(b.f*1.122,w),y=Y(b.db);g.fillStyle='rgba(95,198,184,.55)';g.fillRect(x+1,y,x2-x-2,T+H-y);
if(wide){g.fillStyle='#c3ced6';g.font='10px system-ui';g.textAlign='center';g.fillText(b.db.toFixed(0),(x+x2)/2,y-3);g.textAlign='left'}}};
const drawCurve=()=>{const p=k.bars.map(b=>[xOf(b.f,w),Y(b.db)]);g.strokeStyle=teal;g.lineWidth=3;g.beginPath();g.moveTo(p[0][0],p[0][1]);
for(let i=0;i<p.length-1;i++){const a=p[Math.max(0,i-1)],c=p[i],d=p[i+1],e=p[Math.min(p.length-1,i+2)];
g.bezierCurveTo(c[0]+(d[0]-a[0])/6,c[1]+(d[1]-a[1])/6,d[0]-(e[0]-c[0])/6,d[1]-(e[1]-c[1])/6,d[0],d[1])}g.stroke();
g.fillStyle=teal;for(const q of p){g.beginPath();g.arc(q[0],q[1],3,0,7);g.fill()}};
if(mode=='bars'&&k&&k.bars.length)drawBars();
else if(mode=='curve'&&k&&k.bars.length)drawCurve();
else{
 if(series!='avg'||!avgS){const gr=g.createLinearGradient(0,T,0,T+H);gr.addColorStop(0,'rgba(95,198,184,.32)');gr.addColorStop(1,'rgba(95,198,184,0)');
  trace(g,live,Y,PW);g.lineTo(L+PW,T+H);g.lineTo(L,T+H);g.closePath();g.fillStyle=gr;g.fill();
  trace(g,live,Y,PW);g.strokeStyle=teal;g.lineWidth=1.8;g.stroke()}
 if(avgS&&series!='live'){trace(g,avgS,Y,PW);g.strokeStyle='#ffb454';g.lineWidth=series=='avg'?2:1.6;g.stroke()}}
if(peakOn&&peak.length){trace(g,smooth(peak,smoothOct),Y,PW);g.strokeStyle='#8d9aa3';g.lineWidth=1;g.stroke()}
if(avgS&&preview.length){trace(g,avgS.map((v,i)=>v+preview[i]),Y,PW);g.strokeStyle='#b79cff';g.lineWidth=2;g.stroke()}
const mark=(f,t,col,y)=>{const x=xOf(f,w);g.fillStyle=col;g.fillRect(Math.round(x)-1,y,2,T+H-y);g.font='11px system-ui';g.fillText(t,x+4,y+11)};
const bands=k&&k.bands;
if(bands&&w>=600)bands.forEach((b,i)=>{if(bandOn(b)&&k.eqon!==false)mark(b.f,'EQ'+b.n+' '+(b.t==0||b.t==5?TYPES[b.t]:(b.g>0?'+':'')+b.g),'rgba(233,223,168,.85)',T+34+i*14)});
for(const c of cuts)mark(c.f,(c.kind=='hpf'?'low cut ':c.g>0?'+':'')+(c.kind=='hpf'?'':c.g),'#b79cff',T+16);
for(const r of j.ring)mark(r.f,'ringing '+fmtF(r.f),'#ff6b5e',T);
bandMarkers(g,w,h,bands,k&&k.eqon);
// peak and cursor readouts
let pi=0;for(let i=1;i<main.length;i++){if(XS_F(i,main.length)>=30&&main[i]>main[pi]||XS_F(pi,main.length)<30)pi=i}
const pf=XS_F(pi,main.length);pk.textContent='Peak '+fmtF(pf)+'  '+main[pi].toFixed(1)+' dB';
if(cursor!=null&&cursor>=L&&cursor<=w-R){const f=fOf(cursor,w),idx=Math.max(0,Math.min(main.length-1,Math.round((cursor-L)/PW*(main.length-1))));
g.strokeStyle='rgba(255,255,255,.55)';g.lineWidth=1;g.setLineDash([3,3]);g.beginPath();g.moveTo(cursor,T);g.lineTo(cursor,T+H);g.stroke();g.setLineDash([]);
const near=NOM.reduce((a,b)=>Math.abs(Math.log(b/f))<Math.abs(Math.log(a/f))?b:a);
const t=fmtF(f)+'   '+main[idx].toFixed(1)+' dB';g.font='12px system-ui';const tw=g.measureText(t).width+14,tx=Math.min(w-tw-4,cursor+10);
g.fillStyle='rgba(16,21,26,.92)';g.fillRect(tx,T+2,tw,20);g.strokeStyle='#4a5963';g.strokeRect(tx+.5,T+2.5,tw-1,19);g.fillStyle='#fff';g.fillText(t,tx+7,T+16);
place.textContent=fmtF(f)+'  |  '+main[idx].toFixed(1)+' dB  |  nearest 1/3-octave band: '+fmtHz(near)+' Hz'}
drawEQ(k)}
const XS_F=(i,n)=>20*Math.pow(1000,i/(n-1));
function drawEQ(k){const {g,w,h}=geo(cv2),T=10,B=48,H=h-T-B,PW=w-L-R,Y2=v=>T+H/2-Math.max(-15,Math.min(15,v))/15*(H/2);
g.font='11px system-ui';g.textAlign='right';
for(const d of[-12,-6,0,6,12]){g.fillStyle=d==0?'rgba(150,165,175,.4)':'rgba(150,165,175,.16)';g.fillRect(L,Math.round(Y2(d)),PW,1);g.fillStyle='#93a1ab';g.fillText((d>0?'+':'')+d,L-6,Y2(d)+4)}
g.textAlign='left';g.fillText('dB',8,T+4);axisX(g,w,h,T,B);
const ln=(arr,col,wd,dash)=>{trace(g,arr,Y2,PW);g.strokeStyle=col;g.lineWidth=wd;g.setLineDash(dash||[]);g.stroke();g.setLineDash([])};
if(k&&k.eq.length){if(preview.length)ln(k.eq.map((v,i)=>v+preview[i]),'#b79cff',2);ln(k.eq,'#e9dfa8',2)}
if(cmpData){ln(cmpData.curves.a,'#ffffff',1.5,[5,4]);ln(cmpData.curves.b,'#ff9fd0',1.5,[2,3]);g.fillStyle='#fff';g.fillText('dashed: '+list.value+' and '+lb.value,L+8,T+12)}
bandMarkers(g,w,h,k&&k.bands,k&&k.eqon)}
function bandChips(k){if(!k||!k.bands)return;const key=JSON.stringify(k.bands)+k.eqon;if(key==chipKey)return;chipKey=key;bandrow.textContent='';
for(const b of k.bands){const on=bandOn(b)&&k.eqon!==false,c=el('span',null,'chip'+(on?'':' off'));c.append(el('i',b.n));
const txt=b.t==0||b.t==5?TYPES[b.t]+' '+fmtF(b.f):on?TYPES[b.t]+' '+fmtF(b.f)+'  '+(b.g>0?'+':'')+b.g.toFixed(1)+' dB  Q '+b.q.toFixed(1):'flat';
c.append(document.createTextNode(' '+txt));bandrow.append(c)}
if(k.eqon===false)bandrow.append(el('span','EQ is switched off on this channel','mute'))}
cv.onpointermove=e=>{cursor=e.clientX-cv.getBoundingClientRect().left;draw()};
cv.onpointerdown=cv.onpointermove;
cv.onpointerleave=e=>{if(e.pointerType=='mouse'){cursor=null;place.textContent='Move over the graph, or touch it, to read a frequency and level.';draw()}};
window.addEventListener('resize',()=>draw());
function showMeters(list){if(!showMeters.built){for(let i=0;i<list.length;i++){const d=el('div',null,'mt');d.append(el('span','ch'+String(i+1).padStart(2,'0')),el('span',''),el('span',''),el('i'));d.lastChild.append(el('b'));$('meters').append(d)}showMeters.built=1}
const now=Date.now();list.forEach((v,i)=>{const d=$('meters').children[i],[n,,val,bar]=[d.children[0],0,d.children[2],d.children[3]];
if(v==null||v<-127){bar.firstChild.style.width='0';val.textContent='';d.classList.remove('clip');return}
const pct=Math.max(0,Math.min(100,(v+60)/60*100));bar.firstChild.style.width=pct+'%';bar.firstChild.style.background=v>-3?'#ff6b5e':v>-12?'#ffb454':'#5fc6b8';
if(v>=-1)meterHold[i]=now;const clip=meterHold[i]&&now-meterHold[i]<30000;d.classList.toggle('clip',!!clip);{const bt=chs.querySelector('[data-id=ch'+String(i+1).padStart(2,'0')+']');if(bt)bt.classList.toggle('clip',!!clip)}
d.children[1].textContent=' '+Math.round(v)+(clip?' CLIP':'');d.children[1].className=clip?'cl':''})}
async function tick(){if(busy)return;busy=true;try{const j=await api('state');
if(!ch.length){for(const s of j.strips)ch.add(new Option(s.name||s.id,s.id));pick()}
for(const s of j.strips){const o=[...ch.options].find(o=>o.value==s.id);o.text=s.name||s.id}buildStrip(false);
if(!frozen){last=j;if(peakOn)peak=peak.length?j.spectrum.map((v,i)=>Math.max(v,peak[i]-0.3)):j.spectrum.slice()}
const m=await api('live',{strip:ch.value,target:shape.value});if(!frozen){lastLive=m}
document.body.classList.toggle('miconly',!!m.mic);
if(m.mic){dot.textContent='microphone only (no mixer)';dot.style.color='#ffb454'}else{dot.textContent=m.ok?'mixer connected':'no reply from the mixer';dot.style.color=m.ok?'#5fc6b8':'#ff6b5e'}
bad.style.display=m.ok?'none':'block';bad.textContent='The mixer is not answering. Check that this computer is on the same Wi-Fi as the mixer, that the IP address is right, and that Terminal is allowed under Local Network in System Settings.';
showMeters(m.meters);bandChips(m);ringLog(m.ringlog);issShow(m.issues||[]);roomShow(m.room);
const kk=j.ring.map(r=>r.f).join();if(kk!==seen){seen=kk;fb.textContent=kk?'Ringing now:':'No feedback detected.';
for(const r of j.ring){const b=el('button','Cut '+r.f+' Hz','hot');b.onclick=()=>{if(allow.checked)api('applycuts',A({strip:ch.value,cuts:[r]})).then(()=>say('Cut '+r.f+' Hz on '+ch.value));else say('Set a cut at '+r.f+' Hz on the mixer. Tick Allow changes to let this app do it.')};fb.append(b)}}
draw()}catch(e){}finally{busy=false}}
api('devices').then(j=>j.devices.forEach(d=>dev.add(new Option(d[1],d[0]))));
api('outdevs',{}).then(j=>{odev.add(new Option('Default output',''));j.devices.forEach(d=>odev.add(new Option(d[1],d[0])))});
refresh();setInterval(tick,250);
</script>"""

m.run()
