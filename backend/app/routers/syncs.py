from __future__ import annotations
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services.progress import (
    MODES,
    POLICIES,
    TERMINAL_BY_MODE_CHANGE,
    enrich,
    latest_audit,
    progress_of,
    remaining_of,
)
from app.services.faults import maybe_fault, maybe_pause

router = APIRouter(tags=["校时单"])


class OpenSync(BaseModel):
    device_id: int
    source_id: int
    mode: str = Field(description="步进 或 缓变")


class ChangeMode(BaseModel):
    # policy 必填：进度去留只有两种口径，没给就不许动，避免悄悄按默认口径改模
    policy: str = Field(description="作废进度 或 保留进度")


def _load(conn, ticket_id: int):
    t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
    if not t:
        raise HTTPException(404, "校时单不存在")
    return t


@router.get("/校时单")
def list_tickets():
    with db() as conn:
        rows = conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC").fetchall()
        return [enrich(conn, r) for r in rows]


@router.get("/校时单/{ticket_id}/进度")
def ticket_progress(ticket_id: int):
    """读侧唯一口径：进度还在不在、该走哪条轨。"""
    with db() as conn:
        t = _load(conn, ticket_id)
        info = progress_of(conn, t)
        info["audit"] = latest_audit(conn, ticket_id)
        return info


@router.post("/校时单")
def open_ticket(body: OpenSync):
    if body.mode not in MODES:
        raise HTTPException(400, "mode 只能是 步进 或 缓变")
    with db(immediate=True) as conn:
        device = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        source = conn.execute("SELECT * FROM sources WHERE id=?", (body.source_id,)).fetchone()
        if not device or not source:
            raise HTTPException(404, "设备或源钟不存在")
        if not source["reachable"]:
            raise HTTPException(409, "源钟不可达")
        open_n = conn.execute(
            "SELECT COUNT(*) AS c FROM sync_tickets WHERE device_id=? AND status='在途'",
            (body.device_id,),
        ).fetchone()["c"]
        if open_n:
            raise HTTPException(409, "该设备已有在途校时单")
        # 目标钟：本地钟按源钟偏移拉齐（源钟 offset 表示「本地相对源」的改正量）
        target = device["local_ms"] + source["offset_ms"]
        cur = conn.execute(
            """
            INSERT INTO sync_tickets(device_id, source_id, mode, status, target_ms, locked_offset_ms, opened_at, detail, origin_mode)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                body.device_id,
                body.source_id,
                body.mode,
                "在途",
                target,
                source["offset_ms"],
                now_iso(),
                f"开单模式={body.mode}",
                body.mode,
            ),
        )
        tid = cur.lastrowid
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("校时中", body.device_id))
        conn.execute(
            "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("校时单", tid, f"在途/{body.mode}/目标{target}", now_iso()),
        )
        return enrich(conn, conn.execute("SELECT * FROM sync_tickets WHERE id=?", (tid,)).fetchone())


@router.post("/校时单/{ticket_id}/改模")
def change_mode(ticket_id: int, body: ChangeMode):
    """在途单改 mode：进度去留按 policy 二选一。

    - 作废进度：清空/终结本单，剩余不再可续，旧轨入口即灰。
    - 保留进度：设备 local 原样保留，剩余按「新目标-当前 local」重算，
      现役轨切到新 mode，旧轨不得再假装现役。
    整个流程在一个 BEGIN IMMEDIATE 事务里做；任何一步失败（含注入故障）
    都回滚到改模前。
    """
    if body.policy not in POLICIES:
        raise HTTPException(400, "policy 只能是 作废进度 或 保留进度")
    with db(immediate=True) as conn:
        t = _load(conn, ticket_id)
        if t["status"] != "在途":
            raise HTTPException(409, "仅在途单可改模")
        old_mode = t["mode"]
        new_mode = "步进" if old_mode == "缓变" else "缓变"
        device = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()
        if not device:
            raise HTTPException(409, "设备已不在册，无法改模")
        local_before = int(device["local_ms"])
        old_active = old_mode if t["status"] == "在途" else None
        remaining_before = remaining_of(conn, t)

        # 目标在开单时锁定，改模不动它：这样「保留进度」口径下剩余与改模前一致，
        # 「作废」口径下也留下可核的对比值。改模只改轨，不改目标。
        new_target = int(t["target_ms"])

        if body.policy == "作废进度":
            new_status = TERMINAL_BY_MODE_CHANGE
            new_local = local_before
            new_remaining = None
            progress_outcome = "进度已清空（单终结，旧剩余不可续）"
            status_after = new_status
        else:
            new_status = "在途"
            new_local = local_before
            new_remaining = new_target - new_local
            progress_outcome = "进度保留（local 不动，剩余重算到新轨）"
            status_after = new_status

        conn.execute(
            """
            UPDATE sync_tickets
               SET mode=?, status=?, target_ms=?, mode_changed_at=?, progress_policy=?, origin_mode=COALESCE(origin_mode, ?), detail=?
             WHERE id=?
            """,
            (
                new_mode,
                new_status,
                new_target,
                now_iso(),
                body.policy,
                old_mode,
                (t["detail"] or "") + f" | 改模 {old_mode}->{new_mode}/{body.policy}",
                ticket_id,
            ),
        )
        maybe_fault("ticket_updated")
        maybe_pause("after_ticket_update")

        if body.policy == "作废进度":
            # 终结单不再占设备「校时中」，给后续新单一个干净的起点
            conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", device["id"]))
            closed_at = now_iso()
            conn.execute("UPDATE sync_tickets SET closed_at=? WHERE id=?", (closed_at, ticket_id))

        conn.execute(
            """
            INSERT INTO mode_change_audits(
                ticket_id, old_mode, new_mode, policy, status_before, status_after,
                local_before_ms, local_after_ms, remaining_before_ms, remaining_after_ms,
                progress_outcome, active_track_before, active_track_after, at, note
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                ticket_id,
                old_mode,
                new_mode,
                body.policy,
                "在途",
                status_after,
                local_before,
                new_local,
                remaining_before,
                new_remaining,
                progress_outcome,
                old_active,
                new_mode if new_status == "在途" else None,
                now_iso(),
                "改模审计",
            ),
        )
        maybe_fault("audit_written")

        # 对读投影：把「进度去留 + 现役轨」写进同一条审计投影，屏幕上一眼对齐
        conn.execute(
            "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            (
                "改模",
                ticket_id,
                f"{old_mode}->{new_mode} {body.policy} 进度={progress_outcome} 现役轨={new_mode if new_status == '在途' else '无'}",
                now_iso(),
            ),
        )
        maybe_fault("projection_written")

        t2 = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        info = progress_of(conn, t2)
        info["audit"] = latest_audit(conn, ticket_id)
        return info


@router.post("/校时单/{ticket_id}/收口")
def close_ticket(ticket_id: int):
    with db(immediate=True) as conn:
        t = _load(conn, ticket_id)
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=? WHERE id=?",
            ("已收口", now_iso(), ticket_id),
        )
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", t["device_id"]))
        return enrich(conn, conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())


@router.post("/校时单/{ticket_id}/失败回滚")
def rollback_ticket(ticket_id: int):
    with db(immediate=True) as conn:
        t = _load(conn, ticket_id)
        if t["status"] != "在途":
            raise HTTPException(409, "仅在途单可回滚")
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=?, detail=? WHERE id=?",
            ("已回滚", now_iso(), (t["detail"] or "") + " | 失败回滚", ticket_id),
        )
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", t["device_id"]))
        return enrich(conn, conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())
