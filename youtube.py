#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os, re, shlex, subprocess, threading, tempfile, json, random, hashlib
from tkinter import Tk, Listbox, EXTENDED, END, NORMAL, DISABLED, Canvas
from tkinter import filedialog
from tkinter import StringVar, IntVar
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
import tkinter.font as tkfont

# ukuran/padding & tema
BASE_FONT_SIZE = 12          # sebelumnya 11 → biar lebih terbaca
PADX, PADY = 10, 6
UI_SCALE = 1.0               # 1.0 normal; 1.1–1.2 untuk lebih besar

RES_CANVAS_H = 220
LISTBOX_HEIGHT = 4
LOG_HEIGHT = 12


# tabel hasil YouTube
RES_ENTRY_WIDTH = 48
RES_DESC_WIDTH  = 48
RES_DESC_HEIGHT = 3
RES_CANVAS_H    = 180
LISTBOX_HEIGHT  = 3
LOG_HEIGHT      = 10

def apply_compact_theme(root):
    # font default Tk
    for name in ("TkDefaultFont", "TkTextFont", "TkFixedFont"):
        try:
            f = tkfont.nametofont(name)
            f.configure(size=BASE_FONT_SIZE)
        except Exception:
            pass

    # jangan dikecilkan lagi; bila mau membesar set UI_SCALE > current
    try:
        cur = float(root.tk.call('tk', 'scaling'))
        root.tk.call('tk', 'scaling', max(cur, UI_SCALE))
    except Exception:
        pass

    st = ttk.Style()
    try: st.theme_use("clam")
    except Exception: pass
    st.configure("Compact.TLabelframe", padding=(PADX, PADY))
    st.configure("Compact.TLabelframe.Label",
                 font=("TkDefaultFont", BASE_FONT_SIZE+1, "bold"))


