import calendar
import math
from datetime import timedelta, timezone

from flask import Blueprint, jsonify, request

from .api import _error, _iso_z, _parse_iso, _person_exists, _to_db_time, _utcnow
from .db import get_db
from .warnstufen import STUFEN, stufe_fuer, stufe_fuer_wert

analysis_bp = Blueprint("analysis", __name__, url_prefix="/api")

PERIODS = {
    "7d": (1, 0),
    "14d": (2, 0),
    "1w": (1, 0),
    "4w": (4, 0),
    "3m": (0, 3),
    "6m": (0, 6),
    "9m": (0, 9),
    "12m": (0, 12),
}

DEFAULT_PERIOD = "4w"


def _naive_utc(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _subtract_months(dt, months):
    year = dt.year
    month = dt.month - months
    while month <= 0:
        month += 12
        year -= 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _resolve_range():
    period = request.args.get("period")
    from_v = request.args.get("from")
    to_v = request.args.get("to")
    if period and (from_v or to_v):
        return None, _error("period und from/to schliessen sich gegenseitig aus.", 400)
    now = _utcnow()
    if period:
        if period not in PERIODS:
            return None, _error(
                "period muss einer von " + ", ".join(sorted(PERIODS)) + " sein.", 400
            )
        weeks, months = PERIODS[period]
        from_dt = now - timedelta(weeks=weeks)
        if months:
            from_dt = _subtract_months(from_dt, months)
        to_dt = now
    else:
        try:
            to_dt = _naive_utc(_parse_iso(to_v)) if to_v else now
            from_dt = (
                _naive_utc(_parse_iso(from_v))
                if from_v
                else to_dt - timedelta(weeks=4)
            )
        except ValueError:
            return None, _error("from/to muss ein ISO-8601-Datum sein.", 400)
    if from_dt > to_dt:
        return None, _error("from darf nicht nach to liegen.", 400)
    return (from_dt, to_dt), None


def _measurements_in_range(person_id, from_dt, to_dt):
    return get_db().execute(
        "SELECT * FROM measurements WHERE person_id=? AND aktiv=1 AND nv=0 "
        "AND zeitpunkt >= ? AND zeitpunkt <= ? ORDER BY zeitpunkt, id",
        (person_id, _to_db_time(from_dt), _to_db_time(to_dt)),
    ).fetchall()


def _agg(rows, column):
    values = [row[column] for row in rows if row[column] is not None]
    if not values:
        return {"min": None, "max": None, "mean": None, "count": 0, "stufe": None}
    mean = round(sum(values) / len(values), 1)
    return {
        "min": min(values),
        "max": max(values),
        "mean": mean,
        "count": len(values),
        "stufe": stufe_fuer_wert(round(mean), column) if column in ("sys", "dia") else None,
    }


def kennzahlen(rows):
    """Min/Max/Durchschnitt je Messgroesse ueber alle uebergebenen Messungen."""
    return {
        "count": len(rows),
        "sys": _agg(rows, "sys"),
        "dia": _agg(rows, "dia"),
        "puls": _agg(rows, "puls"),
    }


def stufen_breakdown(rows):
    """Gruppiert Messungen nach Blutdruckbereich (hoechster der beiden Werte)."""
    buckets = {stufe["key"]: [] for stufe in STUFEN}
    for row in rows:
        buckets[stufe_fuer(row["sys"], row["dia"])["key"]].append(row)
    total = len(rows)
    result = []
    for stufe in STUFEN:
        subset = buckets[stufe["key"]]
        result.append(
            {
                "key": stufe["key"],
                "label": stufe["label"],
                "color": stufe["color"],
                "count": len(subset),
                "share": round(len(subset) / total * 100, 1) if total else 0.0,
                "sys": _agg(subset, "sys"),
                "dia": _agg(subset, "dia"),
                "puls": _agg(subset, "puls"),
            }
        )
    return result


@analysis_bp.get("/persons/<int:person_id>/analysis/by-stufe")
def by_stufe(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    rng, err = _resolve_range()
    if err:
        return err
    from_dt, to_dt = rng
    rows = _measurements_in_range(person_id, from_dt, to_dt)
    return jsonify(
        {
            "person_id": person_id,
            "from": _iso_z(_to_db_time(from_dt)),
            "to": _iso_z(_to_db_time(to_dt)),
            "count": len(rows),
            "gesamt": kennzahlen(rows),
            "stufen": stufen_breakdown(rows),
        }
    )


@analysis_bp.get("/warnstufen")
def list_warnstufen():
    return jsonify(STUFEN)


@analysis_bp.get("/persons/<int:person_id>/analysis/summary")
def summary(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    rng, err = _resolve_range()
    if err:
        return err
    from_dt, to_dt = rng
    rows = _measurements_in_range(person_id, from_dt, to_dt)
    sys_agg = _agg(rows, "sys")
    dia_agg = _agg(rows, "dia")
    puls_agg = _agg(rows, "puls")
    stufe = None
    if sys_agg["count"] and dia_agg["count"]:
        stufe = stufe_fuer(round(sys_agg["mean"]), round(dia_agg["mean"]))
    return jsonify(
        {
            "person_id": person_id,
            "from": _iso_z(_to_db_time(from_dt)),
            "to": _iso_z(_to_db_time(to_dt)),
            "count": len(rows),
            "sys": sys_agg,
            "dia": dia_agg,
            "puls": puls_agg,
            "stufe": stufe,
        }
    )


@analysis_bp.get("/persons/<int:person_id>/analysis/histogram")
def histogram(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    value = request.args.get("value", "sys")
    if value not in ("sys", "dia"):
        return _error("value muss sys oder dia sein.", 400)
    try:
        bin_width = int(request.args.get("bin_width", "5"))
    except ValueError:
        return _error("bin_width muss eine ganze Zahl sein.", 400)
    if not 1 <= bin_width <= 50:
        return _error("bin_width muss zwischen 1 und 50 liegen.", 400)
    rng, err = _resolve_range()
    if err:
        return err
    from_dt, to_dt = rng
    rows = _measurements_in_range(person_id, from_dt, to_dt)
    values = [row[value] for row in rows if row[value] is not None]
    result = {
        "person_id": person_id,
        "from": _iso_z(_to_db_time(from_dt)),
        "to": _iso_z(_to_db_time(to_dt)),
        "value": value,
        "bin_width": bin_width,
        "count": len(values),
        "bins": [],
        "normal": None,
    }
    if not values:
        return jsonify(result)
    lo, hi = min(values), max(values)
    start = (lo // bin_width) * bin_width
    nbins = int((hi - start) // bin_width) + 1
    counts = [0] * nbins
    for v in values:
        counts[int((v - start) // bin_width)] += 1
    result["bins"] = [
        {"x0": start + i * bin_width, "x1": start + (i + 1) * bin_width, "count": counts[i]}
        for i in range(nbins)
    ]
    mean = sum(values) / len(values)
    stddev = math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
    curve = []
    if stddev > 0:
        for i in range(nbins):
            x = start + (i + 0.5) * bin_width
            pdf = math.exp(-0.5 * ((x - mean) / stddev) ** 2) / (
                stddev * math.sqrt(2 * math.pi)
            )
            curve.append({"x": x, "y": round(len(values) * bin_width * pdf, 4)})
    else:
        curve.append({"x": mean, "y": float(len(values))})
    result["normal"] = {
        "mean": round(mean, 2),
        "stddev": round(stddev, 2),
        "curve": curve,
    }
    return jsonify(result)


@analysis_bp.get("/persons/<int:person_id>/analysis/timeseries")
def timeseries(person_id):
    if not _person_exists(person_id):
        return _error("Person nicht gefunden.", 404)
    try:
        interval_hours = int(request.args.get("interval_hours", "24"))
    except ValueError:
        return _error("interval_hours muss eine ganze Zahl sein.", 400)
    if not 1 <= interval_hours <= 168:
        return _error("interval_hours muss zwischen 1 und 168 liegen.", 400)
    rng, err = _resolve_range()
    if err:
        return err
    from_dt, to_dt = rng
    rows = _measurements_in_range(person_id, from_dt, to_dt)
    points = [
        {
            "zeitpunkt": _iso_z(row["zeitpunkt"]),
            "sys": row["sys"],
            "dia": row["dia"],
            "puls": row["puls"],
        }
        for row in rows
    ]

    def _mean(column):
        values = [row[column] for row in rows if row[column] is not None]
        return round(sum(values) / len(values), 1) if values else None

    return jsonify(
        {
            "person_id": person_id,
            "from": _iso_z(_to_db_time(from_dt)),
            "to": _iso_z(_to_db_time(to_dt)),
            "interval_hours": interval_hours,
            "count": len(rows),
            "points": points,
            "mean_sys": _mean("sys"),
            "mean_dia": _mean("dia"),
            "mean_puls": _mean("puls"),
        }
    )
