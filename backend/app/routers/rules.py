from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_to_dict

router = APIRouter(tags=["钟规"])


class RulesPatch(BaseModel):
    default_mode: str | None = None
    step_threshold_ms: int | None = None
    slew_rate_ppm: int | None = None
    stamp_follow: str | None = None
    mode_change_policy: str | None = None


@router.get("/钟规")
def get_rules():
    with db() as conn:
        return row_to_dict(conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone())


@router.patch("/钟规")
def patch_rules(body: RulesPatch):
    with db() as conn:
        row = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        if not row:
            raise HTTPException(404, "钟规不存在")
        default_mode = body.default_mode or row["default_mode"]
        step_threshold_ms = body.step_threshold_ms if body.step_threshold_ms is not None else row["step_threshold_ms"]
        slew_rate_ppm = body.slew_rate_ppm if body.slew_rate_ppm is not None else row["slew_rate_ppm"]
        stamp_follow = body.stamp_follow or row["stamp_follow"]
        mode_change_policy = body.mode_change_policy or row["mode_change_policy"]
        if default_mode not in ("步进", "缓变"):
            raise HTTPException(400, "default_mode 只能是 步进 或 缓变")
        if stamp_follow not in ("跟新钟", "跟旧钟"):
            raise HTTPException(400, "stamp_follow 只能是 跟新钟 或 跟旧钟")
        if mode_change_policy not in ("作废进度", "保留进度"):
            raise HTTPException(400, "mode_change_policy 只能是 作废进度 或 保留进度")
        conn.execute(
            "UPDATE clock_rules SET default_mode=?, step_threshold_ms=?, slew_rate_ppm=?, stamp_follow=?, mode_change_policy=? WHERE id=1",
            (default_mode, step_threshold_ms, slew_rate_ppm, stamp_follow, mode_change_policy),
        )
        return row_to_dict(conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone())