def center_and_size(root, w_ratio=0.9, h_ratio=0.9, min_w=900, min_h=600):
    root.update_idletasks()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w = max(min_w, int(sw * w_ratio))
    h = max(min_h, int(sh * h_ratio))
    x = (sw - w) // 2
    y = (sh - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.minsize(min_w, min_h)

# ===================== FFmpeg helpers =====================
def run_ffmpeg(cmd_list, log_cb):
    cmd_str = " ".join(shlex.quote(c) for c in cmd_list)
    log_cb("\n$ " + cmd_str + "\n")
    proc = subprocess.Popen(cmd_list, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in proc.stdout:
        log_cb(line)
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg exit code: " + str(proc.returncode))

def ffprobe_json(path):
    cmd = ["ffprobe","-v","error","-print_format","json","-show_format","-show_streams",path]
    out = subprocess.check_output(cmd, text=True)
    return json.loads(out)

def get_stream_info(path):
    d = {"width": None, "height": None, "fps": None, "sr": None, "ac": None}
    try:
        info = ffprobe_json(path)
    except Exception:
        return d
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and d["width"] is None:
            d["width"] = s.get("width")
            d["height"] = s.get("height")
            r = s.get("r_frame_rate") or "0/0"
            try:
                num, den = r.split("/")
                num = float(num); den = float(den)
                d["fps"] = num/den if den else None
            except Exception:
                d["fps"] = None
        if s.get("codec_type") == "audio" and d["sr"] is None:
            try:
                d["sr"] = int(s.get("sample_rate"))
            except Exception:
                d["sr"] = None
            d["ac"] = s.get("channels")
    return d

# ===================== Warna (ID -> FFmpeg) =====================
_COLOR_MAP = {
    "hitam": "black", "putih": "white", "merah": "red", "biru": "blue",
    "hijau": "green", "kuning": "yellow", "jingga": "orange", "oranye": "orange",
    "ungu": "purple", "abu-abu": "gray", "abu": "gray", "kelabu": "gray",
    "navy": "navy", "biru muda": "lightblue",
}
_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

def is_hex_color(s): return bool(_HEX_RE.match(s or ""))
def expand_hex3(s): return ("#" + s[1]*2 + s[2]*2 + s[3]*2) if (is_hex_color(s) and len(s)==4) else s
def normalize_color(s):
    if not s: return "black"
    s = s.strip().lower()
    return expand_hex3(s) if s.startswith("#") else _COLOR_MAP.get(s, s)
def resolve_color(choice_value, custom_text, default_value):
    if choice_value == "custom":
        c = (custom_text or "").strip()
        return normalize_color(c) if is_hex_color(c) else default_value
    return normalize_color(choice_value)

# ===================== Text -> Video helpers =====================
def _esc_drawtext(text):
    t = text or ""
    return t.replace("\\","\\\\").replace(":", "\\:").replace("'", "\\'")

def make_text_clip(text, out_path, w, h, fps, duration, fontfile, fontsize, fontcolor, bgcolor, log_cb):
    d = max(0.5, float(duration))
    t = _esc_drawtext(text)
    ff = fontfile if fontfile else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    fc = normalize_color(fontcolor); bg = normalize_color(bgcolor)
    vf_parts = [
        "drawtext=text='{t}':fontfile='{ff}':fontsize={fs}:fontcolor={fc}:x=(w-text_w)/2:y=(h-text_h)/2:box=1:boxcolor=black@0.35:boxborderw=12".format(
            t=t, ff=ff, fs=int(fontsize), fc=fc
        ),
        "format=yuv420p"
    ]
    if d >= 1.0:
        vf_parts.insert(1, "fade=t=in:st=0:d=0.35")
        vf_parts.insert(2, "fade=t=out:st={}:d=0.35".format(max(0.0, d - 0.35)))
    vf = ",".join(vf_parts)
    cmd = [
        "ffmpeg","-y",
        "-f","lavfi","-t",str(d),"-i","color=c={}:s={}x{}:r={}".format(bg, w, h, fps),
        "-f","lavfi","-t",str(d),"-i","anullsrc=cl=stereo:r=48000",
        "-vf",vf,"-shortest",
        "-c:v","libx264","-preset","medium","-crf","18",
        "-c:a","aac","-b:a","192k","-movflags","+faststart",
        out_path
    ]
    run_ffmpeg(cmd, log_cb); return out_path

# ===================== Normalize, concat, audio & grading =====================
def normalize_to_target(inp, outp, w, h, fps, sr, log_cb):
    vf = "scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2".format(w=w,h=h)
    cmd = [
        "ffmpeg","-y","-i",inp,"-vf",vf,"-r",str(fps),
        "-c:v","libx264","-preset","medium","-crf","18",
        "-c:a","aac","-ar",str(sr),"-ac","2","-b:a","192k","-movflags","+faststart",
        outp
    ]
    run_ffmpeg(cmd, log_cb)

def concat_stream_copy(paths, out_path, log_cb):
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt") as f:
        lst = f.name
        for p in paths: f.write("file '{}'\n".format(p))
    try:
        cmd = ["ffmpeg","-y","-f","concat","-safe","0","-i",lst,"-c","copy","-movflags","+faststart",out_path]
        run_ffmpeg(cmd, log_cb)
    finally:
        try: os.unlink(lst)
        except Exception: pass

def atempo_chain(speed):
    s = float(speed);  s = 1.0 if s <= 0 else s
    chain = []
    while s > 2.0 + 1e-9: chain.append(2.0); s /= 2.0
    while s < 0.5 - 1e-9: chain.append(0.5); s /= 0.5
    chain.append(s)
    return ",".join("atempo={}".format(v) for v in chain)

def finalize_with_audio_only(inp, outp, audio_speed, log_cb):
    cmd = ["ffmpeg","-y","-i",inp]
    if abs(float(audio_speed) - 1.0) > 1e-6:
        cmd += ["-filter:a", atempo_chain(audio_speed)]
    cmd += ["-c:v","copy","-c:a","aac","-movflags","+faststart", outp]
    run_ffmpeg(cmd, log_cb)

def finalize_with_filters_and_audio(inp, outp, grading_vf, audio_speed, log_cb):
    """Untuk kasus tanpa watermark: terapkan grading (jika ada) + ubah kecepatan audio."""
    cmd = ["ffmpeg","-y","-i", inp]
    if grading_vf:
        cmd += ["-vf", grading_vf, "-c:v", "libx264", "-preset", "medium", "-crf", "18"]
    else:
        cmd += ["-c:v", "copy"]
    if abs(float(audio_speed) - 1.0) > 1e-6:
        cmd += ["-filter:a", atempo_chain(audio_speed)]
    cmd += ["-c:a", "aac", "-movflags", "+faststart", outp]
    run_ffmpeg(cmd, log_cb)

def apply_image_watermark_and_audio(inp, outp, wm_path, ratio, opacity, pos, mx, my, audio_speed, grading_vf, log_cb):
    si = get_stream_info(inp)
    has_audio = bool(si.get("sr"))
    W = si.get("width") or 1920
    wm_w = max(16, int((W * float(ratio)) / 100.0))

    pos = (pos or "Kanan-Bawah").lower()
    if "kiri" in pos and "atas" in pos:      x = str(int(mx));            y = str(int(my))
    elif "kiri" in pos and "bawah" in pos:   x = str(int(mx));            y = "H-h-{}".format(int(my))
    elif "kanan" in pos and "atas" in pos:   x = "W-w-{}".format(int(mx)); y = str(int(my))
    elif "tengah" in pos or "center" in pos: x = "(W-w)/2";               y = "(H-h)/2"
    else:                                    x = "W-w-{}".format(int(mx)); y = "H-h-{}".format(int(my))

    parts = []
    base = "[0:v]"
    if grading_vf:
        parts.append(f"[0:v]{grading_vf}[g]"); base = "[g]"
    parts.append(f"[1:v]scale={wm_w}:-1,format=rgba,colorchannelmixer=aa={max(0.0, min(1.0, float(opacity)))}[wm]")
    parts.append(f"{base}[wm]overlay={x}:{y}:format=auto,format=yuv420p[v]")
    filter_v = ";".join(parts)

    cmd = ["ffmpeg","-y","-i",inp,"-i",wm_path,"-filter_complex",filter_v,"-map","[v]","-map","0:a?"]
    if has_audio and abs(float(audio_speed) - 1.0) > 1e-6:
        cmd += ["-filter:a", atempo_chain(audio_speed)]
    cmd += ["-c:v","libx264","-preset","medium","-crf","18","-c:a","aac","-movflags","+faststart", outp]
    run_ffmpeg(cmd, log_cb)

def apply_text_watermark_and_audio(inp, outp, text, fontfile, size, color, opacity, pos, mx, my, audio_speed, grading_vf, log_cb):
    si = get_stream_info(inp)
    has_audio = bool(si.get("sr"))
    t = _esc_drawtext(text)
    ff = fontfile if fontfile else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    col = normalize_color(color)
    alpha = max(0.0, min(1.0, float(opacity)))

    pos_l = (pos or "Kanan-Bawah").lower()
    if "kiri" in pos_l and "atas" in pos_l:      x = str(int(mx));                     y = str(int(my))
    elif "kiri" in pos_l and "bawah" in pos_l:   x = str(int(mx));                     y = "(H-text_h)-{}".format(int(my))
    elif "kanan" in pos_l and "atas" in pos_l:   x = "(W-text_w)-{}".format(int(mx));  y = str(int(my))
    elif "tengah" in pos_l or "center" in pos_l: x = "(W-text_w)/2";                   y = "(H-text_h)/2"
    else:                                        x = "(W-text_w)-{}".format(int(mx));  y = "(H-text_h)-{}".format(int(my))

    draw = "drawtext=text='{t}':fontfile='{ff}':fontsize={fs}:fontcolor={fc}@{op}:x={x}:y={y}:box=1:boxcolor=black@0.35:boxborderw=8".format(
        t=t, ff=ff, fs=int(size), fc=col, op=alpha, x=x, y=y
    )
    parts = []
    base = "[0:v]"
    if grading_vf:
        parts.append(f"[0:v]{grading_vf}[g]"); base = "[g]"
    parts.append(f"{base}{draw},format=yuv420p[v]")
    filter_v = ";".join(parts)

    cmd = ["ffmpeg","-y","-i",inp,"-filter_complex",filter_v,"-map","[v]","-map","0:a?"]
    if has_audio and abs(float(audio_speed) - 1.0) > 1e-6:
        cmd += ["-filter:a", atempo_chain(audio_speed)]
    cmd += ["-c:v","libx264","-preset","medium","-crf","18","-c:a","aac","-movflags","+faststart", outp]
    run_ffmpeg(cmd, log_cb)

# ===================== Title/Desc/Hashtag generator =====================
_SYNONYM = {
    "tutorial":["panduan","cara lengkap","langkah-langkah","petunjuk"],
    "cara":["panduan","tips","langkah"],
    "tips":["kiat","panduan singkat","trik"],
    "trik":["tips","jurus","kiat"],
    "review":["ulasan","tinjauan","bahasan"],
    "unboxing":["buka kotak","unbox","hands-on"],
    "vlog":["jurnal","video blog","catatan"],
    "terbaru":["terkini","update terbaru","mutakhir"],
    "resmi":["official","resmi"],
    "cepat":["kilat","ringkas","singkat"],
    "lengkap":["komplit","menyeluruh","komprehensif"],
    "sederhana":["mudah","ringkas","simple"],
    "listrik":["kelistrikan","listrik"],
    "siapkan":["persiapkan","bersiap"],
    "siap":["bersiap","siapkan"],
    "program":["inisiatif","agenda"],
    "strategi":["pendekatan","cara"],
    "kebijakan":["policy","aturan"],
    "andalan":["andal","stabil"],
}
_STOPWORDS = set(["dan","yang","untuk","dengan","pada","di","ke","dari","atau","ini","itu",
                  "agar","akan","adalah","dalam","saat","oleh","para","kami","kita","anda",
                  "video","mp4","the","of","a","an"])

def _split_tokens(name):
    tokens_raw = re.split(r"[^A-Za-z0-9]+", name)
    tokens_raw = [t for t in tokens_raw if t]
    upper_set = set([t for t in tokens_raw if t.upper()==t and re.search(r"[A-Z]", t)])
    return tokens_raw, upper_set

def _seeded_random(name):
    h = hashlib.md5(name.encode("utf-8")).hexdigest()
    seed = int(h[:8], 16)
    return random.Random(seed)

def _synonymize_words(tokens_raw, rnd):
    out = []
    for t in tokens_raw:
        low = t.lower(); base = re.sub(r"\d+","",low)
        repl = None
        if base in _SYNONYM:
            cand = [c for c in _SYNONYM[base] if c != base]
            if cand: repl = rnd.choice(cand)
        out.append(repl if repl else low)
    return out

def _smart_titlecase(words_syn, upper_set, original_tokens):
    res = []
    for w in words_syn:
        orig = None
        for ot in original_tokens:
            if ot.lower()==w.lower():
                orig = ot; break
        res.append(orig if (orig and orig in upper_set) else (w[:1].upper()+w[1:]))
    return re.sub(r"\s+"," "," ".join([t for t in res if t])).strip()

def _keywords_for_hashtags(words, limit=12):
    keys = []
    for w in words:
        wl = re.sub(r"[^a-z0-9]+","", w.lower())
        if wl and wl not in _STOPWORDS and not wl.isdigit() and len(wl)>=3 and wl not in keys:
            keys.append(wl)
        if len(keys)>=limit: break
    return keys[:limit]

def _truncate(s, n):
    return s if len(s)<=n else (s[:n-1] + "…")

def _compose_titles(tokens_raw, words_syn, upper_set, rnd):
    base = _smart_titlecase(words_syn, upper_set, tokens_raw)
    callouts = ["Update Terbaru","Info Lengkap","Yang Perlu Kamu Tahu","Penjelasan Mudah","Kilas Cepat","Fakta Penting","Ringkasan","Sorotan Utama","Bahasan Tuntas"]
    connectors = [": "," — "," | "," - "," · "]
    addons = ["(Komplit)","(Resmi)","(Ringkas)","(Praktis)","(Terbaru)"]
    head_n = rnd.randint(3, min(6, len(words_syn))) if words_syn else 3
    head_title = _smart_titlecase(words_syn[:head_n], upper_set, tokens_raw)
    t1 = _truncate(base + rnd.choice(connectors) + rnd.choice(callouts), 95)
    t2 = _truncate(rnd.choice(callouts) + rnd.choice(connectors) + head_title, 95)
    t3 = _truncate(base + " " + rnd.choice(addons), 95)
    titles = []
    for t in [t1,t2,t3]:
        if t not in titles: titles.append(t)
    while len(titles)<3: titles.append(_truncate(base,95))
    return titles[:3]

def _compose_descriptions(name_no_ext, words_syn, intro_text, outro_text, rnd):
    subject = " ".join([w for w in words_syn[:8]]) or "topik utama"
    verbs1 = ["membahas","mengulas","menjelaskan","mengupas","merangkum"]
    verbs2 = ["kamu akan mengetahui","kamu akan melihat","kami tunjukkan","kami bahas tuntas","kamu akan paham"]
    benefit = ["secara ringkas namun padat","dengan contoh yang mudah diikuti","tanpa berbelit-belit","dari dasar hingga poin penting","dengan langkah yang jelas"]
    ctas = [
        "Jangan lupa dukung dengan like, share, dan subscribe agar tidak ketinggalan video berikutnya.",
        "Klik like & subscribe kalau konten seperti ini bermanfaat buatmu.",
        "Dukung channel ini dengan like, komentar, dan subscribe—terima kasih!",
    ]
    extras = ["Jika kamu punya pertanyaan atau saran, silakan tulis di kolom komentar.",
              "Bagikan video ini ke teman yang membutuhkan.",
              "Simpan ke playlist agar mudah ditemukan kembali."]
    part_intro = []
    if (intro_text or "").strip(): part_intro.append('intro "' + intro_text.strip() + '"')
    if (outro_text or "").strip(): part_intro.append('outro "' + outro_text.strip() + '"')
    io_line = (" Video juga dilengkapi " + " dan ".join(part_intro) + ".") if part_intro else ""
    d1 = ["Di video ini, kami {} {}.".format(random.choice(verbs1), subject),
          "{} {}".format(random.choice(verbs2).capitalize(), random.choice(benefit)) + ".",
          "Semoga penjelasan ini membantu kamu memahami konteks dan latar belakangnya lebih baik." + io_line,
          random.choice(ctas), random.choice(extras)]
    d2 = ["Konten kali ini berfokus pada {} dengan pendekatan yang mudah dipahami.".format(subject),
          "Kami merangkum poin esensial, memberi gambaran langkah demi langkah, serta tips praktis yang bisa langsung dicoba.",
          "Tonton sampai selesai untuk mendapatkan manfaat penuh dan contoh penerapan di situasi nyata." + io_line,
          random.choice(ctas), random.choice(extras)]
    return " ".join(d1), " ".join(d2)

def gen_youtube_pack(filepath, intro_text, outro_text):
    base = os.path.basename(filepath)
    name_no_ext = os.path.splitext(base)[0]
    rnd = _seeded_random(name_no_ext)
    tokens_raw, upper_set = _split_tokens(name_no_ext)
    if not tokens_raw: tokens_raw = ["Video","Baru"]
    words_syn = _synonymize_words(tokens_raw, rnd)
    titles = _compose_titles(tokens_raw, words_syn, upper_set, rnd)
    desc1, desc2 = _compose_descriptions(name_no_ext, words_syn, intro_text, outro_text, rnd)
    hashtags = ["#" + h for h in _keywords_for_hashtags(words_syn, limit=12)]
    return titles, [desc1, desc2], " ".join(hashtags)

# ===================== GUI =====================
class App:
    def __init__(self, root):
        self.root = root
        root.title("YouTube Batch (Mini): Intro/Outro + Watermark Teks/Gambar — Timpa File Asli")
        apply_compact_theme(root)

        # ---------- state ----------
        self.mains = []
        self.intro_text = StringVar(value="Selamat Datang")
        self.intro_dur  = StringVar(value="3")
        self.outro_text = StringVar(value="Terima Kasih")
        self.outro_dur  = StringVar(value="2.5")
        self.font_path  = StringVar(value="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        self.font_size  = StringVar(value="34")
        self.bg_choice  = StringVar(value="hitam")
        self.bg_custom  = StringVar(value="#000000")
        self.font_choice= StringVar(value="putih")
        self.font_custom= StringVar(value="#ffffff")
        self.force_target = IntVar(value=0)
        self.t_w = StringVar(value="1920"); self.t_h = StringVar(value="1080"); self.t_fps = StringVar(value="30")
        self.audio_speed = StringVar(value="1.0")

        # Grading
        self.grading_enable = IntVar(value=0)
        self.g_bri = StringVar(value="0.0")
        self.g_con = StringVar(value="1.0")
        self.g_sat = StringVar(value="1.0")
        self.g_gam = StringVar(value="1.0")
        self.g_hue = StringVar(value="0.0")

        # Watermark
        self.wm_enable = IntVar(value=0)
        self.wm_mode   = StringVar(value="text")
        self.wm_pos    = StringVar(value="Kanan-Bawah")
        self.wm_opacity= StringVar(value="0.85")
        self.wm_mx     = StringVar(value="16")
        self.wm_my     = StringVar(value="12")
        self.wm_text   = StringVar(value="© Channel Kamu")
        self.wmt_size  = StringVar(value="24")
        self.wmt_color_choice = StringVar(value="putih")
        self.wmt_color_custom = StringVar(value="#ffffff")
        self.wmt_font_path = StringVar(value="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        self.wm_path   = StringVar(value="")
        self.wm_ratio  = StringVar(value="14")

        self.result_data = []

        # grid root
        root.columnconfigure(0, weight=1)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=0)  # baris atas
        root.rowconfigure(1, weight=0)  # baris tengah
        root.rowconfigure(2, weight=1)  # baris bawah fleksibel

        # ----- frame -----
        lf_src = ttk.LabelFrame(root, text="Video Utama", style="Compact.TLabelframe")
        lf_intro = ttk.LabelFrame(root, text="Intro / Outro (Teks)", style="Compact.TLabelframe")
        lf_fmt = ttk.LabelFrame(root, text="Format, Audio & Watermark", style="Compact.TLabelframe")
        lf_yout = ttk.LabelFrame(root, text="Hasil: Judul/Deskripsi/Hashtag + Copy", style="Compact.TLabelframe")
        lf_log = ttk.LabelFrame(root, text="Log", style="Compact.TLabelframe")

        # ATAS-KANAN span 2 baris → ruang kosong hilang
        lf_src.grid(row=0, column=0, sticky="nsew", padx=PADX, pady=PADY)
        lf_fmt.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=PADX, pady=PADY)

        # TENGAH-KIRI
        lf_intro.grid(row=1, column=0, sticky="nsew", padx=PADX, pady=PADY)

        # BAWAH: fleksibel
        lf_yout.grid(row=2, column=0, sticky="nsew", padx=PADX, pady=PADY)
        lf_log.grid(row=2, column=1, sticky="nsew", padx=PADX, pady=PADY)

        # ---------- Video Utama ----------
        lf_src.columnconfigure(0, weight=1)
        self.listbox = Listbox(lf_src, height=LISTBOX_HEIGHT, selectmode=EXTENDED, exportselection=False)
        self.listbox.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=6, pady=6)
        ttk.Button(lf_src, text="Tambah…", command=self.add_mains).grid(row=1, column=0, sticky="w", padx=6, pady=(0,6))
        ttk.Button(lf_src, text="Hapus", command=self.remove_selected).grid(row=1, column=1, sticky="w", padx=6, pady=(0,6))
        ttk.Button(lf_src, text="Bersihkan", command=self.clear_mains).grid(row=1, column=2, sticky="e", padx=6, pady=(0,6))

        # ---------- Intro/Outro ----------
        ttk.Label(lf_intro, text="Teks Intro").grid(row=0, column=0, sticky="w", padx=6, pady=2)
        ttk.Entry(lf_intro, textvariable=self.intro_text, width=28).grid(row=0, column=1, sticky="we", padx=6, pady=2)
        ttk.Label(lf_intro, text="Durasi (d)").grid(row=0, column=2, sticky="w", padx=6, pady=2)
        ttk.Entry(lf_intro, textvariable=self.intro_dur, width=6).grid(row=0, column=3, sticky="w", padx=6, pady=2)

        ttk.Label(lf_intro, text="Teks Outro").grid(row=1, column=0, sticky="w", padx=6, pady=2)
        ttk.Entry(lf_intro, textvariable=self.outro_text, width=28).grid(row=1, column=1, sticky="we", padx=6, pady=2)
        ttk.Label(lf_intro, text="Durasi (d)").grid(row=1, column=2, sticky="w", padx=6, pady=2)
        ttk.Entry(lf_intro, textvariable=self.outro_dur, width=6).grid(row=1, column=3, sticky="w", padx=6, pady=2)

        color_labels = ["hitam","putih","merah","biru","hijau","kuning","jingga","ungu","abu-abu","navy","biru muda","custom"]
        ttk.Label(lf_intro, text="Warna Latar").grid(row=2, column=0, sticky="w", padx=6, pady=2)
        self.cb_bg = ttk.Combobox(lf_intro, textvariable=self.bg_choice, values=color_labels, state="readonly", width=12)
        self.cb_bg.grid(row=2, column=1, sticky="w", padx=6, pady=2)
        ttk.Label(lf_intro, text="Hex (#RRGGBB)").grid(row=2, column=2, sticky="e", padx=6, pady=2)
        self.e_bg_hex = ttk.Entry(lf_intro, textvariable=self.bg_custom, width=10)
        self.e_bg_hex.grid(row=2, column=3, sticky="w", padx=6, pady=2)

        ttk.Label(lf_intro, text="Warna Font").grid(row=3, column=0, sticky="w", padx=6, pady=2)
        self.cb_font = ttk.Combobox(lf_intro, textvariable=self.font_choice, values=color_labels, state="readonly", width=12)
        self.cb_font.grid(row=3, column=1, sticky="w", padx=6, pady=2)
        ttk.Label(lf_intro, text="Hex (#RRGGBB)").grid(row=3, column=2, sticky="e", padx=6, pady=2)
        self.e_font_hex = ttk.Entry(lf_intro, textvariable=self.font_custom, width=10)
        self.e_font_hex.grid(row=3, column=3, sticky="w", padx=6, pady=2)

        ttk.Label(lf_intro, text="Font Path").grid(row=4, column=0, sticky="w", padx=6, pady=2)
        ttk.Entry(lf_intro, textvariable=self.font_path, width=28).grid(row=4, column=1, sticky="we", padx=6, pady=2)
        ttk.Label(lf_intro, text="Ukuran").grid(row=4, column=2, sticky="w", padx=6, pady=2)
        ttk.Entry(lf_intro, textvariable=self.font_size, width=6).grid(row=4, column=3, sticky="w", padx=6, pady=2)

        # ---------- Format, Audio & Watermark ----------
        lf_fmt.columnconfigure(1, weight=1)
        lf_fmt.columnconfigure(3, weight=1)

        self.cb_force = ttk.Checkbutton(lf_fmt, text="Target manual (W,H,FPS)", variable=self.force_target, command=self._toggle_target)
        self.cb_force.grid(row=0, column=0, columnspan=6, sticky="w", padx=6, pady=2)
        ttk.Label(lf_fmt, text="W").grid(row=1, column=0, sticky="e", padx=(6,0), pady=2)
        self.e_w = ttk.Entry(lf_fmt, textvariable=self.t_w, width=6); self.e_w.grid(row=1, column=1, sticky="w", padx=(4,6), pady=2)
        ttk.Label(lf_fmt, text="H").grid(row=1, column=2, sticky="e", padx=(6,0), pady=2)
        self.e_h = ttk.Entry(lf_fmt, textvariable=self.t_h, width=6); self.e_h.grid(row=1, column=3, sticky="w", padx=(4,6), pady=2)
        ttk.Label(lf_fmt, text="FPS").grid(row=1, column=4, sticky="e", padx=(6,0), pady=2)
        self.e_fps = ttk.Entry(lf_fmt, textvariable=self.t_fps, width=6); self.e_fps.grid(row=1, column=5, sticky="w", padx=(4,6), pady=2)

        ttk.Label(lf_fmt, text="Kecepatan Audio").grid(row=2, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(lf_fmt, textvariable=self.audio_speed, width=8).grid(row=2, column=1, sticky="w", padx=6, pady=6)

        lf_grade = ttk.LabelFrame(lf_fmt, text="Grading (opsional)")
        lf_grade.grid(row=3, column=0, columnspan=6, sticky="we", padx=6, pady=(4,2))
        ttk.Checkbutton(lf_grade, text="Aktifkan grading", variable=self.grading_enable, command=self._toggle_grading_fields)\
            .grid(row=0, column=0, sticky="w", padx=6, pady=2)
        ttk.Label(lf_grade, text="Brightness").grid(row=1, column=0, sticky="e", padx=6, pady=2)
        self.e_g_bri = ttk.Entry(lf_grade, textvariable=self.g_bri, width=6); self.e_g_bri.grid(row=1, column=1, sticky="w", padx=2, pady=2)
        ttk.Label(lf_grade, text="Contrast").grid(row=1, column=2, sticky="e", padx=6, pady=2)
        self.e_g_con = ttk.Entry(lf_grade, textvariable=self.g_con, width=6); self.e_g_con.grid(row=1, column=3, sticky="w", padx=2, pady=2)
        ttk.Label(lf_grade, text="Saturation").grid(row=1, column=4, sticky="e", padx=6, pady=2)
        self.e_g_sat = ttk.Entry(lf_grade, textvariable=self.g_sat, width=6); self.e_g_sat.grid(row=1, column=5, sticky="w", padx=2, pady=2)
        ttk.Label(lf_grade, text="Gamma").grid(row=2, column=0, sticky="e", padx=6, pady=2)
        self.e_g_gam = ttk.Entry(lf_grade, textvariable=self.g_gam, width=6); self.e_g_gam.grid(row=2, column=1, sticky="w", padx=2, pady=2)
        ttk.Label(lf_grade, text="Hue (°)").grid(row=2, column=2, sticky="e", padx=6, pady=2)
        self.e_g_hue = ttk.Entry(lf_grade, textvariable=self.g_hue, width=6); self.e_g_hue.grid(row=2, column=3, sticky="w", padx=2, pady=2)

        # Watermark
        ttk.Label(lf_fmt, text="Teks WM").grid(row=4, column=0, sticky="w", padx=6, pady=2)
        self.e_wm_text = ttk.Entry(lf_fmt, textvariable=self.wm_text, width=28); self.e_wm_text.grid(row=4, column=1, columnspan=4, sticky="we", padx=6, pady=2)

        ttk.Checkbutton(lf_fmt, text="Aktifkan watermark", variable=self.wm_enable, command=self._toggle_wm_mode)\
            .grid(row=5, column=0, columnspan=3, sticky="w", padx=6, pady=(4,2))
        ttk.Radiobutton(lf_fmt, text="Teks", variable=self.wm_mode, value="text", command=self._toggle_wm_mode)\
            .grid(row=5, column=4, sticky="e", padx=6, pady=(4,2))
        ttk.Radiobutton(lf_fmt, text="Gambar", variable=self.wm_mode, value="image", command=self._toggle_wm_mode)\
            .grid(row=5, column=5, sticky="w", padx=0,  pady=(4,2))

        ttk.Label(lf_fmt, text="Warna").grid(row=6, column=0, sticky="w", padx=6, pady=2)
        self.cb_wmt_color = ttk.Combobox(lf_fmt, values=["hitam","putih","merah","biru","hijau","kuning","jingga","ungu","abu-abu","navy","biru muda","custom"],
                                         textvariable=self.wmt_color_choice, state="readonly", width=12)
        self.cb_wmt_color.grid(row=6, column=1, sticky="w", padx=6, pady=2)
        ttk.Label(lf_fmt, text="Hex").grid(row=6, column=2, sticky="e", padx=6, pady=2)
        self.e_wmt_hex = ttk.Entry(lf_fmt, textvariable=self.wmt_color_custom, width=10); self.e_wmt_hex.grid(row=6, column=3, sticky="w", padx=6, pady=2)
        ttk.Label(lf_fmt, text="Ukuran").grid(row=6, column=4, sticky="e", padx=6, pady=2)
        self.e_wmt_size = ttk.Entry(lf_fmt, textvariable=self.wmt_size, width=6); self.e_wmt_size.grid(row=6, column=5, sticky="w", padx=6, pady=2)

        ttk.Label(lf_fmt, text="Font WM").grid(row=7, column=0, sticky="w", padx=6, pady=2)
        self.e_wmt_font = ttk.Entry(lf_fmt, textvariable=self.wmt_font_path, width=28); self.e_wmt_font.grid(row=7, column=1, columnspan=4, sticky="we", padx=6, pady=2)

        ttk.Label(lf_fmt, text="File (PNG/JPG)").grid(row=8, column=0, sticky="w", padx=6, pady=2)
        self.e_wm_path = ttk.Entry(lf_fmt, textvariable=self.wm_path, width=28); self.e_wm_path.grid(row=8, column=1, columnspan=4, sticky="we", padx=6, pady=2)
        self.btn_pick_wm = ttk.Button(lf_fmt, text="Pilih…", command=self.pick_wm); self.btn_pick_wm.grid(row=8, column=5, sticky="e", padx=6, pady=2)

        ttk.Label(lf_fmt, text="% lebar").grid(row=9, column=0, sticky="e", padx=6, pady=2)
        self.e_wm_ratio = ttk.Entry(lf_fmt, textvariable=self.wm_ratio, width=6); self.e_wm_ratio.grid(row=9, column=1, sticky="w", padx=6, pady=2)
        ttk.Label(lf_fmt, text="Posisi").grid(row=9, column=2, sticky="e", padx=6, pady=2)
        self.cb_wm_pos = ttk.Combobox(lf_fmt, values=["Kiri-Atas","Kanan-Atas","Kiri-Bawah","Kanan-Bawah","Tengah"], textvariable=self.wm_pos, state="readonly", width=12)
        self.cb_wm_pos.grid(row=9, column=3, sticky="w", padx=6, pady=2)
        ttk.Label(lf_fmt, text="Opacity").grid(row=9, column=4, sticky="e", padx=6, pady=2)
        self.e_wm_opacity = ttk.Entry(lf_fmt, textvariable=self.wm_opacity, width=6); self.e_wm_opacity.grid(row=9, column=5, sticky="w", padx=6, pady=2)

        ttk.Label(lf_fmt, text="Margin X").grid(row=10, column=4, sticky="e", padx=6, pady=2)
        self.e_wm_mx = ttk.Entry(lf_fmt, textvariable=self.wm_mx, width=6); self.e_wm_mx.grid(row=10, column=5, sticky="w", padx=6, pady=2)
        ttk.Label(lf_fmt, text="Margin Y").grid(row=11, column=4, sticky="e", padx=6, pady=2)
        self.e_wm_my = ttk.Entry(lf_fmt, textvariable=self.wm_my, width=6); self.e_wm_my.grid(row=11, column=5, sticky="w", padx=6, pady=2)

        self.btn_start = ttk.Button(lf_fmt, text="Mulai Proses (Batch)", command=self.start)
        self.btn_start.grid(row=12, column=0, columnspan=6, sticky="e", padx=6, pady=(4, 2))

        # ---------- Hasil (scrollable + copy) ----------
        lf_yout.columnconfigure(0, weight=1); lf_yout.rowconfigure(1, weight=1)
        ttk.Button(lf_yout, text="Salin Semua", command=self.copy_all_results).grid(row=0, column=0, sticky="e", padx=6, pady=(4,2))
        self.res_canvas = Canvas(lf_yout, highlightthickness=0, height=RES_CANVAS_H)
        self.res_scroll = ttk.Scrollbar(lf_yout, orient="vertical", command=self.res_canvas.yview)
        self.res_canvas.configure(yscrollcommand=self.res_scroll.set)
        self.res_canvas.grid(row=1, column=0, sticky="nsew", padx=6, pady=6)
        self.res_scroll.grid(row=1, column=1, sticky="ns", padx=(0,6), pady=6)
        self.results_frame = ttk.Frame(self.res_canvas)
        self.res_canvas.create_window((0,0), window=self.results_frame, anchor="nw")
        self.results_frame.bind("<Configure>", lambda e: self.res_canvas.configure(scrollregion=self.res_canvas.bbox("all")))

        # ---------- Log ----------
        lf_log.columnconfigure(0, weight=1); lf_log.rowconfigure(0, weight=1)
        self.log = ScrolledText(lf_log, height=LOG_HEIGHT)
        self.log.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)

        # init & bindings
        self.cb_bg.bind("<<ComboboxSelected>>", lambda e: self._toggle_color_fields())
        self.cb_font.bind("<<ComboboxSelected>>", lambda e: self._toggle_color_fields())
        self.cb_wmt_color.bind("<<ComboboxSelected>>", lambda e: self._toggle_color_fields())
        root.bind("<Control-Return>", lambda e: self.start()); root.bind("<F5>", lambda e: self.start())

        self._toggle_target(); self._toggle_color_fields(); self._toggle_wm_mode(); self._toggle_grading_fields()

        # ukuran awal responsif (90% layar, ter-center)
        center_and_size(root, 0.9, 0.9, min_w=980, min_h=640)

    # ---------------- helpers ----------------
    def _toggle_target(self):
        st = NORMAL if self.force_target.get() == 1 else DISABLED
        self.e_w.config(state=st); self.e_h.config(state=st); self.e_fps.config(state=st)

    def _toggle_color_fields(self):
        self.e_bg_hex.config(state=(NORMAL if self.bg_choice.get()=="custom" else DISABLED))
        self.e_font_hex.config(state=(NORMAL if self.font_choice.get()=="custom" else DISABLED))
        self.e_wmt_hex.config(state=(NORMAL if self.wmt_color_choice.get()=="custom" else DISABLED))

    def _toggle_wm_mode(self):
        enabled = (self.wm_enable.get() == 1)
        is_text = (self.wm_mode.get() == "text")
        for w in [self.e_wm_text, self.cb_wmt_color, self.e_wmt_hex, self.e_wmt_size, self.e_wmt_font]:
            w.config(state=(NORMAL if (enabled and is_text) else DISABLED))
        for w in [self.e_wm_path, self.btn_pick_wm, self.e_wm_ratio]:
            w.config(state=(NORMAL if (enabled and not is_text) else DISABLED))
        for w in [self.cb_wm_pos, self.e_wm_opacity, self.e_wm_mx, self.e_wm_my]:
            w.config(state=(NORMAL if enabled else DISABLED))

    def _toggle_grading_fields(self):
        st = NORMAL if self.grading_enable.get() == 1 else DISABLED
        for w in [self.e_g_bri, self.e_g_con, self.e_g_sat, self.e_g_gam, self.e_g_hue]:
            w.config(state=st)

    def build_grading_vf(self):
        if self.grading_enable.get() != 1:
            return None
        try:
            bri = float(self.g_bri.get() or "0.0")
            con = float(self.g_con.get() or "1.0")
            sat = float(self.g_sat.get() or "1.0")
            gam = float(self.g_gam.get() or "1.0")
            hue = float(self.g_hue.get() or "0.0")
        except Exception:
            return None
        parts = []
        eq_params = []
        if abs(bri) > 1e-6:           eq_params.append(f"brightness={bri:.3f}")
        if abs(con - 1.0) > 1e-6:     eq_params.append(f"contrast={con:.3f}")
        if abs(sat - 1.0) > 1e-6:     eq_params.append(f"saturation={sat:.3f}")
        if abs(gam - 1.0) > 1e-6:     eq_params.append(f"gamma={gam:.3f}")
        if eq_params: parts.append("eq=" + ":".join(eq_params))
        if abs(hue) > 1e-6: parts.append(f"hue=h={hue:.3f}*PI/180")
        return ",".join(parts) if parts else None

    def add_result_block(self, file_path, titles, descriptions, hashtags):
        base = os.path.basename(file_path)
        lf = ttk.LabelFrame(self.results_frame, text=base)
        lf.pack(fill="x", padx=6, pady=6)

        ttk.Label(lf, text="Judul (3 opsi):").grid(row=0, column=0, sticky="w", padx=6, pady=(6,2))
        for i, t in enumerate(titles, start=1):
            e = ttk.Entry(lf, width=RES_ENTRY_WIDTH)
            e.insert(0, t)
            e.configure(state="readonly")
            e.grid(row=i, column=0, sticky="we", padx=6, pady=2)
            ttk.Button(lf, text="Copy", command=lambda txt=t: self.copy_text(txt)).grid(row=i, column=1, sticky="e", padx=6, pady=2)

        ttk.Label(lf, text="Deskripsi (2 opsi):").grid(row=4, column=0, sticky="w", padx=6, pady=(8,2))
        for j, d in enumerate(descriptions, start=1):
            st = ScrolledText(lf, width=RES_DESC_WIDTH, height=RES_DESC_HEIGHT, wrap="word")
            st.insert("1.0", d)
            st.configure(state="disabled")
            st.grid(row=4+j, column=0, sticky="we", padx=6, pady=2)
            ttk.Button(lf, text="Copy", command=lambda txt=d: self.copy_text(txt)).grid(row=4+j, column=1, sticky="e", padx=6, pady=2)

        ttk.Label(lf, text="Hashtag:").grid(row=7, column=0, sticky="w", padx=6, pady=(8,2))
        ehash = ttk.Entry(lf, width=RES_ENTRY_WIDTH)
        ehash.insert(0, hashtags)
        ehash.configure(state="readonly")
        ehash.grid(row=8, column=0, sticky="we", padx=6, pady=2)
        ttk.Button(lf, text="Copy", command=lambda txt=hashtags: self.copy_text(txt)).grid(row=8, column=1, sticky="e", padx=6, pady=2)

        lf.columnconfigure(0, weight=1)
        self.result_data.append({"file": base, "titles": titles, "descs": descriptions, "tags": hashtags})

    # ---------------- actions ----------------
    def pick_wm(self):
        p = filedialog.askopenfilename(title="Pilih gambar watermark",
            filetypes=[("Gambar","*.png *.jpg *.jpeg *.webp *.bmp"),("Semua","*.*")])
        if p: self.wm_path.set(p)

    def add_mains(self):
        paths = filedialog.askopenfilenames(title="Pilih Video Utama (multi)",
            filetypes=[("Video","*.mp4 *.mov *.mkv *.m4v *.avi"), ("All files","*.*")])
        for p in paths:
            if p and p not in self.mains:
                self.mains.append(p); self.listbox.insert(END, p)

    def remove_selected(self):
        sel = list(self.listbox.curselection()); sel.reverse()
        for idx in sel:
            path = self.listbox.get(idx)
            self.listbox.delete(idx)
            try: self.mains.remove(path)
            except ValueError: pass

    def clear_mains(self):
        self.listbox.delete(0, END); self.mains = []

    def log_cb(self, msg):
        self.log.insert(END, msg); self.log.see(END); self.root.update_idletasks()

    def copy_text(self, text):
        self.root.clipboard_clear(); self.root.clipboard_append(text)
        self.log_cb("Tersalin ke clipboard.\n")

    def copy_all_results(self):
        lines = []
        for d in self.result_data:
            lines.append("=== " + d["file"])
            for i, t in enumerate(d["titles"], start=1):
                lines.append("Judul {}:".format(i)); lines.append(t); lines.append("")
            for j, de in enumerate(d["descs"], start=1):
                lines.append("Deskripsi {}:".format(j)); lines.append(de); lines.append("")
            lines.append("Hashtag:"); lines.append(d["tags"]); lines.append("")
            lines.append("-"*40); lines.append("")
        self.copy_text("\n".join(lines).strip())

    def start(self):
        if not self.mains:
            self.log_cb("Tambahkan minimal 1 video.\n"); return
        if self.bg_choice.get()=="custom" and not is_hex_color(self.e_bg_hex.get().strip()):
            self.log_cb("Hex latar tidak valid. Gunakan #RRGGBB.\n"); return
        if self.font_choice.get()=="custom" and not is_hex_color(self.e_font_hex.get().strip()):
            self.log_cb("Hex font tidak valid. Gunakan #RRGGBB.\n"); return
        if self.wm_enable.get()==1 and self.wm_mode.get()=="text" and self.wmt_color_choice.get()=="custom" and not is_hex_color(self.e_wmt_hex.get().strip()):
            self.log_cb("Hex warna watermark teks tidak valid.\n"); return
        try:
            intro_d = float(self.intro_dur.get() or "0")
            outro_d = float(self.outro_dur.get() or "0")
            a_speed = float(self.audio_speed.get() or "1.0")
            wm_ratio = float(self.wm_ratio.get() or "14")
            wm_opacity = float(self.wm_opacity.get() or "0.85")
            wm_mx = int(self.wm_mx.get() or "16")
            wm_my = int(self.wm_my.get() or "12")
            wmt_size = int(self.wmt_size.get() or "24")
        except Exception:
            self.log_cb("Ada input angka yang tidak valid.\n"); return

        def worker():
            ok = 0; fail = 0
            for i, main in enumerate(self.mains, start=1):
                self.log_cb("\n==== [{} / {}] {} ====\n".format(i, len(self.mains), os.path.basename(main)))
                if not os.path.isfile(main):
                    self.log_cb("Lewati: file tidak ditemukan.\n"); fail += 1; continue
                si = get_stream_info(main)
                W = int(self.t_w.get()) if self.force_target.get()==1 else (si["width"] or 1920)
                H = int(self.t_h.get()) if self.force_target.get()==1 else (si["height"] or 1080)
                FPS = int(self.t_fps.get()) if self.force_target.get()==1 else (int(round(si["fps"])) if si["fps"] else 30)
                SR = 48000
                bg_color = resolve_color(self.bg_choice.get(), self.e_bg_hex.get(), "black")
                font_color = resolve_color(self.font_choice.get(), self.e_font_hex.get(), "white")
                fontfile = self.font_path.get().strip()
                fontsize = int(self.font_size.get() or "34")

                rootp, ext = os.path.splitext(main)
                tmp_intro = None; tmp_main = None; tmp_outro = None
                tmp_join = rootp + ".__joined__.mp4"
                tmp_final = rootp + ".__final__.mp4"
                try:
                    if (self.intro_text.get() or "").strip():
                        tmp_intro = tempfile.mktemp(suffix="_intro.mp4")
                        make_text_clip(self.intro_text.get(), tmp_intro, W, H, FPS, intro_d, fontfile, fontsize, font_color, bg_color, self.log_cb)
                    if (self.outro_text.get() or "").strip():
                        tmp_outro = tempfile.mktemp(suffix="_outro.mp4")
                        make_text_clip(self.outro_text.get(), tmp_outro, W, H, FPS, outro_d, fontfile, fontsize, font_color, bg_color, self.log_cb)
                    tmp_main = tempfile.mktemp(suffix="_main_norm.mp4")
                    self.log_cb("Normalisasi ke {}x{} @ {}fps, audio {}Hz.\n".format(W,H,FPS,SR))
                    normalize_to_target(main, tmp_main, W, H, FPS, SR, self.log_cb)

                    parts = []
                    if tmp_intro: parts.append(tmp_intro)
                    parts.append(tmp_main)
                    if tmp_outro: parts.append(tmp_outro)
                    concat_stream_copy(parts, tmp_join, self.log_cb)

                    grading_vf = self.build_grading_vf()

                    if self.wm_enable.get()==1:
                        if self.wm_mode.get()=="image" and os.path.isfile(self.wm_path.get().strip()):
                            apply_image_watermark_and_audio(tmp_join, tmp_final, self.wm_path.get().strip(),
                                wm_ratio, wm_opacity, self.wm_pos.get(), wm_mx, wm_my, a_speed, grading_vf, self.log_cb)
                        elif self.wm_mode.get()=="text" and (self.wm_text.get() or "").strip():
                            text_color = resolve_color(self.wmt_color_choice.get(), self.e_wmt_hex.get(), "white")
                            apply_text_watermark_and_audio(tmp_join, tmp_final, self.wm_text.get().strip(),
                                self.wmt_font_path.get().strip(), wmt_size, text_color, wm_opacity,
                                self.wm_pos.get(), wm_mx, wm_my, a_speed, grading_vf, self.log_cb)
                        else:
                            finalize_with_filters_and_audio(tmp_join, tmp_final, grading_vf, a_speed, self.log_cb)
                    else:
                        finalize_with_filters_and_audio(tmp_join, tmp_final, grading_vf, a_speed, self.log_cb)

                    os.replace(tmp_final, main)
                    self.log_cb("Selesai ✅ (ditimpa) → {}\n".format(main)); ok += 1

                    titles, descs, tags = gen_youtube_pack(main, self.intro_text.get(), self.outro_text.get())
                    self.add_result_block(main, titles, descs, tags)

                except Exception as e:
                    self.log_cb("Gagal ❌: {}\n".format(e)); fail += 1
                finally:
                    for p in [tmp_intro, tmp_outro, tmp_main, tmp_join, tmp_final]:
                        try:
                            if p and os.path.exists(p): os.remove(p)
                        except Exception: pass
            self.log_cb("\n=== RINGKASAN ===\nBerhasil: {}\nGagal: {}\n".format(ok, fail))

        threading.Thread(target=worker, daemon=True).start()

def main():
    root = Tk()
    App(root)
    root.mainloop()

if __name__ == "__main__":
    main()
