"""Thème futuriste industriel : fond animé (engrenages, circuits, radar, étincelles) + style des composants."""
import base64
import math
from pathlib import Path

PHOTO_CANDIDATES = [Path("assets/background.jpg"), Path("assets/background.png"), Path("assets/background.webp")]

# Palette : ambre (voyant d'alerte), cyan (données), acier
AMBER, CYAN, STEEL = "#ffb020", "#38bdf8", "#8aa4b8"


def _photo_css() -> str:
    """Si une photo (atelier, machine, usine) est déposée dans assets/, elle devient le fond (sous un voile sombre)."""
    for p in PHOTO_CANDIDATES:
        if p.exists():
            mime = "image/jpeg" if p.suffix == ".jpg" else f"image/{p.suffix[1:]}"
            b64 = base64.b64encode(p.read_bytes()).decode()
            return f".mdoc-photo{{background-image:url(data:{mime};base64,{b64});opacity:.55;}}"
    return ""


def _particles() -> str:
    # positions/durées déterministes : pas d'aléatoire, le rendu est stable d'un rerun à l'autre
    dots = []
    for i in range(28):
        left, size = (i * 37) % 100, 2 + (i * 5) % 4
        dur, delay = 14 + (i * 7) % 16, -(i * 3) % 20
        dots.append(f'<i style="left:{left}%;width:{size}px;height:{size}px;'
                    f'animation-duration:{dur}s;animation-delay:{delay}s"></i>')
    return "".join(dots)


def _gear(teeth: int, r_out: float, r_in: float, r_hole: float) -> str:
    """Contour d'engrenage : alternance dents / creux autour d'un cercle."""
    pts = []
    for i in range(teeth * 4):
        r = r_out if i % 4 in (1, 2) else r_in
        a = 2 * math.pi * (i + (0.5 if i % 4 in (1, 3) else 0)) / (teeth * 4)
        pts.append(f"{r * math.cos(a):.1f},{r * math.sin(a):.1f}")
    return (f'<polygon points="{" ".join(pts)}" class="gear-body"/>'
            f'<circle r="{r_hole}" class="gear-hole"/><circle r="{r_hole * 0.45}" class="gear-hub"/>')


def _gears() -> str:
    def svg(cls, teeth, r):
        return (f'<svg class="mdoc-gear {cls}" viewBox="{-r - 8} {-r - 8} {2 * r + 16} {2 * r + 16}" '
                f'xmlns="http://www.w3.org/2000/svg">{_gear(teeth, r, r * 0.86, r * 0.5)}</svg>')
    return svg("g-big", 18, 200) + svg("g-mid", 12, 120) + svg("g-small", 9, 80)


CIRCUITS = (
    '<svg class="mdoc-circuit" viewBox="0 0 1200 700" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">'
    '<path d="M0 120 H220 L260 160 H520 L560 120 H900 L940 160 H1200" class="trace t1"/>'
    '<path d="M0 330 H140 L180 290 H460 L500 330 H760 L800 370 H1200" class="trace t2"/>'
    '<path d="M0 560 H300 L340 520 H640 L680 560 H1000 L1040 600 H1200" class="trace t3"/>'
    '<path d="M260 160 V330 M680 560 V370 M940 160 V290" class="trace t4"/>'
    '<g class="node"><circle cx="260" cy="160" r="5"/><circle cx="560" cy="120" r="5"/><circle cx="500" cy="330" r="5"/>'
    '<circle cx="800" cy="370" r="5"/><circle cx="680" cy="560" r="5"/><circle cx="940" cy="160" r="5"/></g></svg>'
)

RADAR = ('<div class="mdoc-radar"><div class="ring r1"></div><div class="ring r2"></div><div class="ring r3"></div>'
         '<div class="sweep"></div><div class="blip b1"></div><div class="blip b2"></div></div>')

