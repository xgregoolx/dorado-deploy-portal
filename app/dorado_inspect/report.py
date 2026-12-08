"""Rapport HTML autonome (un seul fichier, aucune ressource externe)."""
import html

from .model import Status

CATEGORY_FR = {
    "hardware": "Matériel",
    "software": "Logiciel",
    "service": "Services",
    "hypermetro": "HyperMetro",
    "alarm": "Alarmes",
    "dataProtect": "Protection des données",
    "bureau": "Contrôle manuel",
}
RISK_FR = {"high": "élevé", "med": "moyen", "low": "faible"}
STATUS_ORDER = [Status.NOTPASS, Status.NOCHECK, Status.WARNING, Status.PASS, Status.NOSUPPORT, Status.DISABLED]

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1c2230;--muted:#5d6678;--line:#e1e5ec;--code:#f1f3f6;
--pass:#1f7a4d;--pass-bg:#e3f4ea;--fail:#b42318;--fail-bg:#fdecea;--warn:#9a6700;--warn-bg:#fff4d6;
--nocheck:#8a3ffc;--nocheck-bg:#f1eafe;--na:#5d6678;--na-bg:#eceff3;--accent:#1d4ed8}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#11141a;--card:#1a1f28;--ink:#e6e9ef;
--muted:#9aa3b5;--line:#2c3340;--code:#0f1217;--pass:#5fd39a;--pass-bg:#16382a;--fail:#ff8a80;--fail-bg:#3d1c1a;
--warn:#f2c14e;--warn-bg:#3a2f12;--nocheck:#c4a3ff;--nocheck-bg:#2c2142;--na:#9aa3b5;--na-bg:#252b36;--accent:#7aa2ff}}
:root[data-theme="dark"]{--bg:#11141a;--card:#1a1f28;--ink:#e6e9ef;--muted:#9aa3b5;--line:#2c3340;--code:#0f1217;
--pass:#5fd39a;--pass-bg:#16382a;--fail:#ff8a80;--fail-bg:#3d1c1a;--warn:#f2c14e;--warn-bg:#3a2f12;
--nocheck:#c4a3ff;--nocheck-bg:#2c2142;--na:#9aa3b5;--na-bg:#252b36;--accent:#7aa2ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:1.5rem;margin:0 0 4px}h2{font-size:1.15rem;margin:32px 0 12px}
.sub{color:var(--muted);margin:0 0 20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px 24px}
.kv dt{color:var(--muted);font-size:.8rem;text-transform:uppercase;letter-spacing:.03em}
.kv dd{margin:0 0 4px;font-weight:600;overflow-wrap:anywhere}
.verdict{display:flex;flex-wrap:wrap;gap:16px;align-items:center;margin-top:16px}
.rate{font-size:2.6rem;font-weight:700;line-height:1}
.ok .rate{color:var(--pass)}.ko .rate{color:var(--fail)}
.verdict p{margin:2px 0}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0 0}
.chip{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;
padding:4px 12px;font:inherit;font-size:.85rem;cursor:pointer}
.chip[aria-pressed="true"]{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.pill{display:inline-block;border-radius:999px;padding:1px 10px;font-size:.78rem;font-weight:600;white-space:nowrap}
.s-PASS{color:var(--pass);background:var(--pass-bg)}.s-NOTPASS{color:var(--fail);background:var(--fail-bg)}
.s-WARNING{color:var(--warn);background:var(--warn-bg)}.s-NOCHECK{color:var(--nocheck);background:var(--nocheck-bg)}
.s-NOSUPPORT,.s-DISABLED{color:var(--na);background:var(--na-bg)}
details.item{background:var(--card);border:1px solid var(--line);border-radius:8px;margin:6px 0}
details.item>summary{list-style:none;cursor:pointer;padding:10px 12px;display:grid;
grid-template-columns:120px 1fr auto;gap:12px;align-items:center}
details.item>summary::-webkit-details-marker{display:none}
.iid{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.85rem;overflow-wrap:anywhere}
.msg1{color:var(--muted);font-size:.85rem;display:block;overflow-wrap:anywhere}
.risk{font-size:.78rem;color:var(--muted);white-space:nowrap}
.body{padding:0 12px 12px;border-top:1px solid var(--line)}
.body h4{margin:12px 0 4px;font-size:.85rem;color:var(--muted)}
.body p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
pre{background:var(--code);border:1px solid var(--line);border-radius:6px;padding:8px;
overflow:auto;max-height:360px;font-size:.78rem;margin:4px 0 8px}
.cmd{font-family:ui-monospace,monospace;font-size:.82rem;font-weight:600}
.blocking li{margin:4px 0}
input[type=search]{width:100%;max-width:320px;padding:6px 10px;border-radius:6px;border:1px solid var(--line);
background:var(--card);color:var(--ink);font:inherit;margin-top:12px}
footer{color:var(--muted);font-size:.8rem;margin-top:40px;overflow-wrap:anywhere}
@media (max-width:640px){details.item>summary{grid-template-columns:1fr}.risk{justify-self:start}}
@media print{.chips,input[type=search]{display:none}details.item{break-inside:avoid}}
"""

JS = """
const items=[...document.querySelectorAll('details.item')];let active=new Set();
function apply(){const q=document.getElementById('q').value.toLowerCase();
items.forEach(d=>{const okS=!active.size||active.has(d.dataset.status);
const okQ=!q||d.dataset.text.includes(q);d.hidden=!(okS&&okQ)});
document.querySelectorAll('section.cat').forEach(s=>{s.hidden=![...s.querySelectorAll('details.item')].some(d=>!d.hidden)})}
document.querySelectorAll('.chip').forEach(b=>b.addEventListener('click',()=>{const s=b.dataset.status;
if(active.has(s)){active.delete(s);b.setAttribute('aria-pressed','false')}else{active.add(s);b.setAttribute('aria-pressed','true')}apply()}));
document.getElementById('q').addEventListener('input',apply);
"""


def _e(s):
    return html.escape(str(s or ""))


def _item(o):
    st = o.result.status
    first = (o.result.message or "").strip().splitlines()
    summary = first[0] if first else ""
    ev = "".join('<div class="cmd">%s</div><pre>%s</pre>' % (_e(e.command), _e(e.output.strip() or "(sortie vide)"))
                 for e in o.result.evidence)
    body = ['<h4>Critère</h4><p>%s</p>' % _e(o.meta.criterion_fr)]
    if o.result.message:
        body.append("<h4>Résultat</h4><p>%s</p>" % _e(o.result.message))
    if ev:
        body.append("<h4>Commandes exécutées</h4>%s" % ev)
    meta = []
    if o.meta.version_regex:
        meta.append("versions : %s" % o.meta.version_regex)
    if o.meta.needs_developer_mode:
        meta.append("mode developer requis")
    if not o.implemented and st != Status.DISABLED:
        meta.append("non implémenté")
    if meta:
        body.append('<h4>Infos</h4><p>%s</p>' % _e(" · ".join(meta)))
    text = " ".join([o.meta.id, o.meta.criterion_fr, o.result.message]).lower()
    return ('<details class="item" data-status="%s" data-text="%s"><summary>'
            '<span class="pill s-%s">%s</span><span><span class="iid">%s</span>'
            '<span class="msg1">%s</span></span><span class="risk">risque %s</span></summary>'
            '<div class="body">%s</div></details>') % (
        st.value, _e(text), st.value, _e(st.label_fr), _e(o.meta.id), _e(summary),
        _e(RISK_FR.get(o.meta.risk, o.meta.risk)), "".join(body))


def render(insp):
    d, counts = insp.device, insp.counts()
    ok = insp.pass_rate == 100
    fin = insp.finish
    if fin.sent and fin.success:
        fin_txt = "Appel de fin envoyé et accepté : le bandeau de mise en service doit disparaître."
    elif fin.sent:
        fin_txt = "Appel de fin envoyé mais refusé (%s)." % fin.detail
    else:
        fin_txt = fin.detail

    chips = "".join('<button class="chip" data-status="%s" aria-pressed="false">'
                    '<span class="pill s-%s">%s</span> %d</button>'
                    % (s.value, s.value, _e(s.label_fr), counts[s]) for s in STATUS_ORDER if counts[s])

    blocking = insp.blocking
    real = sorted((o for o in blocking if o.implemented), key=lambda o: STATUS_ORDER.index(o.result.status))
    todo = [o for o in blocking if not o.implemented]
    block_html = ""
    if blocking:
        lis = "".join('<li><span class="pill s-%s">%s</span> <span class="iid">%s</span> : %s</li>'
                      % (o.result.status.value, _e(o.result.status.label_fr), _e(o.meta.id),
                         _e((o.result.message or "").strip().splitlines()[0] if o.result.message else ""))
                      for o in real)
        if todo:
            lis += ('<li><span class="pill s-NOCHECK">Non vérifié</span> %d check(s) pas encore implémenté(s) '
                    'dans dorado_inspect : <span class="iid">%s</span></li>'
                    % (len(todo), _e(", ".join(o.meta.id for o in todo))))
        block_html = '<h2>Points bloquants (%d)</h2><div class="card"><ul class="blocking">%s</ul></div>' % (
            len(blocking), lis)

    cats = []
    for cat in CATEGORY_FR:
        outs = [o for o in insp.outcomes if o.meta.category == cat]
        if not outs:
            continue
        outs.sort(key=lambda o: STATUS_ORDER.index(o.result.status))
        cats.append('<section class="cat"><h2>%s (%d)</h2>%s</section>'
                    % (_e(CATEGORY_FR[cat]), len(outs), "".join(_item(o) for o in outs)))

    dur = (insp.ended - insp.started).total_seconds()
    kv = [("Baie", d.host), ("Modèle", d.model), ("Numéro de série", d.serial),
          ("Version", d.full_version or d.version), ("Hotpatch", d.hotpatch or "aucun"),
          ("Nom système", d.system_name), ("Date", insp.started.strftime("%d/%m/%Y %H:%M:%S")),
          ("Durée", "%d s" % dur)]
    kv.append(("Baie(s) distante(s) ajoutée(s)", ", ".join(insp.peers) or "aucune"))
    if insp.mode != "live":
        kv.append(("Mode", "rejeu de sorties capturées"))

    return """<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Inspection %(sn)s</title><style>%(css)s</style></head><body><main>
<h1>Rapport d'inspection de mise en service</h1>
<p class="sub">OceanStor Dorado V6 / OceanStor 6.x : checklist « Site Deployment Quality Inspection » (%(n)d items).</p>
<div class="card"><dl class="kv grid">%(kv)s</dl>
<div class="verdict %(cls)s"><div class="rate">%(rate)d %%</div><div>
<p><strong>%(vtxt)s</strong></p><p>%(fin)s</p>
<p class="msg1">%(active)d items applicables à cette version, %(nblock)d bloquant(s). Avertissements et fonctions non supportées ne bloquent pas.</p>
</div></div><div class="chips">%(chips)s</div>
<input type="search" id="q" placeholder="Filtrer par id ou texte…" aria-label="Filtrer les items"></div>
%(blocking)s%(cats)s
<footer>Règle de réussite reprise de SmartKit : PassRate = (items applicables − échecs − non vérifiés) / items applicables ;
l'appel <code>/api/v2/task/quality_inspect/finish</code> n'est envoyé qu'à 100 %%. Généré par dorado_inspect.</footer>
</main><script>%(js)s</script></body></html>""" % {
        "sn": _e(d.serial or d.host), "css": CSS, "n": len(insp.outcomes),
        "kv": "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (_e(k), _e(v)) for k, v in kv),
        "cls": "ok" if ok else "ko", "rate": insp.pass_rate,
        "vtxt": "Inspection réussie" if ok else "Inspection non conforme",
        "fin": _e(fin_txt), "active": len(insp.active), "nblock": len(blocking),
        "chips": chips, "blocking": block_html, "cats": "".join(cats), "js": JS,
    }
