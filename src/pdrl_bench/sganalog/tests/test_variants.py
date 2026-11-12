"""SGAnalog full-method helpers ($0): circuit families, device histograms, and (with
matplotlib + networkx + the pinned upstream checkout) the variant renderer drawing a label for
every device pin of a netlist parsed by upstream's own parser."""

from __future__ import annotations

import importlib.util
import sys

import pytest

from pdrl_bench.ext_common.env import src_root
from pdrl_bench.sganalog.variants import device_types, family_of, variant_band

NETLIST = """XM1 N1 INM TAIL VSS sky130_fd_pr__nfet_01v8 L=1 W=2 nf=2
XM2 OUT1 INP TAIL VSS sky130_fd_pr__nfet_01v8 L=1 W=2 nf=2
XM3 N1 N1 VDD VDD sky130_fd_pr__pfet_01v8 L=1 W=4 nf=1
XM4 OUT1 N1 VDD VDD sky130_fd_pr__pfet_01v8 L=1 W=4 nf=1
XM5 TAIL BIAS VSS VSS sky130_fd_pr__nfet_01v8 L=2 W=1 nf=1
C1 OUT1 NZ 1.2p
R1 NZ OUT 5k
.end
"""


def test_family_rules():
    assert family_of({"repo_slug": "x__ttsky25a-2stageCMOSOpAmp", "sch_path": "xschem/2stageCMOSOpAmp.sch"}) == "amplifier"
    assert family_of({"repo_slug": "x__TT08", "sch_path": "xschem/ota5t_1.sch"}) == "amplifier"
    assert family_of({"repo_slug": "u__tt06-charge-pump", "sch_path": "xschem/dickson.sch"}) == "charge_pump"
    assert family_of({"repo_slug": "e__tt_um_vks_pll", "sch_path": "xschem/cp/cp.sch"}) == "charge_pump"
    assert family_of({"repo_slug": "m__tt07-mos-bandgap", "sch_path": "xschem/bandgap.sch"}) == "bias_reference"
    assert family_of({"repo_slug": "m__tt07-mos-bandgap", "sch_path": "xschem/p3_opamp.sch"}) == "amplifier"


def test_device_histogram_and_band():
    assert device_types(NETLIST) == {"nfet": 3, "pfet": 2, "cap": 1, "res": 1}
    assert variant_band(10) == (7, 14) and variant_band(3) == (2, 7)


def test_render_refuses_a_drawing_with_an_unlabelled_pin(monkeypatch, tmp_path):
    """Runs everywhere (no matplotlib): the pin-coverage check that makes a variant gradable."""
    from pdrl_bench.sganalog import render

    devs = [{"name": "XM1", "type": "M", "model": "sky130_fd_pr__nfet_01v8",
             "nodes": [("D", "ds"), ("G", "g"), ("S", "ds"), ("B", "b")], "params": {}},
            {"name": "R1", "type": "R", "model": "", "nodes": [("A", "t"), ("B", "t")], "params": {}}]
    full = [{"device": "XM1", "pin": p, "net": "n"} for p in "DGSB"] + \
        [{"device": "R1", "pin": p, "net": "n"} for p in ("p0", "p1")]
    monkeypatch.setattr(render, "draw", lambda d, out: {"drawn": full})
    ok = render.render("x", str(tmp_path / "a.png"), lambda _t: [dict(d) for d in devs])
    assert ok["ok"] and ok["n_devices"] == 2 and ok["n_labels"] == 6
    monkeypatch.setattr(render, "draw", lambda d, out: {"drawn": full[:-1]})
    bad = render.render("x", str(tmp_path / "b.png"), lambda _t: [dict(d) for d in devs])
    assert not bad["ok"] and "R1" in bad["why"]
    assert render.render("x", str(tmp_path / "c.png"), lambda _t: [])["ok"] is False


UP = src_root() / "sganalog"


@pytest.mark.skipif(
    importlib.util.find_spec("matplotlib") is None or importlib.util.find_spec("networkx") is None
    or not (UP / "scripts" / "vlm_compare.py").is_file(),
    reason="needs matplotlib + networkx (grader venv) and the pinned upstream checkout",
)
def test_render_labels_every_pin(tmp_path):
    sys.path.insert(0, str(UP / "scripts"))
    import vlm_compare

    from pdrl_bench.sganalog import render

    res = render.render(NETLIST, str(tmp_path / "s.png"), vlm_compare.parse)
    assert res["ok"] and res["n_devices"] == 7 and res["n_labels"] == 5 * 4 + 2 * 2
    assert (tmp_path / "s.png").stat().st_size > 1000
    assert vlm_compare.compare(NETLIST, NETLIST)["isomorphic"]  # the $0 oracle of a variant
