"""Drawing harvest units: HIP block assembly and the profile band, on synthetic spans."""
from __future__ import annotations

from app.drawings import hip, profile_band as pb
from app.drawings.vector import Span

ROT = (0.0, 1.0)
HOR = (1.0, 0.0)


def _block(x: float, y: float, station: str = "117+445.17", r: str = "8696.348 m") -> list[Span]:
    """A rotated HIP block laid out as on the Plan & Profile sheets."""
    return [
        Span(f"HIP CH. {station} KM", (x, y, x + 5, y + 57), ROT, 5.1),
        Span(f"R = {r}", (x - 14, y - 7, x - 9, y + 24), ROT, 4.4),
        Span("Lc = 300.000 m", (x - 14, y + 31, x - 9, y + 62), ROT, 4.4),
        Span("Ls1 = NR", (x - 21, y - 7, x - 16, y + 11), ROT, 4.4),
        Span("Ls2 = 55.000", (x - 21, y + 31, x - 16, y + 50), ROT, 4.4),
        Span("N = 2381777.5961 E = 378409.8084", (x - 7, y - 9, x - 2, y + 60), ROT, 4.4),
        Span("Δ = 1° 58' 36\"", (x - 28, y - 7, x - 23, y + 20), ROT, 4.4),
        Span("Design Speed (V) = 100 km/h", (x - 35, y - 7, x - 30, y + 51), ROT, 4.4),
        Span("e(%) = NC", (x - 28, y + 31, x - 23, y + 52), ROT, 4.4),
    ]


def test_hip_block_fields_and_bbox():
    [b] = hip.page_blocks(_block(583, 923), 2)
    assert b.station_raw == "117+445.17" and abs(b.station_m - 117445.17) < 1e-6
    assert b.value("radius_m") == "8696.348" and b.value("lc_m") == "300.000"
    assert b.value("ls1_m") == "NR" and b.value("ls2_m") == "55.000"
    assert b.value("northing") == "2381777.5961" and b.value("easting") == "378409.8084"
    assert b.value("design_speed_kmph") == "100" and b.value("superelevation_pct") == "NC"
    assert abs(float(b.value("deflection")) - (1 + 58 / 60 + 36 / 3600)) < 1e-6
    assert b.complete and b.bbox[0] < b.header_bbox[0] and b.fields["radius_m"].bbox[1] == 916


def test_two_blocks_on_one_sheet_keep_their_own_fields():
    spans = _block(583, 923, "117+445.17", "8696.348 m") + _block(583, 400, "116+900.00", "301.000 m")
    got = {b.station_raw: b.value("radius_m") for b in hip.page_blocks(spans, 2)}
    assert got == {"117+445.17": "8696.348", "116+900.00": "301.000"}


def test_clipped_header_takes_its_fields_and_is_discarded():
    clipped = _block(583, 923)
    clipped[0] = Span("HIP CH. 164+", clipped[0].bbox, ROT, 5.1)
    spans = clipped + _block(583, 600, "118+000.00", "500.000 m")
    [b] = hip.page_blocks(spans, 2)
    assert b.station_raw == "118+000.00" and b.value("radius_m") == "500.000"


def test_distinct_folds_repeats_and_compares_with_precision():
    a = hip.page_blocks(_block(583, 923), 12)[0]
    b = hip.page_blocks(_block(100, 300), 66)[0]
    b.fields["ls2_m"] = hip.HipField("ls2_m", "55.00", "55.00", b.fields["ls2_m"].bbox)
    [d] = hip.distinct([a, b])
    assert d.pages == [12, 66] and d.conflicts == []
    c = hip.page_blocks(_block(100, 300, r="8700.000 m"), 67)[0]
    [d] = hip.distinct([hip.page_blocks(_block(583, 923), 12)[0], c])
    assert [x["attribute"] for x in d.conflicts] == ["radius_m"]


def test_same_value():
    assert hip.same_value("55.000", "55.00") and hip.same_value("370195.8002", "370195.8")
    assert not hip.same_value("370195.86", "370195.8") and hip.same_value("NR", "nr")
    assert not hip.same_value("NR", "5")


