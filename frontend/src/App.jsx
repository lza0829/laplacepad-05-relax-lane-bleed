import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";

/** 底区四页：不用顶栏多签，也不做左轨目录 */
const DETAIL = [
  { id: "边载", title: "边载台" },
  { id: "松弛", title: "松弛席" },
  { id: "习阵", title: "习阵册" },
  { id: "班次", title: "班次栏" },
];

async function api(path, opts) {
  const r = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!r.ok) {
    const t = await r.text();
    throw new Error(t || r.statusText);
  }
  return r.json();
}

function Stamp({ ok, children }) {
  const cls = ok == null ? "stamp" : ok ? "stamp ok" : "stamp bad";
  const mark = ok == null ? "未" : ok ? "过" : "红";
  return (
    <span className={cls}>
      <b>{mark}</b>
      {children}
    </span>
  );
}

function HeatField({ samples, w, h, title, note }) {
  if (!samples?.length || !w || !h) {
    return (
      <div className="field void">
        <p>格床空着</p>
        <span>{note || "这一轮还没有松弛场；先选工况再按「跑松弛」。"}</span>
      </div>
    );
  }
  let min = samples[0];
  let max = samples[0];
  for (const v of samples) {
    if (v < min) min = v;
    if (v > max) max = v;
  }
  const span = Math.max(1e-12, max - min);
  const cells = [];
  for (let j = 0; j < h; j++) {
    for (let i = 0; i < w; i++) {
      const v = samples[j * w + i] ?? 0;
      const t = (v - min) / span;
      cells.push(
        <i
          key={`${i}-${j}`}
          style={{
            background: `color-mix(in srgb, #1c1916 ${Math.round(t * 78)}%, #f3ebe1)`,
          }}
          title={Number(v).toFixed(5)}
        />,
      );
    }
  }
  return (
    <div className="field">
      <div className="field-frame" style={{ gridTemplateColumns: `repeat(${w}, 1fr)` }}>
        {cells}
      </div>
      <div className="field-tag">
        <em>格床</em>
        <strong>{title}</strong>
        <span>
          {w}×{h} 抽样
        </span>
      </div>
    </div>
  );
}

function fmtSci(v, digits = 3) {
  return v == null ? "—" : Number(v).toExponential(digits);
}

