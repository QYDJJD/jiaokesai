from __future__ import annotations

import http.server
import json
from pathlib import Path
import socketserver
import time
import webbrowser

import numpy as np
from stable_baselines3 import PPO

from hongqiao_sim.hybrid_retrieval import HybridScenarioRetriever
from hongqiao_sim.v2_hybrid_rl import PpoGuidedRollingMilpPolicyV2, sample_shock_scenario_v2
from hongqiao_sim.v2_milp import MilpGuidance
from hongqiao_sim.v2_policies import GreedyPolicyV2
from hongqiao_sim.v2_simulator import EvacuationSimulatorV2
from run_v2_stage2_hybrid_ppo import ShockAwareRollingMilpPolicyV2

ROOT = Path(__file__).resolve().parent
MATERIALS = json.loads((ROOT / "data" / "scenario_materials_v2.json").read_text(encoding="utf-8"))["materials"]
RETRIEVER = HybridScenarioRetriever(MATERIALS, enable_dense=True)
PPO_MODEL = PPO.load(str(ROOT / "models" / "v2_hybrid_ppo" / "ppo_v2_guidance_seed_202"), device="cpu")

PAGE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"/>
<title>虹桥枢纽突发事件 · 真模型现场实时推理系统 (PPO + HiGHS MILP + BGE)</title>
<style>
  body { margin:0; font-family:"Microsoft YaHei",sans-serif; background:#0b1220; color:#e6edf7; }
  .wrap { max-width:1180px; margin:0 auto; padding:20px; }
  .card { background:#111a2e; border:1px solid #253659; border-radius:12px; padding:16px; margin-bottom:16px; }
  h1 { font-size:20px; margin:0 0 6px; }
  h2 { font-size:15px; margin:0 0 10px; color:#7dd3fc; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:16px; }
  @media(max-width:900px){ .grid{ grid-template-columns:1fr; } }
  input, select, button { background:#17233d; color:#e6edf7; border:1px solid #253659; border-radius:8px; padding:8px 12px; font-size:13px; }
  button { background:#38bdf8; color:#0b1220; font-weight:700; cursor:pointer; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { padding:8px; border-bottom:1px solid #253659; text-align:right; }
  th:first-child, td:first-child { text-align:left; }
  .hl { background:rgba(16,185,129,0.16); font-weight:700; color:#34d399; }
  .pill { display:inline-block; padding:3px 9px; border-radius:999px; font-size:12px; background:rgba(16,185,129,0.16); color:#34d399; border:1px solid rgba(16,185,129,0.4); }
</style>
</head>
<body>
<div class="wrap">
  <div class="card" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
    <div>
      <h1>上海虹桥枢纽突发事件 · 真模型现场实时推理系统</h1>
      <div style="font-size:12.5px;color:#93a4c3;">后端实时调用：BAAI/bge-small-zh-v1.5 三路检索 + ppo_v2_guidance_seed_202.zip 神经网络 + HiGHS 整数滚动 MILP</div>
    </div>
    <span class="pill">LIVE BACKEND CONNECTED</span>
  </div>

  <div class="grid">
    <div class="card">
      <h2>1. 真实 BGE + BM25 + CBR 三路混合检索（28条案例）</h2>
      <div style="display:flex;gap:8px;margin-bottom:10px;">
        <input id="q" style="flex:1;" value="上海虹桥夜间降雪高铁晚点，局部候车区封闭，远郊方向缺乏地铁接续"/>
        <button onclick="doRetrieve()">实时检索</button>
      </div>
      <div id="ret-out" style="font-size:12.5px;color:#cbd5e1;">点击“实时检索”调用本地 BGE 中文向量模型...</div>
    </div>

    <div class="card">
      <h2>2. 真实 PPO 神经网络 + HiGHS 滚动 MILP 现场求解</h2>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
        <select id="prof">
          <option value="mixed_compound_disruption">复合突发（二次冲击+局部封闭）</option>
          <option value="double_surge_metro_cutoff">双波客流+地铁停运</option>
          <option value="snow_road_congestion">雨雪道路拥堵</option>
          <option value="od_far_suburb_surge">远郊OD偏移激增</option>
          <option value="holding_zone_closure">局部候车区封闭</option>
        </select>
        <input id="seed" type="number" value="2026" style="width:90px;" title="随机种子"/>
        <button onclick="doSolve()">真模型现场求解</button>
      </div>
      <div id="solve-out" style="font-size:12.5px;color:#cbd5e1;">点击“真模型现场求解”实时运行 PPO 神经网络 + HiGHS MILP 对比...</div>
    </div>
  </div>
  <div class="card" style="margin-top:14px;">
    <h3 style="margin-top:0;font-size:15px;color:#34d399;">3. 具体多方式协同调度执行方案（PPO 引导滚动 MILP · 逐 15 分钟派车指令）</h3>
    <div id="plan-out" style="font-size:12px;color:#cbd5e1;overflow-x:auto;">点击上方“真模型现场求解”后，此处将实时输出 22:00—01:45 共 16 个时段三通道的精确地铁、公交、出租车调度指令表...</div>
  </div>
</div>
<script>
async function doRetrieve() {
  document.getElementById('ret-out').textContent = '正在调用 BGE 中文语义模型检索...';
  const r = await fetch('/api/retrieve', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({text: document.getElementById('q').value})
  });
  const d = await r.json();
  const cases = d.top3.map((c,i)=>`<div style="margin:6px 0;padding:8px;background:#17233d;border-radius:8px;"><b>#${i+1} [${c.id}] ${c.title}</b><br><span style="color:#93a4c3;">RRF=${c.fused_score.toFixed(4)} | BGE语义=${c.dense_score.toFixed(3)} | 推荐指标: ${c.indicators.join(', ')}</span></div>`).join('');
  document.getElementById('ret-out').innerHTML = `<div style="margin-bottom:6px;">耗时 <b>${d.elapsed_ms} ms</b> · 推荐补充观测：<b>${d.recommended_indicators.join(' / ')}</b></div>${cases}`;
}
async function doSolve() {
  document.getElementById('solve-out').textContent = '正在现场运行真实 PPO 神经网络 + HiGHS 滚动 MILP...';
  document.getElementById('plan-out').textContent = '正在生成 16 时段三通道具体派车指令表...';
  const r = await fetch('/api/solve', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({profile: document.getElementById('prof').value, seed: parseInt(document.getElementById('seed').value,10)||2026})
  });
  const d = await r.json();
  const rows = d.results.map(x=>`<tr class="${x.highlight?'hl':''}"><td>${x.name}</td><td>${x.wait}</td><td>${x.remaining}</td><td>${x.overflow}</td><td>${x.congested}</td><td>${x.cost}</td></tr>`).join('');
  document.getElementById('solve-out').innerHTML = `<div style="margin-bottom:6px;">情景 <b>${d.scenario_id}</b>（冲击 t=${d.shock_period}, +${d.shock_surge}人 · 泊位上限 B_nom=${d.bay_nom}辆/15分）· 总耗时 <b>${d.elapsed_ms} ms</b></div>
    <table><thead><tr><th>方法</th><th>等待(分)</th><th>滞留(人)</th><th>超容(人时)</th><th>拥堵(次)</th><th>成本(元)</th></tr></thead><tbody>${rows}</tbody></table>`;
  const prows = d.schedule.map(s=>`<tr style="${s.is_shock?'background:rgba(248,113,113,0.12);':''}">
    <td><b>${s.time}</b>${s.is_shock?' ⚡':''}</td>
    <td>${s.arr_total}人</td>
    <td>${s.metro}</td>
    <td><b>${s.bus_split}</b> <span style="color:#94a3b8;">(共${s.bus_total}/${d.bay_nom}辆)</span></td>
    <td>${s.taxi_split} <span style="color:#94a3b8;">(共${s.taxi_total}辆)</span></td>
    <td>${s.queue_after}</td>
    <td>${s.congested?'<span style="color:#f87171;">拥堵</span>':'<span style="color:#34d399;">正常</span>'}</td>
  </tr>`).join('');
  document.getElementById('plan-out').innerHTML = `<div style="margin-bottom:6px;color:#93a4c3;">格式说明：三通道依次为 <b>[中心城区 C0 / 虹桥周边 C1 / 远郊盲区 C2]</b>；⚡ 标注突发二波冲击时段。</div>
    <table><thead><tr><th>时段</th><th>新增客流</th><th>轨交疏运(人) [C0/C1/C2]</th><th>公交派车(辆) [C0/C1/C2]</th><th>出租分配(辆) [C0/C1/C2]</th><th>处置后滞留(人) [C0/C1/C2]</th><th>泊位状态</th></tr></thead><tbody>${prows}</tbody></table>`;
}
</script>
</body>
</html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, PAGE_HTML.encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        data = json.loads(self.rfile.read(length).decode("utf-8"))
        t0 = time.perf_counter()
        if self.path == "/api/retrieve":
            text = data.get("text", "")
            res = RETRIEVER.retrieve({}, text, top_k=3)
            rec_inds = []
            for r in res:
                for ind in r.material.get("candidate_indicators", []):
                    if ind not in rec_inds:
                        rec_inds.append(ind)
            out = {
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
                "recommended_indicators": rec_inds,
                "top3": [
                    {
                        "id": r.material["id"],
                        "title": r.material["title"],
                        "fused_score": r.fused_score,
                        "dense_score": r.dense_score or 0.0,
                        "indicators": r.material.get("candidate_indicators", []),
                    }
                    for r in res
                ],
            }
            self._send(200, json.dumps(out, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        elif self.path == "/api/solve":
            prof = data.get("profile", "mixed_compound_disruption")
            seed = int(data.get("seed", 2026))
            s, info = sample_shock_scenario_v2(np.random.default_rng(seed), f"LIVE_{seed}", profile=prof)
            sim = EvacuationSimulatorV2(s)
            r_g = sim.run(GreedyPolicyV2())
            r_m = sim.run(ShockAwareRollingMilpPolicyV2(lookahead=8, forecast_noise=0.22, seed=42))
            r_p = sim.run(PpoGuidedRollingMilpPolicyV2(PPO_MODEL, lookahead=8, forecast_noise=0.22, seed=42, use_exact_milp=True))
            schedule = []
            for rec in r_p.records:
                total_min = 22 * 60 + rec.minute_start
                hh, mm = (total_min // 60) % 24, total_min % 60
                schedule.append({
                    "time": f"{hh:02d}:{mm:02d}",
                    "is_shock": rec.period == info["shock_period"],
                    "arr_total": round(sum(rec.arrivals)),
                    "metro": " / ".join(str(round(x)) for x in rec.metro_people),
                    "bus_split": " / ".join(str(int(x)) for x in rec.buses_dispatched),
                    "bus_total": int(sum(rec.buses_dispatched)),
                    "taxi_split": " / ".join(str(int(x)) for x in rec.taxi_vehicles),
                    "taxi_total": int(sum(rec.taxi_vehicles)),
                    "queue_after": " / ".join(str(round(x)) for x in rec.queue_after_service),
                    "congested": bool(rec.bay_congested),
                })
            out = {
                "scenario_id": s.scenario_id,
                "shock_period": info["shock_period"],
                "shock_surge": round(info["shock_surge"]),
                "bay_nom": s.bus_bay_nominal,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
                "results": [
                    {"name": r_g.policy, "wait": round(r_g.mean_wait_minutes, 2), "remaining": round(r_g.remaining_people, 1), "overflow": round(r_g.total_post_overflow_person_minutes / 60, 1), "congested": r_g.congested_periods, "cost": round(r_g.resource_cost), "highlight": False},
                    {"name": r_m.policy, "wait": round(r_m.mean_wait_minutes, 2), "remaining": round(r_m.remaining_people, 1), "overflow": round(r_m.total_post_overflow_person_minutes / 60, 1), "congested": r_m.congested_periods, "cost": round(r_m.resource_cost), "highlight": False},
                    {"name": r_p.policy, "wait": round(r_p.mean_wait_minutes, 2), "remaining": round(r_p.remaining_people, 1), "overflow": round(r_p.total_post_overflow_person_minutes / 60, 1), "congested": r_p.congested_periods, "cost": round(r_p.resource_cost), "highlight": True},
                ],
                "schedule": schedule,
            }
            self._send(200, json.dumps(out, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        else:
            self._send(404, b"Not Found", "text/plain")


def main() -> None:
    port = 8765
    print(f"Live PPO+MILP+BGE Demo Server running at http://127.0.0.1:{port} (Press Ctrl+C to stop)")
    webbrowser.open(f"http://127.0.0.1:{port}")
    with socketserver.TCPServer(("127.0.0.1", port), Handler) as httpd:
        httpd.serve_forever()


if __name__ == "__main__":
    main()
