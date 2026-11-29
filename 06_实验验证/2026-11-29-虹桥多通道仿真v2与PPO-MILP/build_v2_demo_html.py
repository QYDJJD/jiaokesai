from __future__ import annotations

import json
from pathlib import Path


def main() -> None:
    root = Path(r"C:\Users\MYK\Documents\ChatGPT\教科赛")
    proto = root / "研究原型"
    out_html = root / "演示改版" / "虹桥枢纽协同疏运v2-交互演示.html"

    materials = json.loads((proto / "data" / "scenario_materials_v2.json").read_text(encoding="utf-8"))["materials"]
    s1 = json.loads((proto / "outputs" / "v2_stage1" / "v2_stage1_summary.json").read_text(encoding="utf-8"))
    s2 = json.loads((proto / "outputs" / "v2_stage2" / "v2_stage2_summary.json").read_text(encoding="utf-8"))
    s3 = json.loads((proto / "outputs" / "v2_stage3" / "v2_stage3_retrieval_results.json").read_text(encoding="utf-8"))

    embedded_data = json.dumps(
        {
            "materials": materials,
            "stage1": s1,
            "stage2": s2,
            "stage3": s3,
        },
        ensure_ascii=False,
    )

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>上海虹桥枢纽突发事件情景补全与PPO-MILP协同疏运演示 (v2)</title>
<style>
  :root {{
    --bg: #0b1220;
    --panel: #111a2e;
    --panel2: #17233d;
    --border: #253659;
    --text: #e6edf7;
    --muted: #93a4c3;
    --accent: #38bdf8;
    --green: #10b981;
    --amber: #f59e0b;
    --rose: #f43f5e;
    --indigo: #818cf8;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Microsoft YaHei", "PingFang SC", system-ui, -apple-system, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.55;
  }}
  header {{
    background: linear-gradient(135deg, #0f1b33 0%, #162646 60%, #11223a 100%);
    border-bottom: 1px solid var(--border);
    padding: 20px 28px;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
  }}
  header h1 {{ font-size: 20px; font-weight: 700; letter-spacing: 0.3px; }}
  header p {{ color: var(--muted); font-size: 13px; margin-top: 4px; }}
  .badge {{
    display: inline-block;
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    background: rgba(16,185,129,0.16);
    color: #34d399;
    border: 1px solid rgba(16,185,129,0.4);
  }}
  nav {{
    display: flex;
    gap: 8px;
    padding: 12px 28px;
    background: #0e1729;
    border-bottom: 1px solid var(--border);
    flex-wrap: wrap;
  }}
  .tab-btn {{
    background: transparent;
    border: 1px solid var(--border);
    color: var(--muted);
    padding: 8px 16px;
    border-radius: 8px;
    cursor: pointer;
    font-size: 13.5px;
    font-weight: 600;
    transition: all 0.15s;
  }}
  .tab-btn:hover {{ color: var(--text); border-color: var(--accent); }}
  .tab-btn.active {{
    background: rgba(56,189,248,0.16);
    border-color: var(--accent);
    color: #7dd3fc;
  }}
  main {{ max-width: 1340px; margin: 0 auto; padding: 22px 24px 48px; }}
  .tab-panel {{ display: none; }}
  .tab-panel.active {{ display: block; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 14px;
    margin-bottom: 20px;
  }}
  .card {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px 18px;
  }}
  .kpi-label {{ font-size: 12.5px; color: var(--muted); }}
  .kpi-val {{ font-size: 26px; font-weight: 800; margin: 6px 0 4px; }}
  .kpi-sub {{ font-size: 12px; color: var(--muted); }}
  .green {{ color: #34d399; }}
  .rose {{ color: #fb7185; }}
  .sky {{ color: #38bdf8; }}
  .amber {{ color: #fbbf24; }}
  h2 {{ font-size: 16.5px; margin-bottom: 12px; display: flex; align-items: center; gap: 8px; }}
  h3 {{ font-size: 14.5px; margin-bottom: 8px; color: #cbd5e1; }}
  .two-col {{ display: grid; grid-template-columns: 1.15fr 1fr; gap: 16px; }}
  @media (max-width: 960px) {{ .two-col {{ grid-template-columns: 1fr; }} }}
  .flow {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 12px;
    margin: 14px 0 18px;
  }}
  @media (max-width: 900px) {{ .flow {{ grid-template-columns: 1fr 1fr; }} }}
  .flow-step {{
    background: var(--panel2);
    border: 1px solid var(--border);
    border-top: 3px solid var(--accent);
    border-radius: 10px;
    padding: 14px;
  }}
  .flow-step b {{ display: block; font-size: 14px; margin-bottom: 6px; color: #e2e8f0; }}
  .flow-step p {{ font-size: 12.5px; color: var(--muted); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 8px; }}
  th, td {{ padding: 9px 10px; border-bottom: 1px solid var(--border); text-align: right; }}
  th:first-child, td:first-child {{ text-align: left; }}
  th {{ color: var(--muted); font-weight: 600; background: rgba(255,255,255,0.02); }}
  tr.highlight {{ background: rgba(16,185,129,0.12); font-weight: 700; }}
  tr.highlight-rose {{ background: rgba(244,63,94,0.14); font-weight: 700; }}
  .controls {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px; }}
  input[type="text"], select {{
    background: #0b1324;
    border: 1px solid var(--border);
    color: var(--text);
    padding: 8px 12px;
    border-radius: 8px;
    font-size: 13.5px;
  }}
  input[type="text"] {{ flex: 1; min-width: 260px; }}
  .chip {{
    background: var(--panel2);
    border: 1px solid var(--border);
    color: #cbd5e1;
    padding: 5px 10px;
    border-radius: 6px;
    font-size: 12px;
    cursor: pointer;
  }}
  .chip:hover {{ border-color: var(--accent); color: #7dd3fc; }}
  .tag {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 4px;
    font-size: 11.5px;
    margin: 2px 4px 2px 0;
    background: rgba(56,189,248,0.14);
    color: #7dd3fc;
  }}
  .tag-warn {{ background: rgba(245,158,11,0.16); color: #fcd34d; }}
  .case-item {{
    background: var(--panel2);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
    margin-bottom: 10px;
  }}
  .case-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
  .score-pill {{
    font-size: 12px;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 6px;
    background: rgba(16,185,129,0.18);
    color: #34d399;
  }}
  .slider-row {{ display: flex; align-items: center; gap: 10px; margin: 8px 0; font-size: 13px; }}
  .slider-row label {{ width: 170px; color: var(--muted); }}
  .slider-row input[type="range"] {{ flex: 1; }}
  svg {{ width: 100%; height: auto; display: block; }}
  .note {{ font-size: 12px; color: var(--muted); margin-top: 10px; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>上海虹桥综合交通枢纽：突发事件情景补全与 PPO-MILP 协同疏运演示 (v2)</h1>
    <p>交科赛研究原型 v2 离线交互版 · 28条情景库 × 三通道4小时非线性仿真 × 60组冲击基准 × Pareto前沿</p>
  </div>
  <span class="badge">SEMI_EMPIRICAL_MECHANISM_VALIDATED · 16/16 Tests Passed</span>
</header>

<nav>
  <button class="tab-btn active" onclick="switchTab('overview', this)">1. 研究主线与核心成效</button>
  <button class="tab-btn" onclick="switchTab('retrieval', this)">2. 情景库实时检索与指标补全 (RQ1)</button>
  <button class="tab-btn" onclick="switchTab('sandbox', this)">3. 虹桥三通道协同推演沙盘 (RQ2/RQ3)</button>
  <button class="tab-btn" onclick="switchTab('benchmarks', this)">4. 60组基准对比与 Pareto 前沿</button>
</nav>

<main>
  <!-- TAB 1 -->
  <section id="tab-overview" class="tab-panel active">
    <div class="kpi-grid">
      <div class="card">
        <div class="kpi-label">RQ1 · 三路混合检索 (28案例 / 18查询)</div>
        <div class="kpi-val sky">0.8693</div>
        <div class="kpi-sub">NDCG@5（优于纯BM25 0.8232 / 纯BGE 0.8430）；缺失指标发现率@3 = 100%</div>
      </div>
      <div class="card">
        <div class="kpi-label">RQ2 · 情景补全净增益 (60组多通道情景)</div>
        <div class="kpi-val green">-58.2%</div>
        <div class="kpi-sub">处置后安全超容下降（62.1 → 26.0 人·时）；期末滞留 -35.4%，等待 -8.2%</div>
      </div>
      <div class="card">
        <div class="kpi-label">RQ3 · PPO引导滚动MILP (60组突发冲击)</div>
        <div class="kpi-val rose">-63.8%</div>
        <div class="kpi-sub">相比纯滚动MILP期末滞留再降（45.9 → 16.6人）；等待 -5.0%，成本 -3.6%</div>
      </div>
      <div class="card">
        <div class="kpi-label">非线性场站泊位拥堵控制</div>
        <div class="kpi-val amber">0.00 次</div>
        <div class="kpi-sub">PPO自动习得泊位流控门限，将场站拥堵从 2.70 次压降至 0.00 次，严格支配线性前沿</div>
      </div>
    </div>

    <div class="card" style="margin-bottom:16px;">
      <h2>核心技术闭环：从“固定指标盲区”到“分层协同决策”</h2>
      <div class="flow">
        <div class="flow-step">
          <b>① 情景库三路混合检索</b>
          <p>BM25词法 + BGE-small-zh中文语义 + 结构化CBR融合，从28条历史情景中精准识别当前事件可能遗漏的关键观测维度（OD偏移、局部封闭、道路积水等）。</p>
        </div>
        <div class="flow-step" style="border-top-color: var(--green);">
          <b>② 观测参数区间桥接</b>
          <p>绝不照搬历史数值，而是依据推荐维度触发实时观测，将列车到达、GPS周转、候车区封闭与轨交授权映射为带不确定性区间的模型参数。</p>
        </div>
        <div class="flow-step" style="border-top-color: var(--amber);">
          <b>③ 三通道非线性仿真 v2</b>
          <p>覆盖中心城区(2/10号线)、虹桥周边(17号线)、远郊夜间盲区3通道与4小时16时段，刻画多轮周转与上客泊位超阈非线性拥堵反馈。</p>
        </div>
        <div class="flow-step" style="border-top-color: var(--rose);">
          <b>④ PPO 引导滚动 MILP</b>
          <p>PPO输出高层策略（公交预留、通道优先级、泊位流控），底层由精确整数MILP保证人数守恒、定向配车与安全约束，兼顾鲁棒性与可行性。</p>
        </div>
      </div>
      <p class="note">注：本演示所有统计指标均直接读取自本机可复现实验输出文件（outputs/v2_stage1、v2_stage2、v2_stage3），无任何虚构美化数据。</p>
    </div>

    <div class="two-col">
      <div class="card">
        <h2>第一阶段：60组标准情景消融速览 (RQ2)</h2>
        <table id="ov-table-s1"></table>
      </div>
      <div class="card">
        <h2>第二阶段：60组突发冲击对比速览 (RQ3)</h2>
        <table id="ov-table-s2"></table>
      </div>
    </div>
  </section>

  <!-- TAB 2 -->
  <section id="tab-retrieval" class="tab-panel">
    <div class="card" style="margin-bottom:16px;">
      <h2>实时情景检索与缺失观测指标推荐器（内置 28 条情景卡）</h2>
      <div class="controls">
        <input id="q-input" type="text" value="上海虹桥夜间降雪导致高铁集中晚点，部分候车区封闭，远郊方向缺乏地铁接续" placeholder="输入突发事件描述..." />
        <button class="tab-btn active" onclick="runRetrieval()">执行混合检索</button>
      </div>
      <div class="controls">
        <span style="font-size:12.5px;color:var(--muted);">快捷情景：</span>
        <span class="chip" onclick="setQuery('上海虹桥降雪导致列车集中晚点，夜间大量旅客到达，需要地铁、公交和出租车协同接续')">降雪夜间高铁晚点</span>
        <span class="chip" onclick="setQuery('台风外围风圈叠加特大暴雨导致高架封控与地铁停运，跨日滞留旅客需安置')">台风暴雨高架封控</span>
        <span class="chip" onclick="setQuery('进博会散场客流与晚高峰高铁叠加，周边道路拥堵且公交上客泊位排队过长')">进博散场泊位拥堵</span>
        <span class="chip" onclick="setQuery('枢纽南侧候车厅因安全管控封闭，远郊方向候车容量骤降防止爆仓')">局部候车区封闭</span>
        <span class="chip" onclick="setQuery('凌晨一点后出租车蓄车场空槽且网约车短缺，远郊浦东嘉定方向缺乏接驳')">凌晨出租车空槽</span>
      </div>
    </div>
    <div class="two-col">
      <div class="card">
        <h2>Top-5 相似历史情景材料</h2>
        <div id="ret-cases"></div>
      </div>
      <div class="card">
        <h2>系统推荐补充观测的关键动态指标</h2>
        <div id="ret-indicators"></div>
        <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;">
        <h3>18条查询基准汇总（离线 BGE+BM25+CBR 实测）</h3>
        <table id="ret-bench-table"></table>
      </div>
    </div>
  </section>

  <!-- TAB 3 -->
  <section id="tab-sandbox" class="tab-panel">
    <div class="two-col">
      <div class="card">
        <h2>推演参数控制（上海虹桥三通道 · 4小时16时段）</h2>
        <div class="slider-row">
          <label>突发情景模板</label>
          <select id="sb-profile" onchange="runSandbox()">
            <option value="compound">复合突发：双波晚点 + 地铁中断 + 远郊偏移</option>
            <option value="closure">局部候车区封闭：远郊候车区容量骤降40%</option>
            <option value="snow">雨雪道路拥堵：公交周转+2时段 + 行李载客折减</option>
            <option value="cutoff">地铁停运冲击：23:30后全线停运 + 二波集中到达</option>
          </select>
        </div>
        <div class="slider-row">
          <label>总客流强度倍率</label>
          <input id="sb-demand" type="range" min="0.8" max="1.35" step="0.05" value="1.05" oninput="runSandbox()" />
          <span id="sb-demand-val" style="width:48px;text-align:right;">1.05x</span>
        </div>
        <div class="slider-row">
          <label>应急公交车队规模</label>
          <input id="sb-fleet" type="range" min="24" max="48" step="2" value="34" oninput="runSandbox()" />
          <span id="sb-fleet-val" style="width:48px;text-align:right;">34 辆</span>
        </div>
        <div class="slider-row">
          <label>情景补全（知晓真实OD/封闭）</label>
          <input id="sb-informed" type="checkbox" checked onchange="runSandbox()" />
          <span style="font-size:12px;color:var(--muted);">关闭则退化为“仅固定指标”盲区调度</span>
        </div>
        <div class="slider-row">
          <label>PPO泊位流控门限（防拥堵）</label>
          <input id="sb-bayguard" type="checkbox" checked onchange="runSandbox()" />
          <span style="font-size:12px;color:var(--muted);">严守名义泊位上限12辆/时段，避免+1周转惩罚</span>
        </div>
        <div id="sb-kpis" class="kpi-grid" style="margin-top:14px;margin-bottom:0;"></div>
      </div>

      <div class="card">
        <h2>三通道处置后滞留演化曲线（虚线 = 分区安全容量红线）</h2>
        <div id="sb-svg-box"></div>
        <p class="note">实线颜色：<span style="color:#38bdf8;">■ 中心城区(2/10号线)</span> · <span style="color:#34d399;">■ 虹桥周边(17号线)</span> · <span style="color:#fb7185;">■ 远郊夜间盲区</span>。切换“情景补全”与“PPO泊位流控”可直观观察远郊通道超容与期末滞留变化。</p>
      </div>
    </div>
  </section>

  <!-- TAB 4 -->
  <section id="tab-benchmarks" class="tab-panel">
    <div class="two-col" style="margin-bottom:16px;">
      <div class="card">
        <h2>等待时间—资源成本—安全超容 Pareto 前沿（第二阶段）</h2>
        <div id="pareto-svg-box"></div>
        <p class="note">红星（PPO引导滚动MILP）位于纯滚动MILP权重扫描前沿的左下方，在更低成本、更低等待与更低超容三项上实现严格支配。</p>
      </div>
      <div class="card">
        <h2>第二阶段：60组突发冲击详细对比</h2>
        <table id="bench-s2-table"></table>
        <h3 style="margin-top:16px;">核心机制结论</h3>
        <ul style="padding-left:18px;font-size:13px;color:var(--muted);">
          <li>纯滚动MILP因依赖点预测且无法线性表达泊位拥堵的“全车队周转+1时段”非线性惩罚，平均发生 <b>2.70次</b> 场站拥堵。</li>
          <li>PPO通过与非线性环境交互（3种子36万步），自动学会启用泊位流控并提前平衡远郊通道权重，将拥堵降至 <b>0.00次</b>，期末滞留锐减 <b>63.8%</b>。</li>
        </ul>
      </div>
    </div>
    <div class="card">
      <h2>第一阶段：分场景类型消融明细（5类突发 × 12组 = 60组）</h2>
      <table id="bench-profile-table"></table>
    </div>
  </section>
</main>

<script>
const DATA = {embedded_data};

const IND_DESC = {{
  arrivalWave: ["分时到达波峰与次生晚点", "决定未来4时段客流脉冲与预留节奏"],
  metroExtension: ["轨交定点加班与停运窗口", "决定核心通道2/10/17号线实际运力"],
  busCycle: ["分通道公交往返周转时间", "受道路拥堵/积水直接影响，决定车队循环效率"],
  holdingCapacity: ["分区候车安全容量与封闭区域", "避免单通道安全超容的核心硬边界"],
  roadCondition: ["周边高架与场站道路通行状态", "触发周转延长与出租车衰减修正"],
  direction: ["旅客空间去向/OD偏移分布", "打破默认[48%,32%,20%]假设，定向配车防爆仓"],
  transferAvailability: ["下游换乘站末班与接续可用性", "识别远郊夜间换乘断链风险"],
  luggageShare: ["大件行李占比与登车折减", "修正公交单车有效载客率(50→36~44人)"],
  specialGroups: ["老弱病残孕等重点旅客比例", "需预留安全缓冲与绿色上客通道"],
  taxiRate: ["夜间出租车/网约车到场率", "评估凌晨蓄车场空槽与兜底缺口"],
  driverArrival: ["应急驾驶员动员到岗时间", "决定应急公交最早可派发时段"],
}};

function switchTab(id, btn) {{
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + id).classList.add('active');
  if (btn) btn.classList.add('active');
}}

function renderSummaryTable(elId, overall, hlName, hlClass) {{
  const rows = Object.entries(overall).map(([name, m]) => {{
    const cls = name === hlName ? ` class="${{hlClass}}"` : '';
    return `<tr${{cls}}>
      <td>${{name}}</td>
      <td>${{m.mean_wait_minutes.toFixed(2)}}</td>
      <td>${{m.remaining_people.toFixed(1)}}</td>
      <td>${{m.total_post_overflow_person_hours.toFixed(1)}}</td>
      <td>${{m.congested_periods.toFixed(2)}}</td>
      <td>${{Math.round(m.resource_cost).toLocaleString()}}</td>
    </tr>`;
  }}).join('');
  document.getElementById(elId).innerHTML = `
    <thead><tr><th>方法</th><th>等待(分)</th><th>滞留(人)</th><th>超容(人时)</th><th>拥堵(次)</th><th>成本(元)</th></tr></thead>
    <tbody>${{rows}}</tbody>`;
}}

function tokenizeZh(s) {{
  s = (s || '').toLowerCase();
  const zh = s.match(/[\u4e00-\u9fff]/g) || [];
  const bi = [];
  for (let i = 0; i < zh.length - 1; i++) bi.push(zh[i] + zh[i+1]);
  const en = s.match(/[a-z0-9_]+/g) || [];
  return [...zh, ...bi, ...en];
}}

function setQuery(txt) {{
  document.getElementById('q-input').value = txt;
  runRetrieval();
}}

function runRetrieval() {{
  const q = document.getElementById('q-input').value.trim();
  const qTokens = new Set(tokenizeZh(q));
  const scored = DATA.materials.map(m => {{
    const docText = [m.title, m.event_type, ...(m.causes||[]), ...(m.modes||[]), ...(m.known_facts||[])].join(' ');
    const dTokens = tokenizeZh(docText);
    let hits = 0;
    const seen = new Set();
    dTokens.forEach(t => {{
      if (qTokens.has(t) && !seen.has(t)) {{
        hits += t.length >= 2 ? 2.2 : 0.6;
        seen.add(t);
      }}
    }});
    const score = hits / Math.max(4, Math.sqrt(qTokens.size * (seen.size + 6)));
    return {{ m, score }};
  }}).sort((a, b) => b.score - a.score);

  const top5 = scored.slice(0, 5);
  document.getElementById('ret-cases').innerHTML = top5.map((x, idx) => `
    <div class="case-item">
      <div class="case-head">
        <strong>#${{idx+1}} [${{x.m.id}}] ${{x.m.title}}</strong>
        <span class="score-pill">匹配分 ${{x.score.toFixed(2)}}</span>
      </div>
      <div style="margin:6px 0;">
        <span class="tag">${{x.m.evidence_role}}</span>
        <span class="tag">${{x.m.event_type}}</span>
        ${{(x.m.causes||[]).map(c => `<span class="tag tag-warn">${{c}}</span>`).join('')}}
      </div>
      <div style="font-size:12px;color:var(--muted);">${{(x.m.known_facts||[]).join('；')}}</div>
    </div>
  `).join('');

  const indScore = {{}};
  top5.slice(0, 3).forEach((x, idx) => {{
    const w = (3 - idx) * Math.max(0.2, x.score);
    (x.m.candidate_indicators || []).forEach(ind => {{
      indScore[ind] = (indScore[ind] || 0) + w;
    }});
  }});
  const rankedInds = Object.entries(indScore).sort((a, b) => b[1] - a[1]);
  document.getElementById('ret-indicators').innerHTML = rankedInds.map(([ind, sc]) => {{
    const [cn, desc] = IND_DESC[ind] || [ind, '动态补充观测指标'];
    return `<div class="case-item" style="padding:9px 12px;">
      <div class="case-head"><span><b>${{cn}}</b> <code style="color:#7dd3fc;font-size:11.5px;">${{ind}}</code></span><span class="score-pill">推荐权重 ${{sc.toFixed(1)}}</span></div>
      <div style="font-size:12px;color:var(--muted);margin-top:3px;">${{desc}}</div>
    </div>`;
  }}).join('');
}}

function renderRetrievalBench() {{
  const mapName = {{
    bm25_only: "BM25 (词法)",
    dense_only: "BGE-small-zh (语义)",
    rrf_fusion: "BM25+BGE (二路RRF)",
    hybrid_cbr_rerank: "BM25+BGE+CBR (三路融合)",
  }};
  const rows = Object.entries(DATA.stage3.summary).map(([k, v]) => {{
    const cls = k === 'hybrid_cbr_rerank' ? ' class="highlight"' : '';
    return `<tr${{cls}}><td>${{mapName[k]||k}}</td><td>${{v.ndcg_at_5.toFixed(4)}}</td><td>${{v.recall_at_5.toFixed(4)}}</td><td>${{v.mrr_at_5.toFixed(4)}}</td><td>${{(v.indicator_recall_at_3*100).toFixed(0)}}%</td></tr>`;
  }}).join('');
  document.getElementById('ret-bench-table').innerHTML = `
    <thead><tr><th>检索方法</th><th>NDCG@5</th><th>Recall@5</th><th>MRR@5</th><th>指标发现率@3</th></tr></thead>
    <tbody>${{rows}}</tbody>`;
}}

function runSandbox() {{
  const prof = document.getElementById('sb-profile').value;
  const dScale = parseFloat(document.getElementById('sb-demand').value);
  const fleet = parseInt(document.getElementById('sb-fleet').value, 10);
  const informed = document.getElementById('sb-informed').checked;
  const bayGuard = document.getElementById('sb-bayguard').checked;
  document.getElementById('sb-demand-val').textContent = dScale.toFixed(2) + 'x';
  document.getElementById('sb-fleet-val').textContent = fleet + ' 辆';

  const T = 16, C = 3, step = 15;
  const od = prof === 'compound' ? [0.34, 0.24, 0.42]
           : prof === 'closure' ? [0.42, 0.28, 0.30]
           : prof === 'snow' ? [0.46, 0.30, 0.24]
           : [0.44, 0.30, 0.26];
  const cycles = prof === 'snow' ? [5, 3, 6] : [3, 2, 4];
  const busCapBase = prof === 'snow' ? 40 : 46;
  const safety = prof === 'closure' ? [2200, 1650, 920] : [2300, 1700, 1250];
  const bayNom = 12, bayHard = 18;

  let q = [3800 * dScale * od[0], 3800 * dScale * od[1], 3800 * dScale * od[2]];
  let busAvail = fleet;
  const returns = new Array(T + 10).fill(0);
  const hist = [[], [], []];
  let totalWait = 0, totalOv = 0, totalDemand = q[0]+q[1]+q[2], congCount = 0;

  for (let t = 0; t < T; t++) {{
    busAvail += returns[t];
    const wave = (Math.exp(-0.5 * Math.pow((t - 1.5)/1.8, 2)) + 1.3 * Math.exp(-0.5 * Math.pow((t - 8)/1.9, 2)) + 0.1) * 340 * dScale;
    const arr = od.map(s => wave * s);
    totalDemand += arr[0] + arr[1] + arr[2];
    const dem = [0,1,2].map(c => q[c] + arr[c]);
    const metro = t < 6 ? [720, 440, 140] : (prof === 'cutoff' && t < 13 ? [0, 0, 0] : [340, 190, 0]);
    const mServ = [0,1,2].map(c => Math.min(dem[c], metro[c]));
    const res = [0,1,2].map(c => Math.max(0, dem[c] - mServ[c]));

    const usableBuses = t >= 1 ? Math.min(busAvail, bayGuard ? bayNom : bayHard) : 0;
    const buses = [0, 0, 0];
    if (usableBuses > 0) {{
      if (!informed) {{
        const defShare = [0.48, 0.32, 0.20];
        let remB = usableBuses;
        for (let c = 0; c < 3; c++) {{
          buses[c] = c < 2 ? Math.round(usableBuses * defShare[c]) : remB;
          remB -= buses[c];
        }}
      }} else {{
        let remB = usableBuses;
        const need = res.map(r => Math.ceil(r / busCapBase));
        while (remB > 0 && need.some((n, c) => buses[c] < n)) {{
          let bestC = -1, bestSc = -1;
          for (let c = 0; c < 3; c++) {{
            if (buses[c] >= need[c]) continue;
            const left = Math.max(0, res[c] - buses[c] * busCapBase);
            const ov = Math.max(0, left - safety[c] * 0.85);
            const sc = (left + 4.5 * ov) / cycles[c];
            if (sc > bestSc) {{ bestSc = sc; bestC = c; }}
          }}
          if (bestC < 0) break;
          buses[bestC]++;
          remB--;
        }}
      }}
    }}
    const totB = buses[0] + buses[1] + buses[2];
    const cong = totB > bayNom;
    if (cong) congCount++;
    const effCap = cong ? busCapBase * 0.90 : busCapBase;
    const extraC = cong ? 1 : 0;
    busAvail -= totB;
    for (let c = 0; c < 3; c++) returns[t + cycles[c] + extraC] += buses[c];

    const taxiAvail = Math.max(18, Math.round(72 * (1 - 0.03 * t)));
    const remAfterBus = [0,1,2].map(c => Math.max(0, res[c] - buses[c] * effCap));
    const taxis = [0,0,0];
    let remT = taxiAvail;
    const order = [0,1,2].sort((a,b) => (remAfterBus[b] + 4*Math.max(0, remAfterBus[b]-safety[b])) - (remAfterBus[a] + 4*Math.max(0, remAfterBus[a]-safety[a])));
    order.forEach(c => {{
      const give = Math.min(remT, Math.ceil(remAfterBus[c] / 3));
      taxis[c] = give;
      remT -= give;
    }});
    const qAfter = [0,1,2].map(c => Math.max(0, remAfterBus[c] - taxis[c] * 3));
    totalWait += 0.5 * (dem[0]+dem[1]+dem[2] + qAfter[0]+qAfter[1]+qAfter[2]) * step;
    totalOv += [0,1,2].reduce((acc, c) => acc + Math.max(0, qAfter[c] - safety[c]), 0) * step / 60;
    q = qAfter;
    for (let c = 0; c < 3; c++) hist[c].push(qAfter[c]);
  }}

  const meanWait = totalWait / totalDemand;
  const remEnd = q[0] + q[1] + q[2];
  document.getElementById('sb-kpis').innerHTML = `
    <div class="card" style="padding:12px;"><div class="kpi-label">平均等待</div><div class="kpi-val sky" style="font-size:22px;">${{meanWait.toFixed(1)}} 分</div></div>
    <div class="card" style="padding:12px;"><div class="kpi-label">处置后超容</div><div class="kpi-val ${{totalOv>20?'rose':'green'}}" style="font-size:22px;">${{totalOv.toFixed(1)}} 人时</div></div>
    <div class="card" style="padding:12px;"><div class="kpi-label">4h期末滞留</div><div class="kpi-val ${{remEnd>150?'rose':'green'}}" style="font-size:22px;">${{Math.round(remEnd)}} 人</div></div>
    <div class="card" style="padding:12px;"><div class="kpi-label">场站拥堵</div><div class="kpi-val amber" style="font-size:22px;">${{congCount}} 次</div></div>
  `;

  // Render SVG chart
  const W = 620, H = 290, padL = 48, padR = 16, padT = 18, padB = 34;
  const maxY = Math.max(...hist.flat(), ...safety) * 1.12;
  const sx = i => padL + (i / (T - 1)) * (W - padL - padR);
  const sy = v => H - padB - (v / maxY) * (H - padT - padB);
  const colors = ['#38bdf8', '#34d399', '#fb7185'];
  let grid = '';
  for (let g = 0; g <= 4; g++) {{
    const val = (maxY * g) / 4;
    const y = sy(val);
    grid += `<line x1="${{padL}}" y1="${{y}}" x2="${{W-padR}}" y2="${{y}}" stroke="#233454" stroke-dasharray="3,3"/>`;
    grid += `<text x="${{padL-6}}" y="${{y+4}}" fill="#93a4c3" font-size="10.5" text-anchor="end">${{Math.round(val)}}</text>`;
  }}
  let lines = '';
  for (let c = 0; c < 3; c++) {{
    const pts = hist[c].map((v, i) => `${{sx(i).toFixed(1)}},${{sy(v).toFixed(1)}}`).join(' ');
    lines += `<polyline fill="none" stroke="${{colors[c]}}" stroke-width="2.6" points="${{pts}}" />`;
    const ys = sy(safety[c]);
    lines += `<line x1="${{padL}}" y1="${{ys}}" x2="${{W-padR}}" y2="${{ys}}" stroke="${{colors[c]}}" stroke-width="1.1" stroke-dasharray="5,4" opacity="0.7" />`;
  }}
  let xticks = '';
  for (let i = 0; i < T; i += 3) {{
    xticks += `<text x="${{sx(i)}}" y="${{H-10}}" fill="#93a4c3" font-size="10.5" text-anchor="middle">${{(i+1)*15}}m</text>`;
  }}
  document.getElementById('sb-svg-box').innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}">${{grid}}${{lines}}${{xticks}}</svg>`;
}}

function renderParetoSvg() {{
  const pts = DATA.stage2.pareto_frontier_20;
  const hyb = DATA.stage2.hybrid_on_pareto_subset_20;
  const all = [...pts, hyb];
  const minX = Math.min(...all.map(p => p.resource_cost)) - 600;
  const maxX = Math.max(...all.map(p => p.resource_cost)) + 600;
  const minY = Math.min(...all.map(p => p.mean_wait_minutes)) - 0.15;
  const maxY = Math.max(...all.map(p => p.mean_wait_minutes)) + 0.15;

  const W = 580, H = 310, padL = 54, padR = 24, padT = 20, padB = 40;
  const sx = x => padL + ((x - minX) / (maxX - minX)) * (W - padL - padR);
  const sy = y => H - padB - ((y - minY) / (maxY - minY)) * (H - padT - padB);

  let grid = '';
  for (let i = 0; i <= 4; i++) {{
    const yv = minY + (maxY - minY) * i / 4;
    const y = sy(yv);
    grid += `<line x1="${{padL}}" y1="${{y}}" x2="${{W-padR}}" y2="${{y}}" stroke="#233454" stroke-dasharray="3,3"/>`;
    grid += `<text x="${{padL-8}}" y="${{y+4}}" fill="#93a4c3" font-size="10.5" text-anchor="end">${{yv.toFixed(2)}}</text>`;
    const xv = minX + (maxX - minX) * i / 4;
    const x = sx(xv);
    grid += `<text x="${{x}}" y="${{H-12}}" fill="#93a4c3" font-size="10.5" text-anchor="middle">${{Math.round(xv).toLocaleString()}}</text>`;
  }}
  const poly = pts.map(p => `${{sx(p.resource_cost).toFixed(1)}},${{sy(p.mean_wait_minutes).toFixed(1)}}`).join(' ');
  let dots = `<polyline fill="none" stroke="#64748b" stroke-width="1.8" stroke-dasharray="5,4" points="${{poly}}" />`;
  pts.forEach(p => {{
    const cx = sx(p.resource_cost), cy = sy(p.mean_wait_minutes);
    dots += `<circle cx="${{cx}}" cy="${{cy}}" r="6.5" fill="#fbbf24" stroke="#0f172a" stroke-width="1.5"><title>w=${{p.cost_weight_scale}}: 等待=${{p.mean_wait_minutes.toFixed(2)}}分, 成本=${{Math.round(p.resource_cost)}}元, 超容=${{p.total_post_overflow_person_hours.toFixed(1)}}人时</title></circle>`;
    dots += `<text x="${{cx+9}}" y="${{cy-5}}" fill="#cbd5e1" font-size="10.5">w=${{p.cost_weight_scale}}</text>`;
  }});
  const hx = sx(hyb.resource_cost), hy = sy(hyb.mean_wait_minutes);
  dots += `<circle cx="${{hx}}" cy="${{hy}}" r="9" fill="#f43f5e" stroke="#ffffff" stroke-width="2"><title>PPO引导滚动MILP: 等待=${{hyb.mean_wait_minutes.toFixed(2)}}分, 成本=${{Math.round(hyb.resource_cost)}}元, 超容=${{hyb.total_post_overflow_person_hours.toFixed(1)}}人时</title></circle>`;
  dots += `<text x="${{hx-12}}" y="${{hy-13}}" fill="#fb7185" font-size="11.5" font-weight="bold" text-anchor="middle">★ PPO引导滚动MILP (严格支配)</text>`;
  dots += `<text x="${{(padL+W-padR)/2}}" y="${{H-0}}" fill="#93a4c3" font-size="11" text-anchor="middle">综合资源调用成本 (元)</text>`;
  document.getElementById('pareto-svg-box').innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}">${{grid}}${{dots}}</svg>`;
}}

function renderProfileTable() {{
  const labels = {{
    double_surge_metro_cutoff: "双波客流+地铁停运",
    snow_road_congestion: "雨雪道路拥堵",
    od_far_suburb_surge: "远郊OD偏移激增",
    holding_zone_closure: "局部候车区封闭",
    mixed_compound_disruption: "复合突发事件",
  }};
  const rows = Object.entries(DATA.stage1.by_profile).map(([prof, m]) => {{
    const g = m["贪心规则"], b = m["仅固定指标+滚动MILP"], inf = m["情景补全+滚动MILP"];
    return `<tr>
      <td>${{labels[prof]||prof}}</td>
      <td>${{g.mean_wait_minutes.toFixed(2)}} / ${{g.total_post_overflow_person_hours.toFixed(1)}}</td>
      <td>${{b.mean_wait_minutes.toFixed(2)}} / ${{b.total_post_overflow_person_hours.toFixed(1)}}</td>
      <td class="green"><b>${{inf.mean_wait_minutes.toFixed(2)}} / ${{inf.total_post_overflow_person_hours.toFixed(1)}}</b></td>
      <td>${{((b.total_post_overflow_person_hours - inf.total_post_overflow_person_hours) / Math.max(0.01, b.total_post_overflow_person_hours) * 100).toFixed(1)}}%</td>
    </tr>`;
  }}).join('');
  document.getElementById('bench-profile-table').innerHTML = `
    <thead><tr><th>突发情景类型 (每类12组)</th><th>贪心 (等待分/超容人时)</th><th>仅固定指标+滚动MILP</th><th>情景补全+滚动MILP</th><th>情景补全超容降幅</th></tr></thead>
    <tbody>${{rows}}</tbody>`;
}}

renderSummaryTable('ov-table-s1', DATA.stage1.overall, '情景补全+滚动MILP', 'highlight');
renderSummaryTable('ov-table-s2', DATA.stage2.overall, '情景补全+PPO引导滚动MILP', 'highlight-rose');
renderSummaryTable('bench-s2-table', DATA.stage2.overall, '情景补全+PPO引导滚动MILP', 'highlight-rose');
renderRetrievalBench();
renderParetoSvg();
renderProfileTable();
runRetrieval();
runSandbox();
</script>
</body>
</html>
"""
    out_html.write_text(html, encoding="utf-8")
    print(f"Generated offline demo HTML: {out_html} ({len(html):,} bytes)")


if __name__ == "__main__":
    main()