export default function App() {
  const [detail, setDetail] = useState("边载");
  const [status, setStatus] = useState(null);
  const [catalog, setCatalog] = useState({ 工况: [], 习阵: [] });
  const [caseId, setCaseId] = useState("harmonic_xy");
  const [drillId, setDrillId] = useState("drill_residual");
  const [round, setRound] = useState(null);
  const [exportText, setExportText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [drillResult, setDrillResult] = useState(null);
  const reqRef = useRef(0);

  const currentCase = useMemo(
    () => (catalog.工况 || []).find((c) => c.编号 === caseId),
    [catalog, caseId],
  );

  // 只认「本次所选工况」的那一轮；别的工况的场一律不拿来充数。
  const shown = round && round.工况编号 === caseId ? round : null;
  const solve = shown?.最近求解 || null;
  const asan = shown?.最近净安 || null;
  const sameRound = !!shown?.净安同轮;
  const samples = solve?.场抽样 || [];
  const sw = solve?.场抽样宽 || 0;
  const sh = solve?.场抽样高 || 0;
  const g = shown?.门闩 || {};

  const loadRound = useCallback(async (cid) => {
    const token = ++reqRef.current;
    const [rnd, ex] = await Promise.all([
      api(`/api/round?编号=${encodeURIComponent(cid)}`),
      api(`/api/export?编号=${encodeURIComponent(cid)}`),
    ]);
    if (token !== reqRef.current) return null; // 切得太快，丢弃旧回包
    setRound(rnd.本轮);
    setExportText(ex.文本 || "");
    return rnd.本轮;
  }, []);

  const refreshAll = useCallback(
    async (cid) => {
      setErr("");
      const [st, cat] = await Promise.all([api("/api/status"), api("/api/catalog")]);
      setStatus(st);
      setCatalog(cat);
      await loadRound(cid);
    },
    [loadRound],
  );

  useEffect(() => {
    refreshAll(caseId).catch((e) => setErr(String(e.message || e)));
  }, [caseId, refreshAll]);

  const runSolve = async () => {
    setBusy(true);
    setErr("");
    try {
      await api("/api/solve", {
        method: "POST",
        body: JSON.stringify({ 编号: caseId }),
      });
      await loadRound(caseId);
      setStatus(await api("/api/status"));
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  const runAsan = async () => {
    setBusy(true);
    setErr("");
    try {
      await api("/api/asan", {
        method: "POST",
        body: JSON.stringify({ 编号: caseId }),
      });
      await loadRound(caseId);
      setStatus(await api("/api/status"));
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  const runDrill = async () => {
    setBusy(true);
    setErr("");
    try {
      const r = await api("/api/drill", {
        method: "POST",
        body: JSON.stringify({ 编号: drillId }),
      });
      setDrillResult(r);
      setDetail("习阵");
      await loadRound(caseId); // 旁路习阵不并入主路径，重读仍是本轮
      setStatus(await api("/api/status"));
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  const alignedNote = shown
    ? shown.同轮?.摘要
    : "本轮未跑；格床、余量与对照都留白，不借用别的方式的场。";

  const detailBody = () => {
    if (detail === "边载") {
      return (
        <div className="sheet-grid">
          <div>
            <h4>边载台</h4>
            <p>{currentCase?.说明 || "尚未选定工况。"}</p>
            <ul className="plain">
              <li>边载形态：{currentCase?.边载 || "—"}</li>
              <li>所选方式：{currentCase?.松弛 || "—"}</li>
              <li>本轮方式：{solve?.松弛方式 || "未跑"}</li>
              <li>本轮轮号：{shown?.轮编号 || "未跑"}</li>
              <li>
                最近横×纵：
                {solve ? `${solve.横格} × ${solve.纵格}` : "未装载"}
              </li>
              <li>
                步长：
                {solve
                  ? `${Number(solve.横步).toFixed(5)} / ${Number(solve.纵步).toFixed(5)}`
                  : "—"}
              </li>
            </ul>
          </div>
          <div>
            <h4>余量屏 · 范数对读</h4>
            <ul className="plain">
              <li>
                余量：{fmtSci(solve?.余量)}
                （{solve ? (solve.余量通过 ? "门内" : "超门") : "未跑"}）
              </li>
              <li>最大对照：{fmtSci(solve?.最大对照误差)}</li>
              <li>二范对照：{fmtSci(solve?.二范对照误差)}</li>
            </ul>
            <p className="hint">
              余量屏、范数对读与格床同属一轮：这一轮的方式是
              {solve?.松弛方式 ? `「${solve.松弛方式}」` : "未跑"}。
            </p>
          </div>
        </div>
      );
    }
    if (detail === "松弛") {
      return (
        <div className="sheet-grid">
          <div>
            <h4>松弛席</h4>
            <ul className="plain">
              <li>所选方式：{currentCase?.松弛 || "—"}</li>
              <li>本轮方式：{solve?.松弛方式 || "未跑"}</li>
              <li>本轮轮号：{shown?.轮编号 || "未跑"}</li>
              <li>轮次：{solve?.迭代轮次 ?? "—"}</li>
              <li>总通过：{solve ? (solve.总通过 ? "齐" : "未齐") : "未跑"}</li>
            </ul>
            <p className={shown?.方式一致 === false ? "hint bad-text" : "hint"}>
              {shown?.同轮?.摘要 || alignedNote}
            </p>
          </div>
          <div>
            <h4>净安闸</h4>
            <ul className="plain">
              <li>
                净安：
                {sameRound
                  ? asan.安检净
                    ? "净"
                    : "红"
                  : asan
                    ? "缺松弛，本轮未齐"
                    : "未跑"}
              </li>
              <li>
                净安耗时：
                {sameRound && asan?.耗时毫秒 != null
                  ? `${Number(asan.耗时毫秒).toFixed(1)} ms`
                  : "—"}
              </li>
              <li>
                松弛耗时：
                {solve?.耗时毫秒 != null ? `${Number(solve.耗时毫秒).toFixed(1)} ms` : "—"}
              </li>
            </ul>
            <p className="hint">
              {sameRound
                ? asan?.安检说明 || "本轮净安已并入。"
                : "本轮还没有松弛场，净安单独跑不算收口。"}
            </p>
          </div>
        </div>
      );
    }
    if (detail === "习阵") {
      return (
        <div className="sheet-grid">
          <div>
            <h4>习阵册</h4>
            <div className="inline-row">
              <select value={drillId} onChange={(e) => setDrillId(e.target.value)}>
                {(catalog.习阵 || []).map((d) => (
                  <option key={d.编号} value={d.编号}>
                    {d.标题}
                  </option>
                ))}
              </select>
              <button type="button" className="act" disabled={busy} onClick={runDrill}>
                跑习阵
              </button>
            </div>
            <p className="hint">
              {(catalog.习阵 || []).find((d) => d.编号 === drillId)?.说明 || ""}
            </p>
            <p className="hint">
              习阵是旁路核验，只出核对，不并入主路径本轮，也不改格床。
            </p>
          </div>
          <div>
            <h4>核对</h4>
            {drillResult ? (
              <>
                <p>
                  「{drillResult.习阵?.标题}」
                  {drillResult.习阵通过 ? "通过" : "未过"}
                </p>
                <p className="hint">
                  习阵工况：{drillResult.工况编号 || "—"} · 方式：
                  {drillResult.松弛方式 || "—"} · 记号：{drillResult.场记号 || "—"}
                </p>
                <ul className="checks">
                  {(drillResult.核对 || []).map((k) => (
                    <li key={k.项} className={k.通过 ? "ok" : "bad"}>
                      {k.项} · {k.通过 ? "过" : "红"}
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <p className="hint">尚未跑习阵。</p>
            )}
          </div>
        </div>
      );
    }
    return (
      <div className="sheet-grid">
        <div>
          <h4>班次栏</h4>
          <ul className="plain">
            <li>求解 {status?.求解次数 ?? 0}</li>
            <li>净安 {status?.净安次数 ?? 0}</li>
            <li>习阵 {status?.习阵次数 ?? 0}</li>
            <li>进程异常 {status?.进程异常 ?? 0}</li>
            <li>普通二进制 {status?.普通二进制就绪 ? "就绪" : "缺"}</li>
            <li>净化二进制 {status?.净化二进制就绪 ? "就绪" : "缺"}</li>
          </ul>
        </div>
        <div>
          <h4>网况摘录</h4>
          <pre>{exportText || "摘要空。写出后显示纯文本行。"}</pre>
        </div>
      </div>
    );
  };

  return (
    <div className="pad">
      <header className="top">
        <div className="name">
          <strong>稳网</strong>
          <span>静网边载 · 邻格松弛 · 余量对照合取 · 不展示原始结构包</span>
        </div>
        <div className="ops">
          <button type="button" className="act solid" disabled={busy} onClick={runSolve}>
            跑松弛
          </button>
          <button type="button" className="act" disabled={busy} onClick={runAsan}>
            跑净安
          </button>
          <button
            type="button"
            className="act"
            disabled={busy}
            onClick={() => refreshAll(caseId).catch((e) => setErr(String(e.message || e)))}
          >
            重读网况
          </button>
          <button
            type="button"
            className="act"
            disabled={busy}
            onClick={async () => {
              try {
                const ex = await api(`/api/export?编号=${encodeURIComponent(caseId)}`);
                setExportText(ex.文本 || "");
                setDetail("班次");
              } catch (e) {
                setErr(String(e.message || e));
              }
            }}
          >
            写出网况摘录
          </button>
        </div>
      </header>

      <section className="runway" aria-label="格床廊工况">
        <div className="runway-label">格床廊</div>
        <div className="chips">
          {(catalog.工况 || []).map((c) => (
            <button
              key={c.编号}
              type="button"
              className={caseId === c.编号 ? "chip on" : "chip"}
              onClick={() => setCaseId(c.编号)}
            >
              <span>{c.标题}</span>
              <small>
                {c.边载} · {c.松弛}
              </small>
            </button>
          ))}
        </div>
      </section>

      {err ? <div className="err">{err}</div> : null}

      <section className="hero">
        <HeatField
          samples={samples}
          w={sw}
          h={sh}
          title={`${shown?.工况标题 || currentCase?.标题 || "未选"} · ${
            solve?.松弛方式 || "未跑"
          }`}
          note={alignedNote}
        />
        <aside className="verdict" aria-label="裁决带">
          <div className="v-head">裁决 · {solve?.松弛方式 || "未跑"}</div>
          <div className="v-item">
            <span>余量屏</span>
            <Stamp ok={solve ? !!solve.余量通过 : null}>{fmtSci(solve?.余量, 2)}</Stamp>
          </div>
          <div className="v-item">
            <span>范数对读 · 最大</span>
            <Stamp ok={solve ? !!solve.最大对照通过 : null}>
              {fmtSci(solve?.最大对照误差, 2)}
            </Stamp>
          </div>
          <div className="v-item">
            <span>范数对读 · 二范</span>
            <Stamp ok={solve ? !!solve.二范对照通过 : null}>
              {fmtSci(solve?.二范对照误差, 2)}
            </Stamp>
          </div>
          <div className="v-item">
            <span>净安闸</span>
            <Stamp ok={sameRound ? !!asan.安检净 : null}>
              {sameRound ? (asan.安检净 ? "净" : "红") : "—"}
            </Stamp>
          </div>
          <div className="v-item">
            <span>耗时</span>
            <Stamp ok={g.求解耗时 ? !!g.求解耗时.通过 : null}>
              {solve?.耗时毫秒 != null ? `${Number(solve.耗时毫秒).toFixed(0)} ms` : "—"}
            </Stamp>
          </div>
          <p className="v-note">{shown?.同轮?.摘要 || alignedNote}</p>
        </aside>
      </section>

      <section className="lower">
        <nav className="faces" aria-label="细况">
          {DETAIL.map((d) => (
            <button
              key={d.id}
              type="button"
              className={detail === d.id ? "face on" : "face"}
              onClick={() => setDetail(d.id)}
            >
              {d.title}
            </button>
          ))}
        </nav>
        <div className="sheet">{detailBody()}</div>
      </section>
    </div>
  );
}
