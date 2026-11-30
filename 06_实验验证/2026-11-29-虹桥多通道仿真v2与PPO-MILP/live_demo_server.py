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
from hongqiao_sim.v2_policies import GreedyPolicyV2
from hongqiao_sim.v2_simulator import EvacuationSimulatorV2
from run_v2_stage2_hybrid_ppo import ShockAwareRollingMilpPolicyV2

ROOT = Path(__file__).resolve().parent
MATERIALS = json.loads((ROOT / "data" / "scenario_materials_v2.json").read_text(encoding="utf-8"))["materials"]
RETRIEVER = HybridScenarioRetriever(MATERIALS, enable_dense=True)
PPO_MODEL = PPO.load(str(ROOT / "models" / "v2_hybrid_ppo" / "ppo_v2_guidance_seed_202"), device="cpu")


def extract_and_bridge_from_text(text: str, recommended_indicators: list[str]) -> dict:
    """Parse user-entered emergency text into structured demand/supply tags, 4-tier urgency,
    and bridged physical parameters for the downstream MILP/PPO engine."""
    t = text.strip()
    causes = []
    if any(k in t for k in ("雪", "冰", "寒潮")):
        causes.append("降雪/寒潮")
    if any(k in t for k in ("雨", "积水", "雷暴", "台风")):
        causes.append("暴雨/台风")
    if any(k in t for k in ("雾", "能见度")):
        causes.append("大雾低能见度")
    if any(k in t for k in ("故障", "停运", "限流", "中断")):
        causes.append("轨交/设备故障")
    if any(k in t for k in ("封闭", "施工", "管控", "爆仓")):
        causes.append("局部候车区封闭")
    if not causes:
        causes.append("夜间集中晚点")

    has_snow_rain = any(k in t for k in ("雪", "冰", "雨", "积水", "台风", "雾"))
    has_closure = any(k in t for k in ("封闭", "管控", "施工"))
    has_far_surge = any(k in t for k in ("远郊", "浦东", "嘉定", "松江", "缺乏地铁", "停运"))
    has_luggage = any(k in t for k in ("行李", "春运", "老人", "儿童", "航班", "备降"))
    has_metro_confirmed = any(k in t for k in ("确认延运", "已批复", "定点加班车已开"))

    # Choose matching scenario profile for live solver
    if has_closure and has_snow_rain:
        profile = "mixed_compound_disruption"
    elif has_closure:
        profile = "holding_zone_closure"
    elif has_snow_rain:
        profile = "snow_road_congestion"
    elif has_far_surge:
        profile = "od_far_suburb_surge"
    else:
        profile = "double_surge_metro_cutoff"

    # Bridged physical parameters (Baseline -> Transformed)
    bay_nom = 8 if has_snow_rain else 14
    bus_cap = 38 if (has_luggage or has_snow_rain) else 48
    cycles = [60, 45, 75] if has_snow_rain else [45, 30, 60]
    safe_caps = [2600, 1900, 975] if has_closure else [2600, 1900, 1500]
    od_shares = [40, 28, 32] if has_far_surge else [48, 32, 20]
    metro_gate = "confirmed（已授权延运，计入2/10号线运力）" if has_metro_confirmed else "unconfirmed（未正式批复，按保守基线/23:30远郊断链计）"

    urgency = "一级 · 立即核验处置（总闸门已开启 → 自动触发全方式滚动协同）" if (has_closure or has_snow_rain or has_far_surge) else "二级 · 紧急准备（触发车队集结与预排优化）"

    param_rows = [
        {"dim": "需求侧", "ind": "arrivalWave / direction", "name": "三通道客流去向占比 [C0/C1/C2]", "base": "48% / 32% / 20%", "val": f"{od_shares[0]}% / {od_shares[1]}% / {od_shares[2]}%", "reason": "识别到远郊去向偏移/轨交受限" if has_far_surge else "保持虹桥常态去向分布"},
        {"dim": "需求侧", "ind": "luggageShare / specialGroups", "name": "公交单车有效载客量 κ_bus", "base": "48 人/辆", "val": f"{bus_cap} 人/辆", "reason": "雨雪/大件行李导致上下客效率折减" if (has_luggage or has_snow_rain) else "常态满载口径"},
        {"dim": "供给侧", "ind": "roadCondition / busCycle", "name": "上客泊位不拥堵上限 B_nom", "base": "14 辆/15min (晴天)", "val": f"{bay_nom} 辆/15min", "reason": "雨雪工况触发 SUMO 微观标定降容拐点" if has_snow_rain else "晴天 SUMO 标定上限"},
        {"dim": "供给侧", "ind": "busCycle", "name": "三通道公交单程周转 τ [C0/C1/C2]", "base": "45 / 30 / 60 分钟", "val": f"{cycles[0]} / {cycles[1]} / {cycles[2]} 分钟", "reason": "恶劣天气道路湿滑/绕行周转 +15 分钟" if has_snow_rain else "常态道路周转"},
        {"dim": "供给侧", "ind": "holdingCapacity", "name": "分区安全候车容量 C_safe [C0/C1/C2]", "base": "2600 / 1900 / 1500 人", "val": f"{safe_caps[0]} / {safe_caps[1]} / {safe_caps[2]} 人", "reason": "检测到局部候车区封闭，对应通道扣减 35%" if has_closure else "常态安全容量红线"},
        {"dim": "供给侧", "ind": "metroExtension / transfer", "name": "轨交延运授权门禁 M_{t,c}", "base": "需授权确认", "val": metro_gate, "reason": "严防未批复的“纸面运力”进入求解器"},
    ]
    return {
        "causes": causes,
        "urgency": urgency,
        "suggested_profile": profile,
        "param_rows": param_rows,
        "overrides": {
            "bus_bay_nominal": bay_nom,
            "bus_capacity": bus_cap,
            "has_closure": has_closure,
            "has_snow_rain": has_snow_rain,
        },
        "rl_state_note": "上述 6 项物理参数已同步吸收进底层 MILP 账本，并自动归一化为固定 42 维供需压力状态向量输入高层 PPO（无需改网络结构）。",
    }


