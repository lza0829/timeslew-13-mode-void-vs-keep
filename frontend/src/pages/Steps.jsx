import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Steps() {
  const [rows, setRows] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [tid, setTid] = useState(0);
  const [err, setErr] = useState("");
  const load = () =>
    Promise.all([api("/拨表"), api("/校时单")])
      .then(([a, b]) => {
        setRows(a);
        const open = b.filter((x) => x.status === "在途" && x.mode === "步进");
        setTickets(open);
        setTid(open[0] ? open[0].id : 0);
      })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => {
    load();
  }, []);
  return (
    <div>
      <h1>拨表轨</h1>
      <p className="muted">步进模式：一次跳到目标钟。仅现役轨为步进的在途单可拨。</p>
      <div className="row" style={{ marginTop: "0.8rem" }}>
        <select value={tid} onChange={(e) => setTid(Number(e.target.value))}>
          {tickets.length === 0 && <option value={0}>暂无现役拨表单</option>}
          {tickets.map((t) => <option key={t.id} value={t.id}>单#{t.id}</option>)}
        </select>
        <button
          className="primary"
          disabled={!tid}
          onClick={() => api(`/拨表/${tid}`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}
        >
          执行步进
        </button>
      </div>
      {!tickets.length && (
        <p className="muted">现役轨不是步进（或没有在途单）：先在校时单里开/改到步进模式。</p>
      )}
      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>单</th><th>前</th><th>后</th><th>结果</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.ticket_id}</td><td>{r.before_ms}</td><td>{r.after_ms}</td><td>{r.result}</td></tr>)}</tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
