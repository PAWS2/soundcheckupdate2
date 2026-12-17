#!/usr/bin/env python3
"""Stagehand: remote control for XR12/16/18 and X18 mixers, with feedback detection and auto-EQ.
Install:  pip install numpy sounddevice
Run:      python stagehand_mixer.py 192.168.1.1 XR18   (mixer IP, then XR12, XR16, XR18, X18, MR12 or MR18)
          python stagehand_mixer.py demo XR12          (no mixer needed)
"""
import json, math, os, secrets, socket, struct, subprocess, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import numpy as np
try:
    import sounddevice as sd
except (ImportError, OSError):
    sd = None

LAN = "--lan" in sys.argv   # allow an iPhone or iPad on the same Wi-Fi
if LAN: sys.argv.remove("--lan")
KEY = secrets.token_urlsafe(12)
MIXER = sys.argv[1] if len(sys.argv) > 1 else "demo"
MIC = MIXER == "mic"              # no mixer at all: just listen with a microphone
DEMO = MIXER in ("demo", "mic")
PORT, RATE, N = 8765, 48000, 8192
MODELS = {"XR12": (12, 2), "XR16": (16, 4), "XR18": (16, 6), "X18": (16, 6),
          "MR12": (12, 2), "MR18": (16, 6)}   # (channels, buses)
MODEL = sys.argv[2].upper() if len(sys.argv) > 2 else "XR18"
if MODEL not in MODELS: sys.exit("Model must be one of: " + ", ".join(MODELS))
CHANNELS, BUSES = MODELS[MODEL]
STRIPS = {f"ch{i:02}": (f"/ch/{i:02}", 4) for i in range(1, CHANNELS+1)}
STRIPS.update({f"bus{i}": (f"/bus/{i}", 6) for i in range(1, BUSES+1)})
STRIPS["lr"] = ("/lr", 6)

# ---------- OSC ----------
def pad(b): return b + b"\0" * (4 - len(b) % 4)

def encode(addr, *args):
    tags, data = ",", b""
    for a in args:
        if isinstance(a, str): tags, data = tags + "s", data + pad(a.encode())
        elif isinstance(a, int): tags, data = tags + "i", data + struct.pack(">i", a)
        else: tags, data = tags + "f", data + struct.pack(">f", a)
    return pad(addr.encode()) + pad(tags.encode()) + data

def decode(p):
    def text(i):
        end = p.index(b"\0", i)
        return p[i:end].decode(errors="replace"), (end // 4 + 1) * 4
    addr, i = text(0)
    tags, i = text(i)
    out = []
    for t in tags[1:]:
        if t in "if":
            out.append(struct.unpack(">" + t, p[i:i+4])[0]); i += 4
        elif t == "s":
            s, i = text(i); out.append(s)
        elif t == "b":
            n = struct.unpack(">i", p[i:i+4])[0]; out.append(p[i+4:i+4+n]); i += 4 + (n+3)//4*4
    return addr, out

state, lock = {}, threading.Lock()
last_rx = [0.0]   # when the mixer last sent anything
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("", 0))

READONLY = False   # soundcheck.py turns this on: queries only, never settings

def send(addr, *args):
    if args and READONLY: raise ValueError("Listen-only: make this change yourself in X Air Edit.")
    if args:
        with lock: state[addr] = args[0]
    if not DEMO: sock.sendto(encode(addr, *args), (MIXER, 10024))

def listen():
    while True:
        try:
            addr, args = decode(sock.recv(4096))
            last_rx[0] = time.time()
            if args:
                with lock: state[addr] = args[0]
        except (OSError, ValueError, struct.error):
            time.sleep(0.05)

def params(strip):
    base, bands = STRIPS[strip]
    keys = [f"{base}/mix/fader", f"{base}/mix/on", f"{base}/config/name", f"{base}/eq/on"]
    return keys + [f"{base}/eq/{b}/{k}" for b in range(1, bands+1) for k in ("type", "f", "g", "q")]

def keepalive():
    while True:
        send("/xremote"); time.sleep(8)

# ---------- EQ scaling ----------
def f_to_x(f): return min(1, max(0, math.log(f/20) / math.log(1000)))
def x_to_f(x): return 20 * 1000 ** x
def q_to_x(q): return min(1, max(0, math.log(10/q) / math.log(10/0.3)))

