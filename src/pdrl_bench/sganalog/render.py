"""Schematic renderer for SYNTHESIZED transcription variants (PD-RL full method, staging).

Upstream renders its schematics from the authors' xschem files; a synthesized variant has
only a netlist, so this module draws one: every device as a symbol with its instance name,
model, sizes (``W / L`` in upstream's ``1 x W / L`` style) and nf, and every pin as a short
stub ending in its NET LABEL (xschem's label-pin style; upstream's renders mix wires and
labels). Colours follow upstream's renders (black background, green devices, cyan nets).
A reader recovers the netlist from the labels; the grader is upstream's comparator, unchanged.

Run inside the grader venv (matplotlib, Agg) through ``_grader.py render``; the netlist is
parsed with upstream's own ``vlm_compare.parse``. The result lists every (device, pin) label it
drew, so the caller checks that nothing was left out before the variant is used.
"""

from __future__ import annotations

import math

BG, DEV, NET, TXT, PIN = "#000000", "#7fd400", "#00d0ff", "#c8c800", "#ff3030"
SUPPLY_GND = {"0", "gnd", "vss", "vgnd", "agnd", "dgnd"}


def _short_model(model: str) -> str:
    m = (model or "").lower()
    return m.split("__", 1)[1] if "__" in m else m


def _num(params: dict, *keys):
    for k in keys:
        if k in params:
            return str(params[k]).strip("'")
    return None


def _label(net: str) -> str:
    return "GND" if net.lower() == "0" else net