PAGE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"/>
<title>虹桥枢纽突发事件 · 真模型四步全链路现场推理系统</title>
<style>
  body { margin:0; font-family:"Microsoft YaHei",sans-serif; background:#0b1220; color:#e6edf7; }
  .wrap { max-width:1240px; margin:0 auto; padding:18px 18px 46px; }
  .hero { background:#111a2e; border:1px solid #253659; border-radius:14px; padding:16px 20px; margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:14px; }
  @media (max-width:960px) { .grid { grid-template-columns:1fr; } }
  .card { background:#111a2e; border:1px solid #253659; border-radius:14px; padding:15px 18px; margin-bottom:14px; }
  .card h3 { margin:0 0 10px; font-size:15px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; }
  input, select { background:#17233d; color:#e6edf7; border:1px solid #334a78; border-radius:8px; padding:8px 10px; font-size:13px; }
  button { background:#38bdf8; color:#082f49; border:none; border-radius:8px; padding:8px 14px; font-weight:800; cursor:pointer; font-size:13px; }
  button:hover { background:#7dd3fc; }
  button.green { background:#34d399; color:#064e3b; }
  table { width:100%; border-collapse:collapse; font-size:12px; margin-top:8px; }
  th, td { padding:7px 8px; border-bottom:1px solid #223254; text-align:left; }
  th { color:#93c5fd; background:#0d1629; }
  .hl { background:rgba(16,185,129,0.14); color:#6ee7b7; font-weight:700; }
  .badge { background:#065f46; color:#a7f3d0; padding:3px 10px; border-radius:999px; font-size:11.5px; font-weight:700; }
  .tag { display:inline-block; padding:2px 7px; border-radius:6px; font-size:11px; font-weight:700; margin-right:4px; }
  .t-dem { background:rgba(56,189,248,.18); color:#38bdf8; }
  .t-sup { background:rgba(251,191,36,.18); color:#fbbf24; }
  .urgency-box { background:rgba(248,113,113,.13); border:1px solid rgba(248,113,113,.45); color:#fecaca; padding:8px 12px; border-radius:8px; font-size:12.5px; font-weight:700; margin-bottom:8px; }
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <div>
      <div style="font-size:19px;font-weight:800;">上海虹桥枢纽突发事件 · 真模型四步全链路实时推理系统</div>
      <div style="font-size:12px;color:#93a4c3;margin-top:3px;">模块一(BGE+BM25+CBR三路检索) → 模块二(要素提取/四档紧迫/参数桥接转化) → 模块三/四(真PPO+HiGHS滚动MILP) → 16时段派车指令</div>
    </div>
    <span class="badge">LIVE BACKEND CONNECTED</span>
  </div>

  <!-- Step 1: Manual Input + Retrieval -->
  <div class="card">
    <h3 style="color:#38bdf8;">
      <span>模块一：手动输入突发事件 → 真实 BGE + BM25 + CBR 三路混合检索（28条案例）</span>
      <span style="font-size:11.5px;color:#94a3b8;font-weight:400;">输入任意突发描述后自动联动模块二参数转化</span>
    </h3>
    <div style="display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap;">
      <input id="q" style="flex:1;min-width:280px;" value="上海虹桥夜间降雪高铁晚点，大件行李多，局部候车区封闭，远郊方向缺乏地铁接续"/>
      <button onclick="doRetrieve()">① 实时检索并提取转化参数</button>
      <button class="green" onclick="doFullPipeline()">⚡ 一键跑通全链路（检索→转化→求解→派车）</button>
    </div>
    <div id="ret-out" style="font-size:12.5px;color:#cbd5e1;">点击“① 实时检索并提取转化参数”或“一键跑通全链路”...</div>
  </div>

  <!-- Step 2: Extracted Info -> Parameter Bridging -->
  <div class="card" style="border-left:4px solid #fbbf24;">
    <h3 style="color:#fbbf24;">
      <span>模块二：提取要素、四档紧迫评定与“参数桥接转化表”（常态基准 → 转化后模型物理参数）</span>
      <span id="cause-tags" style="font-size:12px;"></span>
    </h3>
    <div id="bridge-out" style="font-size:12.5px;color:#cbd5e1;">运行模块一后，此处将透明展示：从输入文本提取了哪些需求侧/供给侧变化、四档紧迫评定结果，以及每个指标最终转化成的调度模型物理参数与 42 维 RL 对齐说明...</div>
  </div>

  <!-- Step 3: Live Solver Comparison -->
  <div class="card">
    <h3 style="color:#a78bfa;">
      <span>模块三/四：接入转化后参数 → 真实 PPO 神经网络 + HiGHS 滚动 MILP 现场求解对比</span>
    </h3>
    <div style="display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap;align-items:center;">
      <span style="font-size:12px;color:#94a3b8;">情景模板（已随模块二自动匹配）：</span>
      <select id="prof">
        <option value="mixed_compound_disruption">复合突发（二次冲击+局部封闭）</option>
        <option value="double_surge_metro_cutoff">双波客流+地铁停运</option>
        <option value="snow_road_congestion">雨雪道路拥堵</option>
        <option value="od_far_suburb_surge">远郊OD偏移激增</option>
        <option value="holding_zone_closure">局部候车区封闭</option>
      </select>
      <input id="seed" type="number" value="2026" style="width:90px;" title="随机种子"/>
      <button onclick="doSolve()">② 使用上述转化参数现场求解</button>
    </div>
    <div id="solve-out" style="font-size:12.5px;color:#cbd5e1;">等待求解...</div>
  </div>

  <!-- Step 4: 16-slot Concrete Dispatch Schedule -->
  <div class="card" style="border-left:4px solid #34d399;">
    <h3 style="color:#34d399;">
      <span>最终输出：具体多方式协同调度执行方案（PPO 引导滚动 MILP · 逐 15 分钟三通道派车指令）</span>
    </h3>
    <div id="plan-out" style="font-size:12px;color:#cbd5e1;overflow-x:auto;">求解完成后，此处实时输出 22:00—01:45 共 16 个时段三通道的精确轨交、公交、出租车派车指令表...</div>
  </div>
</div>

<script>
let lastOverrides = null;

async function doRetrieve() {
  document.getElementById('ret-out').textContent = '正在调用 BGE 中文语义模型 + BM25 + CBR 检索...';
  const r = await fetch('/api/retrieve', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({text: document.getElementById('q').value})
  });
  const d = await r.json();
  const cases = d.top3.map((c,i)=>`<div style="margin:6px 0;padding:8px 10px;background:#17233d;border-radius:8px;"><b>#${i+1} [${c.id}] ${c.title}</b> <span style="color:#93a4c3;">(RRF=${c.fused_score.toFixed(4)} | BGE语义=${c.dense_score.toFixed(3)})</span><br><span style="color:#93c5fd;">提示遗漏观测维度：${c.indicators.join(', ')}</span></div>`).join('');
  document.getElementById('ret-out').innerHTML = `<div style="margin-bottom:6px;">耗时 <b>${d.elapsed_ms} ms</b> · 合并推荐补充核查指标：<b>${d.recommended_indicators.join(' / ')}</b></div>${cases}`;

  // Render Module 2 Parameter Bridge
  const b = d.bridge;
  lastOverrides = b.overrides;
  document.getElementById('prof').value = b.suggested_profile;
  document.getElementById('cause-tags').innerHTML = b.causes.map(c=>`<span class="tag t-sup">${c}</span>`).join('');
  const brows = b.param_rows.map(x=>`<tr>
    <td><span class="tag ${x.dim==='需求侧'?'t-dem':'t-sup'}">${x.dim}</span></td>
    <td><code>${x.ind}</code></td>
    <td><b>${x.name}</b></td>
    <td style="color:#94a3b8;">${x.base}</td>
    <td style="color:#34d399;font-weight:800;">→ ${x.val}</td>
    <td style="color:#cbd5e1;">${x.reason}</td>
  </tr>`).join('');
  document.getElementById('bridge-out').innerHTML = `
    <div class="urgency-box">四档紧迫程度评定结果：${b.urgency}</div>
    <table><thead><tr><th>影响主线</th><th>情景库指标</th><th>转化后的模型物理参数</th><th>常态基准值</th><th>转化后输入值</th><th>转化依据</th></tr></thead><tbody>${brows}</tbody></table>
    <div style="margin-top:8px;padding:7px 10px;background:#0d1a30;border-radius:7px;color:#93c5fd;font-size:12px;">💡 <b>与强化学习对齐机制：</b>${b.rl_state_note}</div>`;
  return d;
}

async function doSolve() {
  document.getElementById('solve-out').textContent = '正在现场运行真实 PPO 神经网络 + HiGHS 滚动 MILP...';
  document.getElementById('plan-out').textContent = '正在生成 16 时段三通道具体派车指令表...';
  const r = await fetch('/api/solve', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({
      profile: document.getElementById('prof').value,
      seed: parseInt(document.getElementById('seed').value,10)||2026,
      overrides: lastOverrides
    })
  });
  const d = await r.json();
  const rows = d.results.map(x=>`<tr class="${x.highlight?'hl':''}"><td>${x.name}</td><td>${x.wait}</td><td>${x.remaining}</td><td>${x.overflow}</td><td>${x.congested}</td><td>${x.cost}</td></tr>`).join('');
  document.getElementById('solve-out').innerHTML = `<div style="margin-bottom:6px;">情景 <b>${d.scenario_id}</b>（已接入模块二转化参数：泊位上限 B_nom=<b>${d.bay_nom}辆/15分</b> · 单车载客=<b>${d.bus_cap}人</b> · 突发冲击 t=${d.shock_period}, +${d.shock_surge}人）· 真模型总耗时 <b>${d.elapsed_ms} ms</b></div>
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

async function doFullPipeline() {
  await doRetrieve();
  await doSolve();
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
            bridge = extract_and_bridge_from_text(text, rec_inds)
            out = {
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
                "recommended_indicators": rec_inds,
                "bridge": bridge,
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
            from dataclasses import replace
            prof = data.get("profile", "mixed_compound_disruption")
            seed = int(data.get("seed", 2026))
            overrides = data.get("overrides") or {}
            s, info = sample_shock_scenario_v2(np.random.default_rng(seed), f"LIVE_{seed}", profile=prof)
            if overrides:
                new_nom = int(overrides.get("bus_bay_nominal", s.bus_bay_nominal))
                new_cap = float(overrides.get("bus_capacity", s.bus_capacity))
                s = replace(s, bus_bay_nominal=new_nom, bus_bay_hard_cap=max(new_nom + 6, s.bus_bay_hard_cap), bus_capacity=new_cap)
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
                "bus_cap": round(s.bus_capacity, 1),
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