EXTRA = {}     # more POST actions, added by soundcheck.py
history = []   # one list of (address, old value) per applied change

def apply_cuts(strip, cuts):
    base, bands = STRIPS[strip]
    if not DEMO and any(f"{base}/eq/{b}/{k}" not in state
                        for b in range(1, bands+1) for k in ("type", "f", "g", "q")):
        for a in params(strip): send(a); time.sleep(0.004)
        raise ValueError("Still reading this channel's EQ from the mixer. Try again in a second.")
    undo, used = [], set()
    def put(addr, val):
        undo.append((addr, state.get(addr))); send(addr, val)
    for c in cuts:
        f, depth, q = float(c["f"]), max(-9.0, min(0.0, float(c["g"]))), float(c["q"])
        choice = None
        # Reuse a band already cutting near this frequency, else take a flat one.
        for b in range(bands, 0, -1):
            p = f"{base}/eq/{b}"
            gain = state.get(p+"/g", 0.5)*30 - 15
            near = abs(math.log2(x_to_f(state.get(p+"/f", 0.5)) / f)) < 0.17
            if b not in used and near and gain < -0.5 and state.get(p+"/type") == 2:
                choice, depth = b, max(-12.0, gain + depth/2); break
        if choice is None:
            choice = next((b for b in range(bands, 0, -1) if b not in used
                           and abs(state.get(f"{base}/eq/{b}/g", 0.5) - 0.5) < 0.02
                           and state.get(f"{base}/eq/{b}/type", 2) not in (0, 5)), None)
        if choice is None: break
        used.add(choice)
        p = f"{base}/eq/{choice}"
        put(p+"/type", 2); put(p+"/f", f_to_x(f)); put(p+"/g", (depth+15)/30); put(p+"/q", q_to_x(q))
    if not used: raise ValueError("No free EQ band. Flatten one on the mixer first.")
    put(f"{base}/eq/on", 1)
    history.append(undo)
    return len(used)

# ---------- Audio analysis ----------
RING_DB, RING_HITS = 22, 6   # how sharp a peak must be, and for how many checks, to count as ringing
audio = {"buf": np.zeros(N), "on": False}
track, spectrum_avg = {}, None
freqs = np.fft.rfftfreq(N, 1/RATE)

GRID = np.geomspace(20, 20000, 400)        # the frequencies every graph line is drawn at
_edge = np.sqrt(GRID[:-1] * GRID[1:]); _half = (GRID[1] / GRID[0]) ** 0.5
_lo = np.searchsorted(freqs, np.r_[GRID[0] / _half, _edge])
_hi = np.searchsorted(freqs, np.r_[_edge, GRID[-1] * _half])

def to_grid(arr):
    """Put a spectrum on the graph grid without losing narrow peaks: each point takes the loudest bin in its slice."""
    out = np.interp(GRID, freqs, arr)
    for i in range(len(GRID)):
        if _hi[i] > _lo[i]: out[i] = max(out[i], arr[_lo[i]:_hi[i]].max())
    return out

def start_audio(device, channel):
    if sd is None: raise ValueError("Audio needs: pip install sounddevice")
    if audio.get("stream"): audio["stream"].close()
    def cb(data, frames, t, status):
        audio["buf"] = np.concatenate((audio["buf"][frames:], data[:, channel]))[-N:]
    audio["stream"] = sd.InputStream(device=device, channels=channel+1, samplerate=RATE,
                                     blocksize=2048, callback=cb)
    audio["stream"].start(); audio["on"] = True

cache, alock = [0, None], threading.Lock()

def analyse():
    with alock:
        if time.time() - cache[0] >= 0.2 or spectrum_avg is None:
            cache[:] = time.time(), _analyse()
        return cache[1]

