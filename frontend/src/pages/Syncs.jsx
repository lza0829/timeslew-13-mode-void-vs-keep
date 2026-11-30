import React, { useEffect, useState } from "react";
import { api } from "../api";

function trackLamp(label, track) {
  const active = track && track.active;
  return (
    <span className={active ? "badge busy" : "badge"} title={track ? track.reason : ""}>
      {label}
      {active ? " 现役" : " 灰"}
    </span>
  );
}

function modeCell(t) {
  const changed = t.origin_mode && t.origin_mode !== t.mode;
  const cls = changed ? "badge warn" : "badge";
  const text = changed ? `${t.origin_mode}→${t.mode}` : t.mode;
  return <span className={cls}>{text}</span>;
}

export default function Syncs() {
  const [rows, setRows] = useState([]);
  const [devices, setDevices] = useState([]);
  const [sources, setSources] = useState([]);
  const [deviceId, setDeviceId] = useState(1);
  const [sourceId, setSourceId] = useState(1);
  const [mode, setMode] = useState("缓变");
  const [policies, setPolicies] = useState({});
  const [err, setErr] = useState("");
  const load = () =>
    Promise.all([api("/校时单"), api("/设备"), api("/源钟"), api("/钟规")])
      .then(([a, b, c, rules]) => {
        setRows(a);
        setDevices(b);
        setSources(c);
        if (b[0]) setDeviceId(b[0].id);
        if (c[0]) setSourceId(c[0].id);
        setPolicies((prev) => {
          const next = { ...prev };
          a.forEach((t) => {
            if (!next[t.id]) next[t.id] = rules.mode_change_policy || "作废进度";
          });
          return next;
        });
      })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => {
    load();
  }, []);

  const open = () =>
    api("/校时单", { method: "POST", body: JSON.stringify({ device_id: deviceId, source_id: sourceId, mode }) })
      .then(load)
      .catch((e) => setErr(String(e.message || e)));

  const changeMode = (t) =>
    api(`/校时单/${t.id}/改模`, {
      method: "POST",
      body: JSON.stringify({ policy: policies[t.id] || "作废进度" }),
    })
      .then(load)
      .catch((e) => setErr(String(e.message || e)));

  return (
    <div>
      <h1>校时单</h1>
      <p className="lead">
        在途单改 mode：进度去留只有两种口径——作废本单进度，或保留已拧到的 local 并切到新轨。改模后立刻对照 mode 列、设备 local、剩余旁读与现役轨灯。
      </p>
      <div className="card" style={{ marginTop: "0.8rem" }}>
        <div className="row">
          <select value={deviceId} onChange={(e) => setDeviceId(Number(e.target.value))}>
            {devices.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
          <select value={sourceId} onChange={(e) => setSourceId(Number(e.target.value))}>
            {sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            <option>缓变</option>
            <option>步进</option>
          </select>
          <button className="primary" onClick={open}>开校时单</button>
        </div>
      </div>
      <table style={{ marginTop: "1rem" }}>
        <thead>
          <tr>
            <th>ID</th>
            <th>设备</th>
            <th>模式</th>
            <th>状态</th>
            <th>目标ms</th>
            <th>local旁读</th>
            <th>剩余旁读</th>
            <th>现役轨灯</th>
            <th>进度口径</th>
            <th>改模（进度去留）</th>
            <th>动作</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.id}>
              <td>{t.id}</td>
              <td>{t.device_id}</td>
              <td>{modeCell(t)}</td>
              <td>{t.status}</td>
              <td>{t.target_ms}</td>
              <td className="mono">{t.local_ms == null ? "—" : t.local_ms}</td>
              <td className="mono">{t.remaining_ms == null ? "已清空" : `${t.remaining_ms} ms`}</td>
              <td className="row">
                {trackLamp("拨表", t.tracks && t.tracks["步进"])}
                {trackLamp("拧表", t.tracks && t.tracks["缓变"])}
              </td>
              <td>
                <span className={t.status === "在途" ? "badge busy" : "badge warn"} title={t.progress_note}>
                  {t.status === "在途" ? `可续 / ${t.mode}` : "不可按旧剩余续"}
                </span>
                {t.progress_policy && <span className="badge">{t.progress_policy}</span>}
              </td>
              <td>
                <div className="row" style={{ marginTop: 0 }}>
                  <select
                    value={policies[t.id] || "作废进度"}
                    onChange={(e) => setPolicies((p) => ({ ...p, [t.id]: e.target.value }))}
                    disabled={t.status !== "在途"}
                  >
                    <option>作废进度</option>
                    <option>保留进度</option>
                  </select>
                  <button
                    className="warn"
                    disabled={t.status !== "在途"}
                    onClick={() => changeMode(t)}
                  >
                    改模
                  </button>
                </div>
              </td>
              <td className="row">
                <button disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/收口`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>收口</button>
                <button className="warn" disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/失败回滚`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>回滚</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