BACKGROUND_HTML = (
    '<div class="mdoc-bg"><div class="mdoc-photo"></div><div class="mdoc-grid"></div>'
    '<div class="mdoc-glow g1"></div><div class="mdoc-glow g2"></div>'
    f'{CIRCUITS}{_gears()}{RADAR}<div class="mdoc-particles">{_particles()}</div><div class="mdoc-scan"></div></div>'
)

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700;900&family=Inter:wght@300;400;500;600&display=swap');
:root{--amber:%(amber)s;--cyan:%(cyan)s;--steel:%(steel)s;--bg:#060a10;--panel:rgba(8,20,36,.62);--line:rgba(138,164,184,.26);}
.stApp{background:radial-gradient(1200px 700px at 15%% -10%%,#10253b 0%%,transparent 60%%),
       radial-gradient(900px 600px at 100%% 110%%,#2b1b07 0%%,transparent 60%%),var(--bg);
       font-family:'Inter',sans-serif;color:#d7e9f7;}
[data-testid="stHeader"]{background:transparent;}
[data-testid="stAppViewContainer"]>.main,.block-container{position:relative;z-index:2;}
.block-container{padding-top:1.4rem;max-width:1100px;}

/* ---------- fond animé ---------- */
.mdoc-bg{position:fixed;inset:0;z-index:0;pointer-events:none;overflow:hidden;}
.mdoc-photo{position:absolute;inset:0;background-size:cover;background-position:center;mix-blend-mode:screen;}
.mdoc-grid{position:absolute;inset:-50%% 0 0 0;background-image:
  linear-gradient(rgba(56,189,248,.08) 1px,transparent 1px),linear-gradient(90deg,rgba(56,189,248,.08) 1px,transparent 1px);
  background-size:56px 56px;transform:perspective(600px) rotateX(58deg);transform-origin:50%% 100%%;
  animation:gridmove 7s linear infinite;mask-image:linear-gradient(transparent,#000 40%%,#000);}
@keyframes gridmove{to{background-position:0 56px,0 0;}}
.mdoc-glow{position:absolute;width:520px;height:520px;border-radius:50%%;filter:blur(100px);opacity:.22;animation:float 18s ease-in-out infinite;}
.mdoc-glow.g1{background:var(--amber);left:-140px;bottom:-60px;}
.mdoc-glow.g2{background:var(--cyan);right:-140px;top:0;animation-delay:-9s;}
@keyframes float{50%%{transform:translate(70px,-50px) scale(1.15);}}
.mdoc-circuit{position:absolute;inset:0;width:100%%;height:100%%;opacity:.7;}
.mdoc-circuit .trace{fill:none;stroke:rgba(138,164,184,.22);stroke-width:1.6;}
.mdoc-circuit .t1,.mdoc-circuit .t2,.mdoc-circuit .t3{stroke:var(--cyan);stroke-width:2;stroke-dasharray:90 1100;opacity:.8;
  filter:drop-shadow(0 0 5px var(--cyan));animation:flow 6s linear infinite;}
.mdoc-circuit .t2{stroke:var(--amber);filter:drop-shadow(0 0 5px var(--amber));animation-duration:8s;animation-delay:-3s;}
.mdoc-circuit .t3{animation-duration:10s;animation-delay:-5s;}
@keyframes flow{from{stroke-dashoffset:1190;}to{stroke-dashoffset:0;}}
.mdoc-circuit .node circle{fill:var(--bg);stroke:var(--amber);stroke-width:2;animation:pulse 2.4s ease-in-out infinite;}
@keyframes pulse{50%%{opacity:.25;}}
.mdoc-gear{position:absolute;opacity:.5;}
.mdoc-gear .gear-body{fill:rgba(20,34,50,.55);stroke:rgba(138,164,184,.55);stroke-width:2.2;stroke-linejoin:round;}
.mdoc-gear .gear-hole{fill:none;stroke:rgba(56,189,248,.5);stroke-width:2;stroke-dasharray:6 8;}
.mdoc-gear .gear-hub{fill:rgba(255,176,32,.25);stroke:var(--amber);stroke-width:2;}
.g-big{width:560px;right:-90px;bottom:-120px;animation:spin 70s linear infinite;}
.g-mid{width:320px;right:360px;bottom:-60px;animation:spin 42s linear infinite reverse;}
.g-small{width:230px;left:-70px;top:12%%;animation:spin 30s linear infinite;}
@keyframes spin{to{transform:rotate(360deg);}}
.mdoc-radar{position:absolute;right:5%%;top:9%%;width:230px;height:230px;border-radius:50%%;border:1px solid rgba(56,189,248,.35);
  background:radial-gradient(circle,rgba(56,189,248,.10),transparent 70%%);opacity:.8;}
.mdoc-radar .ring{position:absolute;inset:0;margin:auto;border-radius:50%%;border:1px dashed rgba(56,189,248,.28);}
.mdoc-radar .r1{width:66%%;height:66%%;} .mdoc-radar .r2{width:33%%;height:33%%;} .mdoc-radar .r3{width:100%%;height:1px;border-radius:0;border-style:solid;}
.mdoc-radar .sweep{position:absolute;inset:0;border-radius:50%%;
  background:conic-gradient(from 0deg,rgba(56,189,248,.55),rgba(56,189,248,0) 70deg,transparent 70deg);animation:spin 4s linear infinite;}
.mdoc-radar .blip{position:absolute;width:8px;height:8px;border-radius:50%%;background:var(--amber);box-shadow:0 0 12px var(--amber);animation:pulse 2s infinite;}
.mdoc-radar .b1{left:62%%;top:30%%;} .mdoc-radar .b2{left:30%%;top:66%%;animation-delay:-1s;}
.mdoc-particles i{position:absolute;bottom:-10px;border-radius:50%%;background:var(--amber);box-shadow:0 0 10px var(--amber);
  opacity:0;animation:rise linear infinite;}
@keyframes rise{10%%{opacity:.85;}100%%{transform:translateY(-105vh) translateX(40px);opacity:0;}}
.mdoc-scan{position:absolute;left:0;right:0;height:140px;background:linear-gradient(transparent,rgba(56,189,248,.09),transparent);
  animation:scan 9s linear infinite;}
@keyframes scan{from{top:-160px;}to{top:100%%;}}
%(photo)s

/* ---------- en-tête ---------- */
.mdoc-hero{padding:26px 30px;border:1px solid var(--line);border-radius:18px;background:var(--panel);backdrop-filter:blur(14px);
  box-shadow:0 0 40px rgba(34,211,238,.10),inset 0 0 30px rgba(34,211,238,.04);position:relative;overflow:hidden;margin-bottom:18px;}
.mdoc-hero::before{content:"";position:absolute;left:0;right:0;bottom:0;height:5px;opacity:.85;
  background:repeating-linear-gradient(-45deg,var(--amber) 0 12px,#10151c 12px 24px);background-size:34px 5px;animation:hazard 2.5s linear infinite;}
@keyframes hazard{to{background-position:34px 0;}}
.mdoc-hero::after{content:"";position:absolute;top:0;left:-40%%;width:40%%;height:100%%;
  background:linear-gradient(100deg,transparent,rgba(34,211,238,.16),transparent);animation:sheen 6s ease-in-out infinite;}
@keyframes sheen{to{left:120%%;}}
.mdoc-hero h1.mdoc-title{font-family:'Orbitron',sans-serif !important;font-weight:900;font-size:2.6rem;letter-spacing:.12em;margin:0;
  background:linear-gradient(90deg,#eaf6ff,var(--cyan) 40%%,var(--amber));-webkit-background-clip:text;background-clip:text;color:transparent;
  filter:drop-shadow(0 0 14px rgba(34,211,238,.45));}
.mdoc-title span{font-weight:500;color:var(--amber);-webkit-text-fill-color:var(--amber);}
.mdoc-sub{margin:.35rem 0 0;color:#8fb4cc;font-weight:300;letter-spacing:.04em;}
.mdoc-chips{margin-top:14px;display:flex;gap:10px;flex-wrap:wrap;}
.mdoc-chip{font-size:.74rem;letter-spacing:.08em;text-transform:uppercase;padding:5px 12px;border-radius:999px;
  border:1px solid var(--line);background:rgba(56,189,248,.07);color:#aee9f7;display:inline-flex;align-items:center;gap:8px;}
.mdoc-chip b{width:8px;height:8px;border-radius:50%%;background:var(--amber);box-shadow:0 0 10px var(--amber);animation:blink 1.4s infinite;}
@keyframes blink{50%%{opacity:.2;}}

/* ---------- composants ---------- */
section[data-testid="stSidebar"]{background:rgba(4,12,24,.78);backdrop-filter:blur(16px);border-right:1px solid var(--line);z-index:3;}
section[data-testid="stSidebar"] h1,section[data-testid="stSidebar"] h2,section[data-testid="stSidebar"] h3{
  font-family:'Orbitron',sans-serif;letter-spacing:.1em;font-size:.95rem;color:var(--cyan);text-transform:uppercase;}
[data-testid="stChatMessage"]{background:var(--panel);border:1px solid var(--line);border-radius:16px;backdrop-filter:blur(10px);
  animation:fadein .5s ease both;}
@keyframes fadein{from{opacity:0;transform:translateY(10px);}}
[data-testid="stBottom"],[data-testid="stBottom"]>div,[data-testid="stBottomBlockContainer"]{background:transparent !important;}
[data-testid="stChatInput"]{border:1px solid var(--line);border-radius:14px;background:rgba(6,16,30,.8);
  box-shadow:0 0 24px rgba(34,211,238,.12);}
.stButton>button{border:1px solid var(--cyan);background:linear-gradient(135deg,rgba(34,211,238,.18),rgba(59,130,246,.18));
  color:#e8fbff;border-radius:12px;letter-spacing:.06em;transition:.25s;}
.stButton>button:hover{box-shadow:0 0 22px rgba(255,176,32,.5);transform:translateY(-1px);border-color:var(--amber);color:#fff;}
[data-testid="stExpander"]{background:var(--panel);border:1px solid var(--line);border-radius:14px;}
[data-testid="stFileUploader"] section{background:rgba(34,211,238,.05);border:1px dashed var(--line);border-radius:14px;}
.mdoc-src{border-left:3px solid var(--cyan);padding:6px 12px;margin:4px 0 10px;background:rgba(34,211,238,.05);border-radius:0 10px 10px 0;
  color:#bcd6e6;font-size:.88rem;}
.mdoc-badge{display:inline-block;font-size:.68rem;letter-spacing:.1em;text-transform:uppercase;padding:2px 9px;border-radius:999px;margin-right:6px;
  border:1px solid currentColor;}
.b-text{color:var(--cyan);} .b-table{color:#c4b5fd;} .b-image,.b-image_description{color:var(--amber);}
.mdoc-foot{margin-top:26px;text-align:center;font-size:.76rem;color:#6e8fa6;letter-spacing:.05em;}
@media (prefers-reduced-motion:reduce){.mdoc-bg *,.mdoc-hero::before,.mdoc-hero::after,[data-testid="stChatMessage"]{animation:none!important;}}
</style>
"""


def inject(st) -> None:
    st.markdown(CSS % {"amber": AMBER, "cyan": CYAN, "steel": STEEL, "photo": _photo_css()} + BACKGROUND_HTML,
                unsafe_allow_html=True)


def hero(st, mode: str, document: str | None) -> None:
    status = f"Document : {document}" if document else "Index PGVector"
    st.markdown(
        '<div class="mdoc-hero"><h1 class="mdoc-title">MAINTI<span>DOC</span></h1>'
        '<p class="mdoc-sub">Assistant RAG agentique multimodal pour techniciens de maintenance · manuels, schémas et photos · réponses sourcées</p>'
        f'<div class="mdoc-chips"><span class="mdoc-chip"><b></b>{status}</span>'
        f'<span class="mdoc-chip">Mode : {mode}</span><span class="mdoc-chip">Texte · Tableaux · Images</span>'
        '<span class="mdoc-chip">Validation humaine requise</span></div></div>',
        unsafe_allow_html=True,
    )