def _analyse():
    """Return (spectrum in dB, feedback suspects). A suspect is a narrow peak that stays put."""
    global spectrum_avg, track
    buf = audio["buf"]
    if DEMO and not MIC and not audio["on"]:
        t = np.arange(N)/RATE
        buf = np.random.randn(N)*0.01 + 0.25*np.sin(2*np.pi*2480*t)
    db = 20*np.log10(np.abs(np.fft.rfft(buf*np.hanning(N))) / (N/4) + 1e-9)
    spectrum_avg = db if spectrum_avg is None else 0.92*spectrum_avg + 0.08*db
    new = {}
    for i in range(12, int(12000*N/RATE)):
        if db[i] < -55 or db[i] < db[i-1] or db[i] <= db[i+1]: continue
        around = np.r_[db[i-12:i-3], db[i+4:i+13]]
        if db[i] - np.median(around) < RING_DB: continue
        # Ringing has no strong second harmonic, unlike most voices and instruments.
        if 2*i+2 < len(db) and db[2*i-2:2*i+3].max() > db[i]-20: continue
        old = next((track[k] for k in range(i-1, i+2) if k in track), 0)
        new[i] = old + 1
    track = new
    ring = [{"f": round(float(freqs[i])), "db": round(float(db[i])), "g": -6, "q": 8}
            for i, n in track.items() if n >= RING_HITS]
    return db, sorted(ring, key=lambda r: -r["db"])[:3]

TARGETS = {  # (frequency, relative dB) shape points
    "vocal":  [(100, -8), (250, 0), (1000, 0), (3500, 1), (8000, -4), (12000, -9)],
    "speech": [(100, -12), (250, -1), (1000, 0), (3000, 1), (8000, -7), (12000, -12)],
    "full":   [(60, 6), (200, 2), (1000, 0), (4000, -3), (12000, -8)],
}

def auto_eq(target):
    """Compare the averaged spectrum with a target shape and suggest up to 3 cuts."""
    if spectrum_avg is None or (not audio["on"] and (not DEMO or MIC)):
        raise ValueError("Start listening first, then play or speak for 10 seconds.")
    centres = 100 * 2 ** (np.arange(0, 41) / 6)          # 100 Hz to 10 kHz
    power = 10 ** (spectrum_avg/10)
    level = np.array([10*np.log10(power[(freqs >= c/1.12) & (freqs < c*1.12)].mean()) for c in centres])
    if level.max() < -75: raise ValueError("The signal is too quiet to judge.")
    pts = TARGETS[target]
    want = np.interp(np.log(centres), np.log([p[0] for p in pts]), [p[1] for p in pts])
    # Pink-noise correction: a balanced mix falls about 3 dB per octave per FFT bin.
    excess = level + 3*np.log2(centres/1000) - want
    excess -= np.median(excess)
    cuts = []
    for _ in range(3):
        i = int(np.argmax(excess))
        if excess[i] < 3: break
        cuts.append({"f": round(float(centres[i])), "g": -round(float(min(6, excess[i]*0.6)), 1), "q": 2})
        excess[max(0, i-5):i+6] = 0
    return cuts

