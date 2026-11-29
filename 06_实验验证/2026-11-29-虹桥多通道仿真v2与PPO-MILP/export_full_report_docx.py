from __future__ import annotations

from pathlib import Path
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


def set_cell_shading(cell, fill_hex: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill_hex)
    tcPr.append(shd)


def set_table_borders(table) -> None:
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge, sz in (("top", "12"), ("bottom", "12"), ("insideH", "4"), ("left", "0"), ("right", "0"), ("insideV", "0")):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single" if sz != "0" else "none")
        el.set(qn("w:sz"), sz)
        el.set(qn("w:color"), "1E293B")
        borders.append(el)
    tblPr.append(borders)


def add_markdown_table(doc: Document, lines: list[str]) -> None:
    rows = []
    for line in lines:
        parts = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-+:?", p) for p in parts):
            continue
        rows.append(parts)
    if not rows:
        return
    ncols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=ncols)
    set_table_borders(table)
    for r_idx, row_vals in enumerate(rows):
        for c_idx in range(ncols):
            text = row_vals[c_idx] if c_idx < len(row_vals) else ""
            text = re.sub(r"\*\*(.*?)\*\*", r"\1", text).replace("`", "")
            cell = table.cell(r_idx, c_idx)
            cell.text = ""
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            run = p.add_run(text)
            run.font.size = Pt(9.5)
            run.font.name = "SimSun"
            run._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
            if r_idx == 0:
                run.bold = True
                set_cell_shading(cell, "E2E8F0")
            if c_idx > 0:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    doc.add_paragraph("")


def add_figure(doc: Document, img_path: Path, caption: str) -> None:
    if not img_path.exists():
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(img_path), width=Inches(6.0))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = cap.add_run(caption)
    r.font.size = Pt(9.5)
    r.font.color.rgb = RGBColor(71, 85, 105)
    r.font.name = "SimHei"
    r._element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")


def main() -> None:
    root = Path(__file__).resolve().parent
    md_path = root / "突发事件下超大规模交通枢纽多方式协同联动策略-完整研究报告-v2.md"
    out_docx = root / "突发事件下超大规模交通枢纽多方式协同联动策略-完整研究报告-v3精排版.docx"

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.font.size = Pt(10.5)
    normal.paragraph_format.line_spacing = 1.35

    lines = md_path.read_text(encoding="utf-8").splitlines()
    i = 0
    in_code = False
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            in_code = not in_code
            i += 1
            continue
        if in_code:
            i += 1
            continue
        if not line.strip() or line.strip() == "---":
            i += 1
            continue

        # Markdown table block
        if line.strip().startswith("|") and line.strip().endswith("|"):
            tbl_lines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                tbl_lines.append(lines[i])
                i += 1
            add_markdown_table(doc, tbl_lines)
            continue

        # Headings
        m_h = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m_h:
            lvl = len(m_h.group(1))
            txt = re.sub(r"\*\*(.*?)\*\*", r"\1", m_h.group(2)).strip()
            h = doc.add_heading(txt, level=min(lvl, 3))
            if lvl == 1:
                h.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in h.runs:
                run.font.name = "SimHei"
                run._element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
            # Auto-embed key figures at matching sections
            if "4.2 RQ1" in txt:
                add_figure(doc, root / "outputs/v2_stage3/v2_stage3_retrieval_comparison.png", "图 4-1 扩充情景库（28案例/18查询）三路混合检索对比")
                add_figure(doc, root / "outputs/v3_retrieval_stress/v3_retrieval_stress_test.png", "图 4-2 结构化字段逐步缺失压力测试（三路混合检索冷启动鲁棒性）")
            elif "4.1 半真实参数标定" in txt:
                add_figure(doc, root / "outputs/v3_sumo/v3_sumo_bay_calibration.png", "图 4-0 虹桥西交通中心公交上客泊位 Eclipse SUMO 1.28 微观标定曲线")
            elif "4.3 RQ2" in txt:
                add_figure(doc, root / "outputs/v2_stage1/v2_stage1_overall_comparison.png", "图 4-3 第一阶段 60 组多通道突发情景各方法对比")
                add_figure(doc, root / "outputs/v2_stage1/v2_stage1_case_dynamics.png", "图 4-4 典型复合突发情景分通道疏散滞留动态演化")
            elif "4.4 RQ3" in txt:
                add_figure(doc, root / "outputs/v2_stage2/v2_stage2_hybrid_comparison.png", "图 4-5 第二阶段 60 组突发冲击情景 PPO 引导滚动 MILP 对比")
                add_figure(doc, root / "outputs/v2_stage2/v2_stage2_pareto_frontier.png", "图 4-6 等待时间—资源成本—安全超容 Pareto 前沿分析")
                add_figure(doc, root / "outputs/v2_paper_ablation/v2_paper_noise_robustness.png", "图 4-7 不同预测误差水平（10%/22%/35%）抗冲击鲁棒性与静态泊位消融")
                add_figure(doc, root / "outputs/v3_adaptive_ppo/v3_adaptive_ppo_comparison.png", "图 4-8 v3 时变路况（SUMO标定连续拥堵）自适应 PPO 引导滚动 MILP 对比")
            i += 1
            continue

        # Normal paragraph (clean markdown emphasis & code ticks)
        clean = re.sub(r"\*\*(.*?)\*\*", r"\1", line)
        clean = re.sub(r"^\s*[-*]\s+", "• ", clean)
        clean = clean.replace("`", "")
        p = doc.add_paragraph(clean)
        p.paragraph_format.space_after = Pt(4)
        i += 1

    doc.save(str(out_docx))
    print(f"Exported publication-ready Word report: {out_docx} ({out_docx.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
