"""Render deterministic ecommerce analysis results as Markdown."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


def _number(value: Any, digits: int = 2) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "--"
    if digits == 0:
        return f"{int(number):,}"
    return f"{number:,.{digits}f}"


def _percent(value: Any) -> str:
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "--"


def _cell(value: Any) -> str:
    return str(value or "--").replace("|", "\\|").replace("\n", " ")


def build_analysis_markdown(
    query: str,
    analyses: List[Dict[str, Any]],
    cross_file_summary: Dict[str, Any] | None = None,
    history_comparison: Dict[str, Any] | None = None,
) -> str:
    lines = [
        "# 电商数据分析报告",
        "",
        f"- 分析问题：{query}",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 数据文件：{len(analyses)} 个",
        "",
        "> 本报告由结构化数据计算生成。销售变化拆解用于描述数值构成，不代表业务因果。",
    ]
    if cross_file_summary:
        totals = cross_file_summary.get("totals") or {}
        stores = cross_file_summary.get("stores") or []
        lines.extend([
            "",
            "## 跨文件经营总览",
            "",
            "| 指标 | 汇总值 |",
            "| --- | ---: |",
            f"| 文件/店铺数 | {_number(cross_file_summary.get('file_count'), 0)} |",
            f"| 订单数 | {_number(totals.get('order_count'), 0)} |",
            f"| 销售额 | {_number(totals.get('sales_amount'))} |",
            f"| 客单价 | {_number(totals.get('average_order_value'))} |",
            f"| 退款率 | {_percent(totals.get('refund_rate'))} |",
        ])
        if len(stores) > 1:
            lines.extend(["", "### 文件/店铺对比", "", "| 文件/店铺 | 匹配行 | 订单数 | 销售额 | 退款率 |", "| --- | ---: | ---: | ---: | ---: |"] )
            for store in stores:
                lines.append(
                    f"| {_cell(store.get('name'))} | {_number(store.get('matched_rows'), 0)} | "
                    f"{_number(store.get('order_count'), 0)} | {_number(store.get('sales_amount'))} | {_percent(store.get('refund_rate'))} |"
                )
        quality = cross_file_summary.get("quality") or {}
        deduplication = cross_file_summary.get("deduplication") or {}
        thresholds = cross_file_summary.get("thresholds") or {}
        lines.extend([
            "",
            "### 数据质量与统计口径",
            "",
            f"- 平均数据质量分：{_number(quality.get('average_score'), 1)} / 100",
            f"- 数据质量问题：{_number(quality.get('issue_count'), 0)} 项，其中严重问题 {_number(quality.get('critical_issue_count'), 0)} 项",
            f"- 文件内移除重复行：{_number(deduplication.get('removed_rows'), 0)} 行",
            f"- 跨文件移除重复订单：{_number(deduplication.get('cross_file_removed_orders'), 0)} 个",
            f"- 退款提醒/严重阈值：{_percent(thresholds.get('refund_warning'))} / {_percent(thresholds.get('refund_critical'))}",
            f"- 店铺差异阈值：最低店铺销售额不高于最高店铺的 {_percent(thresholds.get('store_gap_ratio'))}",
        ])
        anomalies = cross_file_summary.get("anomalies") or []
        if anomalies:
            lines.extend(["", "### 异常提醒", ""] )
            lines.extend(f"- **{_cell(item.get('title'))}：** {_cell(item.get('detail'))}" for item in anomalies)
    if history_comparison:
        lines.extend([
            "",
            "## 与上次报告对比",
            "",
            f"- 上次报告时间：{_cell(history_comparison.get('previous_created_at'))}",
            f"- 订单数变化：{_number(history_comparison.get('order_count_change'), 0)}",
            f"- 销售额变化：{_number(history_comparison.get('sales_amount_change'))}",
            f"- 退款率变化：{_percent(history_comparison.get('refund_rate_change'))}",
        ])
    for analysis in analyses:
        summary = (analysis.get("filtered_profile") or {}).get("business_summary") or {}
        confidence = analysis.get("analysis_confidence") or {}
        filters = analysis.get("filters") or []
        filter_text = "；".join(str(item.get("label") or "筛选条件") for item in filters)
        lines.extend(
            [
                "",
                f"## {_cell(analysis.get('file_name') or '数据文件')}",
                "",
                f"**筛选依据：** {filter_text or '未识别具体筛选，使用全量数据'}",
                "",
                f"**匹配范围：** {analysis.get('matched_rows', 0)} / {analysis.get('total_rows', 0)} 行",
                "",
                "### 核心指标",
                "",
                "| 指标 | 数值 |",
                "| --- | ---: |",
                f"| 订单数 | {_number(summary.get('order_count'), 0)} |",
                f"| 销售额 | {_number(summary.get('sales_amount'))} |",
                f"| 客单价 | {_number(summary.get('average_order_value'))} |",
                f"| 退款率 | {_percent(summary.get('refund_rate'))} |",
                f"| 分析可信度 | {_cell(confidence.get('level'))}（{_percent(confidence.get('score'))}） |",
            ]
        )

        quality = analysis.get("data_quality") or {}
        deduplication = analysis.get("deduplication") or {}
        detected_fields = analysis.get("detected_fields") or {}
        lines.extend([
            "",
            "### 数据质量与字段映射",
            "",
            f"- 数据质量：{_cell(quality.get('level'))}（{_number(quality.get('score'), 0)} / 100）",
            f"- 原始行数：{_number(deduplication.get('original_rows'), 0)}；分析行数：{_number(deduplication.get('result_rows'), 0)}",
            f"- 去重方式：{_cell(deduplication.get('label'))}；移除 {_number(deduplication.get('removed_rows'), 0)} 行",
            "",
            "| 业务字段 | 数据列 | 映射方式 |",
            "| --- | --- | --- |",
        ])
        for field in ("order_id", "order_time", "sales_amount", "refund_amount", "product_name", "store_name"):
            value = detected_fields.get(field) or {}
            if value:
                lines.append(
                    f"| {_cell(value.get('label'))} | {_cell(value.get('column'))} | "
                    f"{'手动确认' if value.get('source') == 'manual' else '自动识别'} |"
                )
        for issue in (quality.get("issues") or [])[:8]:
            lines.append(f"- **{_cell(issue.get('title'))}：** {_cell(issue.get('detail'))}")

        contributions = analysis.get("product_contributions") or []
        if contributions:
            lines.extend(
                [
                    "",
                    f"### 商品销售贡献（{analysis.get('contribution_basis') or '当前数据'}）",
                    "",
                    "| 商品 | 订单数 | 销售额 | 销售占比 | 累计占比 |",
                    "| --- | ---: | ---: | ---: | ---: |",
                ]
            )
            for item in contributions:
                lines.append(
                    f"| {_cell(item.get('product'))} | {_number(item.get('order_count'), 0)} | "
                    f"{_number(item.get('sales_amount'))} | {_percent(item.get('sales_share'))} | "
                    f"{_percent(item.get('cumulative_share'))} |"
                )

        waterfall = analysis.get("product_change_waterfall") or {}
        if waterfall.get("items"):
            lines.extend(
                [
                    "",
                    f"### 商品销售额变化（{_cell(waterfall.get('previous_month'))} → {_cell(waterfall.get('current_month'))}）",
                    "",
                    f"总销售额变化：{_number(waterfall.get('sales_change'))}；主要变化商品：{_cell(waterfall.get('main_driver'))}。",
                    "",
                    "| 商品 | 上期销售额 | 本期销售额 | 变化贡献 |",
                    "| --- | ---: | ---: | ---: |",
                ]
            )
            for item in waterfall.get("items") or []:
                lines.append(
                    f"| {_cell(item.get('product'))} | {_number(item.get('previous_sales'))} | "
                    f"{_number(item.get('current_sales'))} | {_number(item.get('sales_change'))} |"
                )
            lines.extend(["", f"> {_cell(waterfall.get('caveat'))}"])

        decomposition = analysis.get("sales_change_decomposition") or {}
        if decomposition:
            lines.extend(
                [
                    "",
                    "### 订单数与客单价拆解",
                    "",
                    f"- 销售额变化：{_number(decomposition.get('sales_change'))}",
                    f"- 订单量贡献：{_number(decomposition.get('order_count_contribution'))}",
                    f"- 客单价贡献：{_number(decomposition.get('average_order_value_contribution'))}",
                    f"- 主要驱动：{_cell(decomposition.get('main_driver'))}",
                ]
            )

        anomalies = analysis.get("anomalies") or []
        if anomalies:
            lines.extend(["", "### 文件异常提醒", ""] )
            lines.extend(f"- **{_cell(item.get('title'))}：** {_cell(item.get('detail'))}" for item in anomalies)

        notes = [*(confidence.get("reasons") or []), *(analysis.get("warnings") or [])]
        if notes:
            lines.extend(["", "### 口径与注意事项", ""])
            lines.extend(f"- {item}" for item in notes)
    return "\n".join(lines).strip() + "\n"


def write_markdown_pdf(markdown_text: str, pdf_path: Path) -> None:
    """Create a readable local PDF fallback without external services."""
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    font_name = "Helvetica"
    for candidate in (
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simsun.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
    ):
        if candidate.is_file():
            font_name = "AnalysisChinese"
            pdfmetrics.registerFont(TTFont(font_name, str(candidate), subfontIndex=0))
            break

    styles = getSampleStyleSheet()
    body = ParagraphStyle(
        "AnalysisBody",
        parent=styles["BodyText"],
        fontName=font_name,
        fontSize=9,
        leading=14,
        alignment=TA_LEFT,
        spaceAfter=4,
    )
    heading = ParagraphStyle(
        "AnalysisHeading",
        parent=body,
        fontSize=14,
        leading=20,
        spaceBefore=8,
        spaceAfter=6,
    )
    story = []
    for raw_line in markdown_text.splitlines():
        line = raw_line.strip()
        if not line:
            story.append(Spacer(1, 3 * mm))
            continue
        if line.startswith("#"):
            story.append(Paragraph(line.lstrip("# "), heading))
        else:
            escaped = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            story.append(Paragraph(escaped, body))

    document = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title="电商数据分析报告",
    )
    document.build(story)