# ---------- Web UI ----------
PAGE = r"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Stagehand</title><style>
:root{--bg:#20262b;--panel:#2c343a;--ink:#edf1f2;--tape:#e9dfa8;--hot:#ff6b5e;--ok:#5fc6b8}
body{margin:0;padding:16px;background:var(--bg);color:var(--ink);font:15px system-ui,sans-serif}
h1{font-size:20px}h2{font-size:16px;margin:20px 0 8px}
button,select,input{font:inherit;padding:7px 10px;border-radius:4px;border:1px solid #66737c;background:var(--panel);color:var(--ink)}
button{cursor:pointer}.sel{border-color:var(--ok);background:#285650}.s:last-child{position:sticky;right:0;outline:2px solid var(--hot)}
.muted{background:var(--hot);color:#111}
#strips{display:flex;gap:6px;overflow-x:auto;padding-bottom:8px}
.s{flex:0 0 66px;background:var(--panel);padding:6px;text-align:center;border-radius:4px}
.s input{writing-mode:vertical-lr;direction:rtl;height:180px;padding:0}
.s .n{display:block;width:100%;background:var(--tape);color:#222;font:13px "Comic Sans MS",cursive;padding:4px 0;overflow:hidden;white-space:nowrap}
.s button{width:100%;margin-top:4px;padding:4px}
canvas{width:100%;height:190px;background:#161a1e;border-radius:4px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0}#msg{color:var(--tape);min-height:1.4em}
</style>
<h1>Stagehand</h1><div id=msg></div><div id=strips></div>
<h2>Listen</h2><div class=row><select id=dev></select><label>Input <input id=chn type=number min=1 value=1 style=width:4em></label>
<button onclick="api('listen',{device:+dev.value,channel:chn.value-1}).then(()=>say('Listening'))">Start listening</button></div>
<canvas id=cv width=900 height=190></canvas>
<p>Cuts go to <b id=target>ch01</b>. Tap a channel name to change it.</p>
<h2>Feedback</h2><div id=fb class=row></div>
<h2>Auto EQ</h2><div class=row><select id=shape><option value=vocal>Sung vocal<option value=speech>Speech<option value=full>Full mix</select>
<button onclick="suggest()">Suggest EQ</button><span id=sug></span></div>
<button onclick="api('undo',{}).then(()=>say('Last change undone'))">Undo last EQ change</button>
<script>
let sel='ch01',busy=false,cuts=[],seen='';
const $=id=>document.getElementById(id),say=t=>msg.textContent=t;
async function api(path,body){const r=await fetch('/api/'+path,body&&{method:'POST',headers:{'X-Stagehand':'1','Content-Type':'application/json'},body:JSON.stringify(body)});
const j=await r.json();if(j.error){say(j.error);throw j.error}return j}
const label=c=>c.map(x=>x.f+' Hz '+x.g+' dB').join(', ');
function apply(c){api('apply',{strip:sel,cuts:c}).then(j=>say('Applied '+j.count+' cut(s) to '+sel))}
async function suggest(){cuts=(await api('suggest',{target:shape.value})).cuts;sug.textContent='';
if(!cuts.length){sug.textContent='No cuts needed.';return}
const b=document.createElement('button');b.textContent='Apply '+label(cuts);b.onclick=()=>apply(cuts);sug.append(b)}
function build(list){for(const s of list){const d=document.createElement('div');d.className='s';d.id=s.id;
d.innerHTML='<button class=n></button><input type=range min=0 max=1 step=0.005><button class=m>Mute</button>';
const [n,f,m]=d.children;
n.onclick=()=>{sel=s.id;$('target').textContent=sel;api('select',{strip:sel})};
f.oninput=()=>api('set',{strip:s.id,key:'fader',value:+f.value});
m.onclick=()=>api('set',{strip:s.id,key:'on',value:m.classList.contains('muted')?1:0});$('strips').append(d)}}
async function tick(){if(busy)return;busy=true;try{const j=await api('state');if(!strips.children.length)build(j.strips);
for(const s of j.strips){const [n,f,m]=$(s.id).children;n.textContent=s.name||s.id;n.title=s.id;$(s.id).classList.toggle('sel',s.id==sel);
if(document.activeElement!==f)f.value=s.fader;m.classList.toggle('muted',!s.on)}
const g=cv.getContext('2d');g.clearRect(0,0,900,190);g.strokeStyle='#5fc6b8';g.beginPath();
j.spectrum.forEach((v,i)=>g.lineTo(i*900/(j.spectrum.length-1),-v*2));g.stroke();
g.fillStyle='#8d9aa3';for(const h of[100,1000,10000])g.fillText(h+' Hz',Math.log(h/20)/Math.log(1000)*900,185);
const k=j.ring.map(r=>r.f).join();if(k!==seen){seen=k;fb.textContent=k?'':'No ringing detected.';
for(const r of j.ring){const b=document.createElement('button');b.className='muted';b.textContent='Cut '+r.f+' Hz';b.onclick=()=>apply([r]);fb.append(b)}}
}finally{busy=false}}
api('devices').then(j=>j.devices.forEach(d=>dev.add(new Option(d[1],d[0]))));
setInterval(tick,250);
</script>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, data, kind="application/json"):
        body = data.encode() if isinstance(data, str) else json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def local(self):   # block other websites from driving the mixer
        if LAN: return f"key={KEY}" in self.headers.get("Cookie", "")
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if LAN and self.path == "/?k=" + KEY:
            self.send_response(303)
            self.send_header("Set-Cookie", f"key={KEY}; HttpOnly; SameSite=Strict")
            self.send_header("Location", "/")
            return self.end_headers()
        if not self.local(): return self.send_error(403)
        if self.path == "/": return self.reply(PAGE, "text/html")
        if self.path == "/api/devices":
            found = sd.query_devices() if sd else []
            return self.reply({"devices": [(i, d["name"]) for i, d in enumerate(found) if d["max_input_channels"]]})
        db, ring = analyse()
        with lock:
            strips = [{"id": k, "name": state.get(b+"/config/name", ""),
                       "fader": state.get(b+"/mix/fader", 0), "on": state.get(b+"/mix/on", 1)}
                      for k, (b, _) in STRIPS.items()]
            for x, (b, n) in zip(strips, STRIPS.values()):
                x["eq"] = [[round(x_to_f(state.get(f"{b}/eq/{i}/f", 0.5))), round(state.get(f"{b}/eq/{i}/g", 0.5)*30-15, 1)]
                           for i in range(1, n+1)]
        self.reply({"strips": strips, "ring": ring, "spectrum": to_grid(db).tolist()})

    def do_POST(self):
        if not self.local() or self.headers.get("X-Stagehand") != "1": return self.send_error(403)
        try:
            d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = {}
            global spectrum_avg
            if self.path == "/api/reset": spectrum_avg = None
            if self.path == "/api/set":
                base = STRIPS[d["strip"]][0]
                if d["key"] == "fader": send(base+"/mix/fader", float(max(0, min(1, d["value"]))))
                else: send(base+"/mix/on", int(bool(d["value"])))
            elif self.path == "/api/select":
                for a in params(d["strip"]): send(a)
            elif self.path == "/api/listen": start_audio(int(d["device"]), int(d["channel"]))
            elif self.path == "/api/suggest": out["cuts"] = auto_eq(d["target"])
            elif self.path == "/api/apply": out["count"] = apply_cuts(d["strip"], d["cuts"])
            elif self.path in EXTRA: out = EXTRA[self.path](d)
            elif self.path == "/api/undo":
                if not history: raise ValueError("Nothing to undo.")
                for addr, val in reversed(history.pop()):
                    if val is not None: send(addr, val)
                    elif DEMO: state.pop(addr, None)
            self.reply(out)
        except Exception as e:
            self.reply({"error": str(e)})

def lan_ip(target=None):
    """This computer's address on the local network. Works with no internet, and in demo mode."""
    def good(ip): return bool(ip) and not ip.startswith(("127.", "0.", "169.254."))
    for t in [x for x in (target, "8.8.8.8", "10.255.255.255", "192.168.255.255") if x]:
        try:
            p = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); p.connect((t, 9)); ip = p.getsockname()[0]; p.close()
            if good(ip): return ip
        except OSError: pass
    if sys.platform == "darwin":                      # Wi-Fi is usually en0, sometimes en1
        for ifc in ("en0", "en1", "en2"):
            try:
                ip = subprocess.run(["ipconfig", "getifaddr", ifc], capture_output=True, text=True, timeout=3).stdout.strip()
                if good(ip): return ip
            except Exception: pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if good(ip): return ip
    except OSError: pass
    return None

def run():
    global PORT
    for PORT in range(8765, 8785):
        try:
            with socket.create_connection(("127.0.0.1", PORT), 0.2): continue   # already in use
        except OSError: pass
        try:
            server = ThreadingHTTPServer(("0.0.0.0" if LAN else "127.0.0.1", PORT), Handler); break
        except OSError: continue
    else: sys.exit("No free port. Close other copies of this app and try again.")
    if not DEMO:
        try: socket.gethostbyname(MIXER); send("/xinfo")
        except OSError: sys.exit(f"Can't reach {MIXER}. Check the IP address, Wi-Fi and Local Network permission.")
    if not DEMO:
        for target in (listen, keepalive):
            threading.Thread(target=target, daemon=True).start()
        for strip in STRIPS:
            for a in params(strip): send(a); time.sleep(0.004)
        time.sleep(0.5)
        if not state: print("WARNING: the mixer has not replied. Check its IP address and your Wi-Fi.")
    url = f"http://127.0.0.1:{PORT}"
    if LAN:
        ip = lan_ip(None if DEMO else MIXER)
        if ip:
            url = f"http://{ip}:{PORT}/?k={KEY}"
            print("On your iPhone or iPad (same Wi-Fi as this Mac), open this in Safari:")
        else:
            url = f"http://127.0.0.1:{PORT}/?k={KEY}"
            print("Could not work out this Mac's Wi-Fi address. Find it in System Settings > Wi-Fi > Details,")
            print("then on the iPhone/iPad open  http://THAT-ADDRESS:%d/?k=%s" % (PORT, KEY))
            print("On this Mac you can use:")
    print(url)
    if not os.environ.get("SOUNDCHECK_NO_BROWSER"):
        try:
            if sys.platform == "darwin": subprocess.run(["open", url], timeout=5)   # works where Python's own launcher fails
            else: webbrowser.open(url)
        except Exception: pass
    server.serve_forever()

if __name__ == "__main__":
    run()
