"""单一进度口径。

进度只从「当前设备本地钟」与「本单目标」推出来，不缓存第二套剩余。
现役轨直接由单的 mode 决定：在途单某一刻只允许一条轨可执行。
改模的分叉（作废 / 保进度）也落在这里，保证读侧与写侧同源。
"""
from __future__ import annotations

MODES = ("步进", "缓变")
POLICIES = ("作废进度", "保留进度")

# 单终结态：不再视为在途，剩余不再可续
TERMINAL_BY_MODE_CHANGE = "已改模作废"


def _device(conn, ticket):
    return conn.execute("SELECT * FROM devices WHERE id=?", (ticket["device_id"],)).fetchone()


def remaining_of(conn, ticket) -> int | None:
    """在途单的剩余 = 目标 - 当前本地钟；终结单不给剩余（避免旧剩余旁读）。"""
    if ticket["status"] != "在途":
        return None
    device = _device(conn, ticket)
    if not device:
        return None
    return int(ticket["target_ms"]) - int(device["local_ms"])


def progress_of(conn, ticket) -> dict:
    device = _device(conn, ticket)
    local_ms = int(device["local_ms"]) if device else None
    remaining = remaining_of(conn, ticket)
    status = ticket["status"]
    mode = ticket["mode"]
    changed = ticket["mode_changed_at"] is not None
    policy = ticket["progress_policy"] if changed else None
    origin = ticket["origin_mode"] or mode

    if status == "在途":
        active_track = mode
        state = "可续"
        state_note = f"剩余 {remaining} ms 可沿{mode}轨推进"
    else:
        active_track = None
        state = "已作废" if status == TERMINAL_BY_MODE_CHANGE else "已终结"
        state_note = "本单剩余已清空，不可按旧剩余续拧"

    tracks = {}
    for m in MODES:
        is_active = status == "在途" and mode == m
        if status != "在途":
            reason = "单已终结，旧剩余不可续"
        elif is_active:
            reason = "现役轨"
        else:
            reason = f"非现役轨（本单现走{mode}）"
        tracks[m] = {
            "was": origin == m,
            "active": is_active,
            "available": is_active,
            "reason": reason,
        }

    return {
        "ticket_id": ticket["id"],
        "device_id": ticket["device_id"],
        "status": status,
        "mode": mode,
        "origin_mode": origin,
        "mode_changed_at": ticket["mode_changed_at"],
        "active_track": active_track,
        "progress_policy": policy,
        "local_ms": local_ms,
        "target_ms": int(ticket["target_ms"]),
        "remaining_ms": remaining,
        "progress_state": state,
        "progress_note": state_note,
        "tracks": tracks,
    }


def latest_audit(conn, ticket_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM mode_change_audits WHERE ticket_id=? ORDER BY id DESC LIMIT 1",
        (ticket_id,),
    ).fetchone()
    return dict(row) if row else None


def enrich(conn, ticket) -> dict:
    info = progress_of(conn, ticket)
    row = dict(ticket)
    row.update(
        {
            "local_ms": info["local_ms"],
            "remaining_ms": info["remaining_ms"],
            "active_track": info["active_track"],
            "progress_state": info["progress_state"],
            "progress_note": info["progress_note"],
            "progress_policy": info["progress_policy"],
            "origin_mode": info["origin_mode"],
            "tracks": info["tracks"],
        }
    )
    return row
