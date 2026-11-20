STUFEN = [
    {"key": "sehr_niedrig", "label": "sehr niedrig", "color": "#2563eb", "sys": 90, "dia": 60},
    {"key": "niedrig", "label": "niedrig", "color": "#60a5fa", "sys": 100, "dia": 65},
    {"key": "normal", "label": "normal", "color": "#22c55e", "sys": 130, "dia": 85},
    {"key": "hochnormal", "label": "hochnormal", "color": "#eab308", "sys": 140, "dia": 90},
    {"key": "hoch", "label": "hoch (Grad 1)", "color": "#f97316", "sys": 160, "dia": 100},
    {
        "key": "sehr_hoch",
        "label": "sehr hoch (Grad 2+)",
        "color": "#ef4444",
        "sys": None,
        "dia": None,
    },
]


def _index_fuer_wert(value, achse):
    thresholds = [stufe[achse] for stufe in STUFEN[:-1]]
    return sum(1 for t in thresholds if value >= t)


def stufe_fuer_wert(value, achse):
    index = _index_fuer_wert(value, achse)
    stufe = dict(STUFEN[index])
    stufe["index"] = index
    return stufe


def stufe_fuer(sys_value, dia_value):
    index = max(
        _index_fuer_wert(sys_value, "sys"), _index_fuer_wert(dia_value, "dia")
    )
    stufe = dict(STUFEN[index])
    stufe["index"] = index
    return stufe