def draw(devices: list[dict], out_png: str) -> dict:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n = len(devices)
    cols = max(1, math.ceil(math.sqrt(n)))
    rows = max(1, math.ceil(n / cols))
    cw, ch = 5.0, 4.2
    fig = plt.figure(figsize=(cols * cw * 0.8, rows * ch * 0.8), dpi=110)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, cols * cw)
    ax.set_ylim(0, rows * ch)
    ax.set_facecolor(BG)
    fig.patch.set_facecolor(BG)
    ax.axis("off")
    drawn = []

    def line(x0, y0, x1, y1, c=DEV, lw=1.8):
        ax.plot([x0, x1], [y0, y1], color=c, lw=lw, solid_capstyle="butt")

    def pin_label(x, y, net, ha, va, role, dev):
        ax.plot([x], [y], marker="s", ms=4, color=PIN)
        ax.text(x, y, " " + _label(net) + " ", color=NET, fontsize=10, ha=ha, va=va, family="DejaVu Sans")
        drawn.append({"device": dev, "pin": role, "net": net})

    for i, d in enumerate(devices):
        c, r = i % cols, rows - 1 - i // cols
        x, y = c * cw + cw / 2, r * ch + ch / 2
        name, typ, model = d["name"], d["type"], d.get("model") or ""
        nodes = d["nodes"]
        p = {k.lower(): v for k, v in (d.get("params") or {}).items()}
        if typ == "M" and len(nodes) >= 4:
            pfet = "pfet" in model.lower() or "pmos" in model.lower()
            # body: gate plate + channel, drain up, source down
            line(x - 0.35, y - 0.5, x - 0.35, y + 0.5)
            line(x - 0.15, y - 0.6, x - 0.15, y + 0.6)
            line(x - 0.15, y + 0.45, x + 0.4, y + 0.45)
            line(x + 0.4, y + 0.45, x + 0.4, y + 1.1)
            line(x - 0.15, y - 0.45, x + 0.4, y - 0.45)
            line(x + 0.4, y - 0.45, x + 0.4, y - 1.1)
            line(x - 1.1, y, x - 0.35 - (0.16 if pfet else 0), y)
            if pfet:
                ax.add_patch(plt.Circle((x - 0.43, y), 0.08, fill=False, color=DEV, lw=1.5))
            line(x - 0.15, y, x + 0.9, y)
            pin_label(x + 0.4, y + 1.1, nodes[0][0], "center", "bottom", "D", name)
            pin_label(x - 1.1, y, nodes[1][0], "right", "center", "G", name)
            pin_label(x + 0.4, y - 1.1, nodes[2][0], "center", "top", "S", name)
            pin_label(x + 0.9, y, nodes[3][0], "left", "center", "B", name)
            ax.text(x + 0.5, y + 0.75, "D", color=PIN, fontsize=7)
            ax.text(x - 0.9, y + 0.12, "G", color=PIN, fontsize=7)
            ax.text(x + 0.5, y - 0.85, "S", color=PIN, fontsize=7)
            ax.text(x + 0.62, y + 0.1, "B", color=PIN, fontsize=7)
            w, length, nf = _num(p, "w"), _num(p, "l"), _num(p, "nf") or "1"
            mult = _num(p, "mult", "m") or "1"
            ax.text(x - 1.9, y + 1.05, name, color="#e0e0e0", fontsize=10)
            ax.text(x - 1.9, y + 0.7, _short_model(model), color="#e0e0e0", fontsize=9)
            ax.text(x - 1.9, y - 0.8, f"nf={nf}", color=TXT, fontsize=9)
            ax.text(x - 1.9, y - 1.15, f"{mult} x {w} / {length}", color=TXT, fontsize=9)
        else:
            # two-terminal (R / C / PDK res or cap) and any other device: pins left to right
            kind = "cap" if (typ == "C" or "cap" in model.lower()) else "res"
            line(x - 0.9, y, x - 0.4, y)
            line(x + 0.4, y, x + 0.9, y)
            if kind == "cap":
                line(x - 0.1, y - 0.4, x - 0.1, y + 0.4)
                line(x + 0.1, y - 0.4, x + 0.1, y + 0.4)
                line(x - 0.4, y, x - 0.1, y)
                line(x + 0.1, y, x + 0.4, y)
            else:
                xs = [x - 0.4 + 0.1 * k for k in range(9)]
                ys = [y + (0.15 if k % 2 else -0.15) if 0 < k < 8 else y for k in range(9)]
                ax.plot(xs, ys, color=DEV, lw=1.8)
            ends = [(x - 0.9, "right"), (x + 0.9, "left")]
            for k, (net, role) in enumerate(nodes):
                if k < 2:
                    ex, ha = ends[k]
                    pin_label(ex, y, net, ha, "center", f"p{k}", name)
                else:  # a third (body) terminal below
                    line(x, y - 0.15, x, y - 0.8)
                    pin_label(x, y - 0.8, net, "center", "top", f"p{k}", name)
            val = d.get("value") or _num(p, "value", "r", "c")
            sizes = " ".join(f"{k.upper()}={_num(p, k)}" for k in ("w", "l") if k in p)
            ax.text(x - 0.9, y + 0.55, name, color="#e0e0e0", fontsize=10)
            ax.text(x - 0.9, y + 0.85, " ".join(t for t in (_short_model(model), val, sizes) if t),
                    color=TXT, fontsize=9)
    fig.savefig(out_png, facecolor=BG)
    plt.close(fig)
    return {"drawn": drawn}


def render(netlist_text: str, out_png: str, parse) -> dict:
    """Parse with upstream's parser, draw, and check every device pin got its label."""
    devices = parse(netlist_text)
    if not devices:
        return {"ok": False, "why": "no device parsed", "n_devices": 0}
    # value of bare R / C lines (third plain token), for the drawing only
    for d in devices:
        d.setdefault("value", None)
    res = draw(devices, out_png)
    want = {(d["name"], i) for d in devices for i in range(len(d["nodes"]))}
    got = {}
    for x in res["drawn"]:
        got.setdefault(x["device"], 0)
        got[x["device"]] += 1
    missing = sorted(n for n, i in want if got.get(n, 0) <= i)
    nets = sorted({net for d in devices for net, _ in d["nodes"]})
    return {"ok": not missing, "why": f"pins without a label: {missing}" if missing else None,
            "n_devices": len(devices), "nets": nets, "n_labels": len(res["drawn"]),
            "types": sorted({d["type"] for d in devices})}