def _profile_sheet(start_km: int = 120, n: int = 12, frl0: float = 160.0) -> list[Span]:
    sp = [Span("PRO. FRL", (253, 66, 260, 98), ROT, 7), Span("ERL/EGL", (229, 67, 237, 97), ROT, 7),
          Span("EGL AT 15 M", (211, 61, 218, 103), ROT, 7), Span("FROM CL(LHS)", (203, 57, 210, 107), ROT, 7),
          Span("EGL AT 15 M", (187, 60, 194, 102), ROT, 7), Span("FROM CL(RHS)", (179, 56, 186, 107), ROT, 7),
          Span("CHAINAGE", (87, 66, 93, 102), ROT, 7)]
    noise = [0.31, -0.22, 0.47, -0.05, 0.12, -0.41, 0.28, 0.02, -0.33, 0.19, -0.11, 0.36]
    for i in range(n):
        y = 117 + 19 * i
        ch = start_km * 1000 + 20 * i
        frl = frl0 + 0.005 * 20 * i + 0.0001 * (20 * i) ** 2 / 20     # grade + parabola
        sp.append(Span(f"{ch // 1000}+{ch % 1000:03d}", (81, y, 102, y + 5), HOR, 5))
        sp.append(Span(f"{frl:.3f}", (247, y, 267, y + 5), HOR, 5))
        sp.append(Span(f"{frl - 2 + noise[i]:.3f}", (224, y, 243, y + 5), HOR, 5))
        sp.append(Span(f"{frl - 3 - noise[i]:.3f}", (200, y, 220, y + 5), HOR, 5))
        sp.append(Span(f"{frl - 1 + noise[(i + 3) % n]:.3f}", (176, y, 196, y + 5), HOR, 5))
    return sp


def test_profile_page_names_bands_from_rotated_labels():
    pr = pb.profile_page(_profile_sheet(), 5)
    assert pr is not None and len(pr.stations) == 12
    assert set(pr.columns) == {"frl_m", "egl_cl_m", "egl_15l_m", "egl_15r_m"}
    st = pr.stations[0]
    assert st.chainage_m == 120_000 and st.levels["frl_m"].value == "160.000"
    assert pr.frl_by_smoothness is True and pr.unlabelled == 0 and not pr.service_road


def test_profile_harvest_folds_overlap_and_reports_conflicts():
    h = pb.Harvest()
    pb.add_page(h, pb.profile_page(_profile_sheet(120, 12), 5))
    sheet = _profile_sheet(120, 12)
    # the second sheet repeats 120+200 … with one reading changed
    moved = [Span("161.999", s.bbox, s.dir, s.size) if s.text == f"{160.0 + 0.1 * 11 + 0.0001 * 220 ** 2 / 20:.3f}"
             else s for s in sheet]
    pb.add_page(h, pb.profile_page(moved, 6))
    assert len(h.stations) == 12 and h.repeats == 12
    assert [c["band"] for c in h.repeat_conflicts] == ["frl_m"]
    assert h.stations[0].pages == [5, 6]


def test_service_road_sheet_is_set_aside():
    sp = _profile_sheet() + [Span("SERVICE ROAD", (210, 56, 217, 108), ROT, 7)]
    pr = pb.profile_page(sp, 64)
    assert pr.service_road and pr.stations == []


def test_split_frl_label_is_inherited():
    sp = [s for s in _profile_sheet() if s.text != "PRO. FRL"]
    sp += [Span("PRO. FRL AT", (255, 61, 262, 103), ROT, 7), Span("RHS", (248, 75, 254, 89), ROT, 7)]
    # a second FRL column for the other carriageway, labelled only 'LHS'
    for s in list(sp):
        if s.dir == HOR and 247 <= s.bbox[0] < 248:
            sp.append(Span(s.text, (271, s.bbox[1], 290, s.bbox[3]), HOR, 5))
    sp.append(Span("LHS", (277, 75, 283, 89), ROT, 7))
    pr = pb.profile_page(sp, 37)
    assert {"frl_rhs_m", "frl_lhs_m"} <= set(pr.columns)
