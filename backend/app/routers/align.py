from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services.progress import enrich, latest_audit, progress_of

router = APIRouter(tags=["对读屏"])


@router.get("/对读")
def align_view():
    with db() as conn:
        devices = [row_to_dict(r) for r in conn.execute("SELECT * FROM devices ORDER BY id").fetchall()]
        sources = [row_to_dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY id").fetchall()]
        raw_tickets = conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC LIMIT 20").fetchall()
        tickets = [enrich(conn, t) for t in raw_tickets]
        stamps = [row_to_dict(r) for r in conn.execute("SELECT * FROM write_stamps ORDER BY id DESC LIMIT 20").fetchall()]
        drifts = [row_to_dict(r) for r in conn.execute("SELECT * FROM drift_rows ORDER BY id DESC LIMIT 20").fetchall()]
        bucket = [row_to_dict(r) for r in conn.execute("SELECT * FROM align_bucket ORDER BY id DESC LIMIT 30").fetchall()]
        audits = [row_to_dict(r) for r in conn.execute("SELECT * FROM mode_change_audits ORDER BY id DESC LIMIT 20").fetchall()]
        # refresh projections
        for d in devices:
            conn.execute(
                "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                ("设备", d["id"], f"{d['name']}:{d['local_ms']}/{d['sync_state']}", now_iso()),
            )
        return {
            "设备": devices,
            "源钟": sources,
            "校时单": tickets,
            "写戳": stamps,
            "漂移": drifts,
            "改模审计": audits,
            "投影桶": bucket,
        }
