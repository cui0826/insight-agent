"""CSV/Excel 数据文件的轻量画像与常见电商指标识别。"""

from __future__ import annotations

import calendar
import json
import math
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

try:
    import pandas as pd
except ImportError:  # pragma: no cover - 由运行环境决定
    pd = None


SUPPORTED_DATA_EXTENSIONS = {".csv", ".xlsx"}
MAX_PROFILE_ROWS = 100_000
MAX_PROFILE_COLUMNS = 200
MAX_PROFILE_FILE_BYTES = 50 * 1024 * 1024

FIELD_LABELS = {
    "order_id": "订单编号",
    "order_time": "订单时间",
    "sales_amount": "销售金额",
    "refund_amount": "退款金额",
    "quantity": "商品数量",
    "status": "订单状态",
    "product_name": "商品名称",
    "store_name": "店铺名称",
    "customer_id": "客户编号",
}

FIELD_ALIASES = {
    "order_id": ["订单号", "订单编号", "交易号", "交易编号", "流水号", "order_id", "orderid", "order_no", "orderno"],
    "order_time": ["下单时间", "订单时间", "创建时间", "支付时间", "交易时间", "order_time", "ordertime", "created_at", "createdat", "paid_at"],
    "sales_amount": ["实付金额", "支付金额", "订单金额", "销售额", "成交金额", "应收金额", "gmv", "paid_amount", "pay_amount", "total_amount", "sales_amount", "revenue", "amount"],
    "refund_amount": ["退款金额", "退货金额", "refund_amount", "refundamount", "returned_amount"],
    "quantity": ["购买数量", "商品数量", "销售数量", "件数", "数量", "quantity", "qty", "item_count"],
    "status": ["订单状态", "交易状态", "售后状态", "order_status", "orderstatus", "trade_status", "status"],
    "product_name": ["商品名称", "商品名", "产品名称", "sku名称", "sku_name", "product_name", "productname", "item_name"],
    "store_name": ["店铺名称", "店铺", "门店名称", "门店", "shop_name", "store_name", "storename"],
    "customer_id": ["用户编号", "用户id", "客户编号", "客户id", "买家id", "buyer_id", "customer_id", "userid", "user_id"],
}

SENSITIVE_COLUMN_KEYWORDS = {
    "手机号", "手机号码", "联系电话", "电话", "收件人", "身份证", "身份证号", "邮箱", "详细地址",
    "mobile", "phone", "telephone", "email", "idcard", "identity", "address", "receiver",
}


def _normalize_name(value: Any) -> str:
    return re.sub(r"[\s_\-./（）()\[\]【】]+", "", str(value or "").strip().lower())


NORMALIZED_ALIASES = {
    field: [_normalize_name(alias) for alias in aliases]
    for field, aliases in FIELD_ALIASES.items()
}


def is_supported_data_file(path: Path | str) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_DATA_EXTENSIONS


def _match_score(field: str, column_name: str, alias: str) -> float:
    if column_name == alias:
        return 1.0
    if len(alias) < 3 or alias not in column_name:
        return 0.0
    if field == "sales_amount" and any(token in column_name for token in ("退款", "退货", "refund", "return")):
        return 0.0
    if field == "order_time" and any(token in column_name for token in ("退款", "退货", "refund", "return")):
        return 0.0
    return 0.85


def detect_business_fields(columns: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
    """只根据常见字段别名做保守识别，不猜测数据库表结构。"""
    detected: Dict[str, Dict[str, Any]] = {}
    normalized_columns = [(str(column), _normalize_name(column)) for column in columns]
    for field, aliases in NORMALIZED_ALIASES.items():
        best: Optional[Tuple[float, str]] = None
        for original, normalized in normalized_columns:
            for alias in aliases:
                score = _match_score(field, normalized, alias)
                if score and (best is None or score > best[0]):
                    best = (score, original)
        if best:
            detected[field] = {
                "column": best[1],
                "label": FIELD_LABELS[field],
                "confidence": best[0],
                "source": "auto",
            }
    return detected


def _load_dataframe(file_path: Path):
    if pd is None:
        raise RuntimeError("未安装 pandas，无法分析结构化数据文件")
    if file_path.stat().st_size > MAX_PROFILE_FILE_BYTES:
        raise ValueError("文件超过 50 MB，暂不进行快速数据画像")

    extension = file_path.suffix.lower()
    if extension == ".csv":
        errors = []
        for encoding in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                dataframe = pd.read_csv(
                    file_path,
                    encoding=encoding,
                    nrows=MAX_PROFILE_ROWS + 1,
                    low_memory=False,
                )
                return dataframe, None, [], encoding
            except UnicodeDecodeError as exc:
                errors.append(str(exc))
        raise ValueError(f"CSV 编码无法识别：{errors[-1] if errors else '未知错误'}")

    if extension == ".xlsx":
        with pd.ExcelFile(file_path, engine="openpyxl") as workbook:
            sheet_names = list(workbook.sheet_names)
            if not sheet_names:
                raise ValueError("Excel 中没有可读取的工作表")
            sheet_name = sheet_names[0]
            dataframe = pd.read_excel(
                workbook,
                sheet_name=sheet_name,
                nrows=MAX_PROFILE_ROWS + 1,
            )
        return dataframe, sheet_name, sheet_names, None

    raise ValueError(f"暂不支持的数据文件格式：{extension}")


def _to_native(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd is not None and pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, 4)
    if isinstance(value, (int, bool)):
        return value
    return str(value)[:160]


def _is_sensitive_column(column_name: Any) -> bool:
    normalized = _normalize_name(column_name)
    return any(_normalize_name(keyword) in normalized for keyword in SENSITIVE_COLUMN_KEYWORDS)


def _mask_sensitive_value(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if "@" in text:
        local, _, domain = text.partition("@")
        return f"{local[:1]}***@{domain}"
    digits = re.sub(r"\D", "", text)
    if len(digits) >= 7:
        return f"{digits[:3]}****{digits[-4:]}"
    return "***"


def _preview_rows(dataframe, limit: int = 5) -> List[Dict[str, Any]]:
    sensitive_columns = {str(column) for column in dataframe.columns if _is_sensitive_column(column)}
    rows: List[Dict[str, Any]] = []
    for record in dataframe.head(limit).to_dict(orient="records"):
        cleaned: Dict[str, Any] = {}
        for column, value in record.items():
            column_name = str(column)
            cleaned[column_name] = (
                _mask_sensitive_value(value)
                if column_name in sensitive_columns and _to_native(value) is not None
                else _to_native(value)
            )
        rows.append(cleaned)
    return rows


def _numeric_series(series):
    if pd is None:
        return None, 0.0
    original_non_null = int(series.notna().sum())
    if original_non_null == 0:
        return pd.to_numeric(series, errors="coerce"), 0.0
    if pd.api.types.is_numeric_dtype(series):
        numeric = pd.to_numeric(series, errors="coerce")
    else:
        cleaned = (
            series.astype("string")
            .str.replace(",", "", regex=False)
            .str.replace(r"[￥¥$€£\s]", "", regex=True)
            .str.replace(r"[^0-9.\-]", "", regex=True)
        )
        numeric = pd.to_numeric(cleaned, errors="coerce")
    parse_rate = float(numeric.notna().sum() / original_non_null)
    return numeric, parse_rate


def _datetime_series(series):
    if pd is None:
        return None, 0.0
    original_non_null = int(series.notna().sum())
    parsed = pd.to_datetime(series, errors="coerce")
    parse_rate = float(parsed.notna().sum() / original_non_null) if original_non_null else 0.0
    return parsed, parse_rate


def _column_profiles(dataframe) -> List[Dict[str, Any]]:
    profiles = []
    row_count = len(dataframe)
    for column in list(dataframe.columns)[:MAX_PROFILE_COLUMNS]:
        series = dataframe[column]
        non_null = int(series.notna().sum())
        profiles.append(
            {
                "name": str(column),
                "dtype": str(series.dtype),
                "non_null": non_null,
                "null_count": int(row_count - non_null),
                "null_rate": round((row_count - non_null) / row_count, 4) if row_count else 0.0,
                "unique_count": int(series.nunique(dropna=True)),
                "sensitive": _is_sensitive_column(column),
            }
        )
    return profiles


def _field_column(detected: Mapping[str, Mapping[str, Any]], field: str) -> Optional[str]:
    value = detected.get(field)
    return str(value.get("column")) if value and value.get("column") else None


def _resolve_detected_fields(
    columns: Iterable[Any],
    field_mapping: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    detected = detect_business_fields(columns)
    valid_columns = {str(column) for column in columns}
    for field, column in (field_mapping or {}).items():
        column_name = str(column or "").strip()
        if field not in FIELD_LABELS or column_name not in valid_columns:
            continue
        detected[field] = {
            "column": column_name,
            "label": FIELD_LABELS[field],
            "confidence": 1.0,
            "source": "manual",
        }
    return detected


def _data_quality_report(dataframe, detected: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    row_count = int(len(dataframe))
    exact_duplicate_rows = int(dataframe.duplicated(keep="first").sum()) if row_count else 0
    issues: List[Dict[str, Any]] = []
    missing_fields = [
        field
        for field in ("order_id", "order_time", "sales_amount", "product_name")
        if not _field_column(detected, field)
    ]
    for field in missing_fields:
        severity = "critical" if field == "sales_amount" else "warning"
        issues.append({
            "type": "missing_field",
            "severity": severity,
            "field": field,
            "title": f"未识别{FIELD_LABELS[field]}",
            "detail": "请在字段映射中确认对应列，避免分析口径缺失。",
            "count": 1,
        })

    order_column = _field_column(detected, "order_id")
    duplicate_order_count = 0
    duplicate_order_rows = 0
    if order_column:
        order_values = dataframe[order_column].astype("string").fillna("").str.strip()
        valid_orders = order_values[order_values.ne("")]
        counts = valid_orders.value_counts()
        duplicate_order_count = int(counts.gt(1).sum())
        duplicate_order_rows = int(counts[counts.gt(1)].sum())
        if duplicate_order_count:
            issues.append({
                "type": "duplicate_order_id",
                "severity": "warning",
                "field": "order_id",
                "title": "订单编号存在重复",
                "detail": f"发现 {duplicate_order_count} 个重复订单号，涉及 {duplicate_order_rows} 行。多商品明细也可能产生重复订单号，请按业务口径选择去重方式。",
                "count": duplicate_order_count,
            })

    if exact_duplicate_rows:
        issues.append({
            "type": "exact_duplicate",
            "severity": "warning",
            "title": "存在完全重复的数据行",
            "detail": f"发现 {exact_duplicate_rows} 行完全重复记录，默认会在分析前移除。",
            "count": exact_duplicate_rows,
        })

    invalid_sales_rows = 0
    negative_sales_rows = 0
    sales_column = _field_column(detected, "sales_amount")
    sales_values = None
    if sales_column:
        sales_values, _ = _numeric_series(dataframe[sales_column])
        invalid_sales_rows = int(dataframe[sales_column].notna().sum() - sales_values.notna().sum())
        negative_sales_rows = int(sales_values.lt(0).sum())
        if invalid_sales_rows:
            issues.append({
                "type": "invalid_sales_amount",
                "severity": "warning",
                "field": "sales_amount",
                "title": "销售金额存在无法解析的值",
                "detail": f"有 {invalid_sales_rows} 行销售金额无法转换为数字。",
                "count": invalid_sales_rows,
            })
        if negative_sales_rows:
            issues.append({
                "type": "negative_sales_amount",
                "severity": "warning",
                "field": "sales_amount",
                "title": "销售金额存在负数",
                "detail": f"有 {negative_sales_rows} 行销售金额为负数，请确认是否为冲销记录。",
                "count": negative_sales_rows,
            })

    invalid_date_rows = 0
    order_time_column = _field_column(detected, "order_time")
    if order_time_column:
        parsed_dates, _ = _datetime_series(dataframe[order_time_column])
        invalid_date_rows = int(dataframe[order_time_column].notna().sum() - parsed_dates.notna().sum())
        if invalid_date_rows:
            issues.append({
                "type": "invalid_order_time",
                "severity": "warning",
                "field": "order_time",
                "title": "订单时间存在无法解析的值",
                "detail": f"有 {invalid_date_rows} 行订单时间无法识别。",
                "count": invalid_date_rows,
            })

    refund_gt_sales_rows = 0
    refund_column = _field_column(detected, "refund_amount")
    if refund_column and sales_values is not None:
        refund_values, _ = _numeric_series(dataframe[refund_column])
        refund_gt_sales_rows = int(refund_values.fillna(0).gt(sales_values.fillna(0)).sum())
        if refund_gt_sales_rows:
            issues.append({
                "type": "refund_exceeds_sales",
                "severity": "critical",
                "field": "refund_amount",
                "title": "退款金额大于销售金额",
                "detail": f"有 {refund_gt_sales_rows} 行退款金额超过销售金额，需要优先核对。",
                "count": refund_gt_sales_rows,
            })

    score = 100
    score -= 35 if "sales_amount" in missing_fields else 0
    score -= 15 if "order_time" in missing_fields else 0
    score -= 10 if "order_id" in missing_fields else 0
    score -= min(15, exact_duplicate_rows * 2)
    score -= min(15, invalid_sales_rows + invalid_date_rows)
    score -= min(20, refund_gt_sales_rows * 5)
    score = max(0, score)
    if any(item.get("severity") == "critical" for item in issues):
        score = min(score, 69)
    elif issues:
        score = min(score, 89)
    level = "优秀" if score >= 90 else "可用" if score >= 70 else "需确认" if score >= 50 else "风险较高"
    return {
        "score": score,
        "level": level,
        "can_analyze": bool(sales_column or order_column),
        "row_count": row_count,
        "exact_duplicate_rows": exact_duplicate_rows,
        "duplicate_order_count": duplicate_order_count,
        "duplicate_order_rows": duplicate_order_rows,
        "invalid_sales_rows": invalid_sales_rows,
        "negative_sales_rows": negative_sales_rows,
        "invalid_date_rows": invalid_date_rows,
        "refund_exceeds_sales_rows": refund_gt_sales_rows,
        "missing_fields": missing_fields,
        "issues": issues,
    }


def _apply_deduplication(dataframe, detected: Mapping[str, Mapping[str, Any]], strategy: str):
    requested = str(strategy or "exact").strip().lower()
    if requested not in {"none", "exact", "order_id", "store_order_id"}:
        requested = "exact"
    original_rows = int(len(dataframe))
    applied = requested
    warning = None
    if requested == "none":
        prepared = dataframe.copy()
    elif requested == "exact":
        prepared = dataframe.drop_duplicates(keep="first").copy()
    else:
        order_column = _field_column(detected, "order_id")
        store_column = _field_column(detected, "store_name")
        if not order_column:
            applied = "exact"
            warning = "未识别订单编号，已改为仅移除完全重复行"
            prepared = dataframe.drop_duplicates(keep="first").copy()
        else:
            subset = [order_column]
            if requested == "store_order_id" and store_column:
                subset = [store_column, order_column]
            elif requested == "store_order_id" and not store_column:
                warning = "未识别店铺名称，已按订单编号去重"
                applied = "order_id"
            prepared = dataframe.drop_duplicates(subset=subset, keep="first").copy()
    prepared.reset_index(drop=True, inplace=True)
    labels = {
        "none": "不去重",
        "exact": "移除完全重复行",
        "order_id": "按订单编号保留首行",
        "store_order_id": "按店铺和订单编号保留首行",
    }
    return prepared, {
        "requested_strategy": requested,
        "applied_strategy": applied,
        "label": labels[applied],
        "original_rows": original_rows,
        "result_rows": int(len(prepared)),
        "removed_rows": int(original_rows - len(prepared)),
        "warning": warning,
    }

def _build_order_records(dataframe, detected: Mapping[str, Mapping[str, Any]], file_name: str) -> List[Dict[str, Any]]:
    order_column = _field_column(detected, "order_id")
    if not order_column or dataframe.empty:
        return []
    store_column = _field_column(detected, "store_name")
    sales_column = _field_column(detected, "sales_amount")
    refund_column = _field_column(detected, "refund_amount")
    quantity_column = _field_column(detected, "quantity")
    status_column = _field_column(detected, "status")
    product_column = _field_column(detected, "product_name")
    sales_values = _numeric_series(dataframe[sales_column])[0].fillna(0) if sales_column else None
    refund_values = _numeric_series(dataframe[refund_column])[0].fillna(0) if refund_column else None
    quantity_values = _numeric_series(dataframe[quantity_column])[0].fillna(0) if quantity_column else None
    records: List[Dict[str, Any]] = []
    for position, (_, row) in enumerate(dataframe.iterrows()):
        order_id = str(row.get(order_column) or "").strip()
        if not order_id:
            continue
        store_name = str(row.get(store_column) or "").strip() if store_column else ""
        refund_amount = float(refund_values.iloc[position]) if refund_values is not None else 0.0
        status_text = str(row.get(status_column) or "") if status_column else ""
        records.append({
            "order_id": order_id,
            "store_name": store_name,
            "file_name": file_name,
            "sales_amount": round(float(sales_values.iloc[position]), 2) if sales_values is not None else 0.0,
            "refund_amount": round(refund_amount, 2),
            "refund_order_count": 1 if refund_amount > 0 or re.search(r"退款|退货|refund|returned", status_text, re.IGNORECASE) else 0,
            "quantity": round(float(quantity_values.iloc[position]), 2) if quantity_values is not None else 0.0,
            "product": str(row.get(product_column) or "未命名商品") if product_column else "未命名商品",
        })
    return records

def _business_analysis(dataframe, detected: Mapping[str, Mapping[str, Any]]):
    warnings: List[str] = []
    summary: Dict[str, Any] = {}
    store_column = _field_column(detected, "store_name")
    if store_column:
        store_values = dataframe[store_column].astype("string").fillna("").str.strip()
        unique_stores = [str(value) for value in store_values.unique().tolist() if str(value)]
        if len(unique_stores) == 1:
            summary["store_name"] = unique_stores[0]
    monthly_trend: List[Dict[str, Any]] = []
    top_products: List[Dict[str, Any]] = []

    order_id_column = _field_column(detected, "order_id")
    order_count = int(dataframe[order_id_column].nunique(dropna=True)) if order_id_column else int(len(dataframe))
    summary["order_count"] = order_count
    summary["order_count_basis"] = "订单编号去重" if order_id_column else "数据行数"

    amount_column = _field_column(detected, "sales_amount")
    amount_series = None
    if amount_column:
        amount_series, parse_rate = _numeric_series(dataframe[amount_column])
        summary["sales_amount_parse_rate"] = round(parse_rate, 4)
        if parse_rate >= 0.7:
            sales_amount = float(amount_series.fillna(0).sum())
            summary["sales_amount"] = round(sales_amount, 2)
            if order_count:
                summary["average_order_value"] = round(sales_amount / order_count, 2)
        else:
            warnings.append(f"字段“{amount_column}”的数字解析率不足 70%，未计算销售金额")
            amount_series = None

    quantity_column = _field_column(detected, "quantity")
    if quantity_column:
        quantity_series, parse_rate = _numeric_series(dataframe[quantity_column])
        if parse_rate >= 0.7:
            summary["quantity"] = round(float(quantity_series.fillna(0).sum()), 2)
        else:
            warnings.append(f"字段“{quantity_column}”的数字解析率不足 70%，未计算商品数量")

    refund_mask = pd.Series(False, index=dataframe.index) if pd is not None else None
    refund_amount_column = _field_column(detected, "refund_amount")
    if refund_amount_column:
        refund_series, parse_rate = _numeric_series(dataframe[refund_amount_column])
        if parse_rate >= 0.7:
            summary["refund_amount"] = round(float(refund_series.fillna(0).sum()), 2)
            refund_mask = refund_mask | refund_series.fillna(0).gt(0)
        else:
            warnings.append(f"字段“{refund_amount_column}”的数字解析率不足 70%，未计算退款金额")

    status_column = _field_column(detected, "status")
    if status_column:
        status_refunds = dataframe[status_column].astype("string").str.contains(
            r"退款|退货|refund|returned", case=False, na=False, regex=True
        )
        refund_mask = refund_mask | status_refunds

    if refund_mask is not None and (refund_amount_column or status_column):
        if order_id_column:
            refund_order_count = int(dataframe.loc[refund_mask, order_id_column].nunique(dropna=True))
        else:
            refund_order_count = int(refund_mask.sum())
        summary["refund_order_count"] = refund_order_count
        summary["refund_rate"] = round(refund_order_count / order_count, 4) if order_count else 0.0

    time_column = _field_column(detected, "order_time")
    parsed_time = None
    if time_column:
        parsed_time, parse_rate = _datetime_series(dataframe[time_column])
        summary["order_time_parse_rate"] = round(parse_rate, 4)
        if parse_rate >= 0.7 and bool(parsed_time.notna().any()):
            summary["date_start"] = parsed_time.min().isoformat()
            summary["date_end"] = parsed_time.max().isoformat()
        else:
            warnings.append(f"字段“{time_column}”的日期解析率不足 70%，未计算时间趋势")
            parsed_time = None

    if parsed_time is not None:
        work = pd.DataFrame({"month": parsed_time.dt.to_period("M").astype("string")}, index=dataframe.index)
        work = work[work["month"].notna() & work["month"].ne("NaT")]
        if order_id_column:
            work["order_id"] = dataframe.loc[work.index, order_id_column]
        if amount_series is not None:
            work["sales_amount"] = amount_series.loc[work.index].fillna(0)
        for month, group in work.groupby("month", sort=True):
            item: Dict[str, Any] = {"month": str(month)}
            item["order_count"] = int(group["order_id"].nunique(dropna=True)) if order_id_column else int(len(group))
            if "sales_amount" in group:
                item["sales_amount"] = round(float(group["sales_amount"].sum()), 2)
                if item["order_count"]:
                    item["average_order_value"] = round(item["sales_amount"] / item["order_count"], 2)
            monthly_trend.append(item)
        monthly_trend = monthly_trend[-24:]

    product_column = _field_column(detected, "product_name")
    if product_column:
        product_values = dataframe[product_column].astype("string").fillna("未知商品").str.strip()
        product_work = pd.DataFrame({"product": product_values}, index=dataframe.index)
        product_work = product_work[product_work["product"].ne("")]
        if amount_series is not None:
            product_work["value"] = amount_series.loc[product_work.index].fillna(0)
            grouped = product_work.groupby("product", dropna=False)["value"].sum().sort_values(ascending=False).head(5)
            top_products = [
                {"product": str(product)[:80], "sales_amount": round(float(value), 2)}
                for product, value in grouped.items()
            ]
        else:
            grouped = product_work["product"].value_counts().head(5)
            top_products = [
                {"product": str(product)[:80], "row_count": int(value)}
                for product, value in grouped.items()
            ]

    return summary, monthly_trend, top_products, warnings



def _build_comparison_groups(dataframe, detected: Mapping[str, Mapping[str, Any]], filters):
    product_filter = next((item for item in filters if item.get("type") == "product"), None)
    product_column = _field_column(detected, "product_name")
    product_names = list(product_filter.get("products") or []) if product_filter else []
    if not product_column or len(product_names) < 2:
        return []

    product_values = dataframe[product_column].astype("string").fillna("").str.strip()
    groups = []
    for product_name in product_names:
        group = dataframe.loc[product_values.eq(product_name)].copy()
        summary, monthly_trend, _, warnings = _business_analysis(group, detected)
        groups.append(
            {
                "dimension": "product",
                "label": product_name,
                "matched_rows": int(len(group)),
                "business_summary": summary,
                "monthly_trend": monthly_trend,
                "warnings": warnings,
            }
        )
    return groups


def _build_product_contributions(dataframe, detected: Mapping[str, Mapping[str, Any]], limit: int = 8):
    product_column = _field_column(detected, "product_name")
    amount_column = _field_column(detected, "sales_amount")
    if dataframe.empty or not product_column or not amount_column:
        return []

    amount_values, parse_rate = _numeric_series(dataframe[amount_column])
    if parse_rate < 0.7:
        return []

    order_id_column = _field_column(detected, "order_id")
    work = pd.DataFrame(
        {
            "product": dataframe[product_column].astype("string").fillna("").str.strip(),
            "sales_amount": amount_values.fillna(0),
        },
        index=dataframe.index,
    )
    if order_id_column:
        work["order_id"] = dataframe[order_id_column]
    work = work[work["product"].ne("")]
    if work.empty:
        return []

    grouped_sales = work.groupby("product", dropna=False)["sales_amount"].sum()
    grouped_orders = (
        work.groupby("product", dropna=False)["order_id"].nunique(dropna=True)
        if order_id_column
        else work.groupby("product", dropna=False).size()
    )
    rows = []
    for product, sales_amount in grouped_sales.items():
        order_count = int(grouped_orders.get(product, 0))
        rows.append(
            {
                "product": str(product)[:80],
                "sales_amount": round(float(sales_amount), 2),
                "order_count": order_count,
                "average_order_value": round(float(sales_amount) / order_count, 2) if order_count else 0.0,
            }
        )
    rows.sort(key=lambda item: (-item["sales_amount"], item["product"]))

    total_sales = round(sum(item["sales_amount"] for item in rows), 2)
    visible = rows[: max(1, limit)]
    if len(rows) > len(visible):
        remainder = rows[len(visible):]
        other_sales = round(sum(item["sales_amount"] for item in remainder), 2)
        other_orders = sum(item["order_count"] for item in remainder)
        visible.append(
            {
                "product": f"其他 {len(remainder)} 个商品",
                "sales_amount": other_sales,
                "order_count": other_orders,
                "average_order_value": round(other_sales / other_orders, 2) if other_orders else 0.0,
                "aggregated": True,
            }
        )

    cumulative = 0.0
    for item in visible:
        share = item["sales_amount"] / total_sales if total_sales else 0.0
        cumulative += share
        item["sales_share"] = round(share, 4)
        item["cumulative_share"] = round(min(1.0, cumulative), 4) if total_sales > 0 else round(cumulative, 4)
    return visible


def _build_product_change_waterfall(dataframe, detected: Mapping[str, Mapping[str, Any]], limit: int = 8):
    product_column = _field_column(detected, "product_name")
    amount_column = _field_column(detected, "sales_amount")
    time_column = _field_column(detected, "order_time")
    if dataframe.empty or not product_column or not amount_column or not time_column:
        return None

    amount_values, amount_parse_rate = _numeric_series(dataframe[amount_column])
    parsed_time, time_parse_rate = _datetime_series(dataframe[time_column])
    if amount_parse_rate < 0.7 or time_parse_rate < 0.7:
        return None

    work = pd.DataFrame(
        {
            "product": dataframe[product_column].astype("string").fillna("").str.strip(),
            "sales_amount": amount_values.fillna(0),
            "period": parsed_time.dt.to_period("M").astype("string"),
        },
        index=dataframe.index,
    )
    work = work[work["product"].ne("") & parsed_time.notna()]
    periods = sorted(value for value in work["period"].dropna().unique() if value and value != "NaT")
    if len(periods) < 2:
        return None

    previous_month, current_month = periods[-2], periods[-1]
    comparison = work[work["period"].isin([previous_month, current_month])]
    pivot = comparison.pivot_table(
        index="product",
        columns="period",
        values="sales_amount",
        aggfunc="sum",
        fill_value=0,
    )
    rows = []
    for product, values in pivot.iterrows():
        previous_sales = round(float(values.get(previous_month, 0)), 2)
        current_sales = round(float(values.get(current_month, 0)), 2)
        rows.append(
            {
                "product": str(product)[:80],
                "previous_sales": previous_sales,
                "current_sales": current_sales,
                "sales_change": round(current_sales - previous_sales, 2),
            }
        )
    rows.sort(key=lambda item: (-abs(item["sales_change"]), item["product"]))

    visible = rows[: max(1, limit)]
    if len(rows) > len(visible):
        remainder = rows[len(visible):]
        previous_sales = round(sum(item["previous_sales"] for item in remainder), 2)
        current_sales = round(sum(item["current_sales"] for item in remainder), 2)
        visible.append(
            {
                "product": f"其他 {len(remainder)} 个商品",
                "previous_sales": previous_sales,
                "current_sales": current_sales,
                "sales_change": round(current_sales - previous_sales, 2),
                "aggregated": True,
            }
        )

    total_previous = round(sum(item["previous_sales"] for item in rows), 2)
    total_current = round(sum(item["current_sales"] for item in rows), 2)
    total_change = round(total_current - total_previous, 2)
    reconciled_change = round(sum(item["sales_change"] for item in visible), 2)
    if visible and reconciled_change != total_change:
        visible[-1]["sales_change"] = round(visible[-1]["sales_change"] + total_change - reconciled_change, 2)
        reconciled_change = round(sum(item["sales_change"] for item in visible), 2)

    max_time = parsed_time.max()
    partial_period = bool(
        pd.notna(max_time)
        and int(max_time.day) < calendar.monthrange(int(max_time.year), int(max_time.month))[1]
    )
    return {
        "previous_month": previous_month,
        "current_month": current_month,
        "previous_sales": total_previous,
        "current_sales": total_current,
        "sales_change": total_change,
        "reconciled_change": reconciled_change,
        "items": visible,
        "main_driver": visible[0]["product"] if visible else None,
        "confidence": "中" if partial_period else "高",
        "caveat": "最新月份未完结，商品贡献只代表当前文件截止日期的阶段性变化。" if partial_period else "商品贡献为相邻两个月销售额差值的确定性拆分，不代表业务因果。",
    }


def _build_analysis_confidence(
    detected: Mapping[str, Mapping[str, Any]],
    summary: Mapping[str, Any],
    truncated: bool,
    warnings: Iterable[str],
    matched_rows: Optional[int] = None,
    total_rows: Optional[int] = None,
    has_filter: bool = False,
) -> Dict[str, Any]:
    score = 1.0
    reasons: List[str] = []

    if not _field_column(detected, "sales_amount"):
        score -= 0.3
        reasons.append("未识别销售金额字段，无法评价销售额和客单价")
    elif float(summary.get("sales_amount_parse_rate") or 0) < 0.9:
        score -= 0.12
        reasons.append("销售金额字段存在较多无法解析的值")

    if not _field_column(detected, "order_id"):
        score -= 0.08
        reasons.append("未识别订单编号，订单数按数据行统计")
    if not _field_column(detected, "order_time"):
        score -= 0.15
        reasons.append("未识别订单时间，无法验证月度趋势")
    elif float(summary.get("order_time_parse_rate") or 0) < 0.9:
        score -= 0.1
        reasons.append("订单时间字段存在较多无法解析的值")

    cutoff_value = summary.get("date_end")
    if cutoff_value:
        try:
            cutoff_date = datetime.fromisoformat(str(cutoff_value).replace("Z", "+00:00"))
            if cutoff_date.day < calendar.monthrange(cutoff_date.year, cutoff_date.month)[1]:
                score -= 0.12
                reasons.append(f"最新月份只统计到 {cutoff_date.date().isoformat()}")
        except (TypeError, ValueError):
            pass

    if truncated:
        score -= 0.25
        reasons.append(f"文件超过 {MAX_PROFILE_ROWS} 行，只分析了前 {MAX_PROFILE_ROWS} 行")
    warning_count = len(list(warnings))
    if warning_count:
        score -= min(0.15, warning_count * 0.03)
        reasons.append(f"分析过程中有 {warning_count} 条数据质量提示")
    if has_filter and matched_rows == 0:
        score = min(score, 0.35)
        reasons.append("筛选条件没有匹配到数据")
    elif has_filter and matched_rows is not None and matched_rows < 3:
        score -= 0.12
        reasons.append("筛选后的样本少于 3 行，结论稳定性有限")
    if total_rows and matched_rows is not None and matched_rows > total_rows:
        score -= 0.1
        reasons.append("筛选行数异常，需要复核数据口径")

    score = round(max(0.0, min(1.0, score)), 2)
    level = "高" if score >= 0.8 else "中" if score >= 0.55 else "低"
    if not reasons:
        reasons.append("核心字段完整，数据解析率和样本量满足当前分析要求")
    return {"score": score, "level": level, "reasons": reasons[:6]}


def _build_sales_change_decomposition(comparison: Mapping[str, Any], partial_period: bool):
    sales = comparison.get("sales_amount") or {}
    orders = comparison.get("order_count") or {}
    average = comparison.get("average_order_value") or {}
    required = (sales.get("current"), sales.get("previous"), orders.get("current"), orders.get("previous"), average.get("current"), average.get("previous"))
    if any(value is None for value in required):
        return None

    current_orders = float(orders["current"])
    previous_orders = float(orders["previous"])
    current_average = float(average["current"])
    previous_average = float(average["previous"])
    order_contribution = (current_orders - previous_orders) * (current_average + previous_average) / 2
    average_contribution = (current_average - previous_average) * (current_orders + previous_orders) / 2
    total_change = float(sales["current"]) - float(sales["previous"])
    rounded_total_change = round(total_change, 2)
    rounded_order_contribution = round(order_contribution, 2)
    rounded_average_contribution = round(rounded_total_change - rounded_order_contribution, 2)
    components = {
        "order_count_contribution": rounded_order_contribution,
        "average_order_value_contribution": rounded_average_contribution,
    }
    main_driver = "订单数" if abs(rounded_order_contribution) > abs(rounded_average_contribution) else "客单价" if abs(rounded_average_contribution) > abs(rounded_order_contribution) else "共同影响"
    return {
        "current_month": comparison.get("current_month"),
        "previous_month": comparison.get("previous_month"),
        "sales_change": rounded_total_change,
        **components,
        "reconciled_change": round(rounded_order_contribution + rounded_average_contribution, 2),
        "main_driver": main_driver,
        "confidence": "中" if partial_period else "高",
        "caveat": "最新月份未完结，拆解只代表当前文件截止日期的阶段性变化。" if partial_period else "拆解基于订单数 × 客单价的确定性加法分解，不代表业务因果。",
    }


def _change_rate(current: float, previous: float) -> Optional[float]:
    if previous == 0:
        return None
    return round((current - previous) / abs(previous), 4)


def _trend_insight(
    metric: str,
    current_month: str,
    previous_month: str,
    current_value: float,
    previous_value: float,
    change_rate: Optional[float],
    partial_period: bool,
    unit: str,
) -> Dict[str, Any]:
    absolute_change = round(current_value - previous_value, 2)
    if change_rate is None:
        if current_value == previous_value:
            title = f"最新月{metric}与上月持平"
        else:
            title = f"最新月{metric}从 0 变为 {current_value:,.2f}"
        severity = "info"
    else:
        percent = abs(change_rate) * 100
        if change_rate > 0:
            title = f"最新月{metric}较上月增长 {percent:.1f}%"
            severity = "positive"
        elif change_rate < 0:
            title = f"最新月{metric}较上月下降 {percent:.1f}%"
            severity = "warning"
        else:
            title = f"最新月{metric}与上月持平"
            severity = "info"
    if partial_period:
        title += "（最新月未完结）"
        severity = "info"
    detail = (
        f"{current_month} 为 {current_value:,.2f}{unit}，{previous_month} 为 "
        f"{previous_value:,.2f}{unit}，差额 {absolute_change:+,.2f}{unit}。"
    )
    if partial_period:
        detail += "最新月份只统计到文件中的截止日期，不能直接当作完整自然月结论。"
    return {
        "type": "trend",
        "severity": severity,
        "title": title,
        "detail": detail,
        "evidence": {
            "metric": metric,
            "current_month": current_month,
            "current_value": round(current_value, 2),
            "previous_month": previous_month,
            "previous_value": round(previous_value, 2),
            "change": absolute_change,
            "change_rate": change_rate,
            "partial_period": partial_period,
        },
    }


def _build_business_insights(
    summary: Mapping[str, Any],
    monthly_trend: List[Dict[str, Any]],
    top_products: List[Dict[str, Any]],
    truncated: bool,
) -> Dict[str, Any]:
    comparison: Dict[str, Any] = {}
    insights: List[Dict[str, Any]] = []
    questions: List[str] = []
    notes = ["经营洞察由确定性规则生成，只描述数据现象，不等同于因果分析。"]

    cutoff_value = summary.get("date_end")
    partial_period = False
    cutoff_date = None
    if cutoff_value:
        try:
            cutoff_date = datetime.fromisoformat(str(cutoff_value).replace("Z", "+00:00"))
            partial_period = cutoff_date.day < calendar.monthrange(cutoff_date.year, cutoff_date.month)[1]
        except (TypeError, ValueError):
            cutoff_date = None
    if cutoff_date:
        comparison["data_cutoff"] = cutoff_date.date().isoformat()
        comparison["latest_period_complete"] = not partial_period
        if partial_period:
            insights.append(
                {
                    "type": "period",
                    "severity": "info",
                    "title": f"最新月份数据截至 {cutoff_date.date().isoformat()}",
                    "detail": "最新月份不是完整自然月，环比变化只能作为阶段性信号。",
                    "evidence": {"data_cutoff": cutoff_date.date().isoformat(), "partial_period": True},
                }
            )
            notes.append("最新月份未完结，月度环比需要结合相同天数口径复核。")

    if len(monthly_trend) >= 2:
        previous = monthly_trend[-2]
        current = monthly_trend[-1]
        current_month = str(current.get("month") or "最新月")
        previous_month = str(previous.get("month") or "上月")
        comparison.update({"current_month": current_month, "previous_month": previous_month})

        for key in ("sales_amount", "order_count", "average_order_value"):
            if key not in current or key not in previous:
                continue
            current_value = float(current[key])
            previous_value = float(previous[key])
            comparison[key] = {
                "current": round(current_value, 2),
                "previous": round(previous_value, 2),
                "change": round(current_value - previous_value, 2),
                "change_rate": _change_rate(current_value, previous_value),
            }

        sales_change = comparison.get("sales_amount")
        if sales_change:
            insights.append(
                _trend_insight(
                    "销售金额",
                    current_month,
                    previous_month,
                    sales_change["current"],
                    sales_change["previous"],
                    sales_change["change_rate"],
                    partial_period,
                    "元",
                )
            )
            questions.append("最新月销售额变化主要来自订单数还是客单价？")

        order_change = comparison.get("order_count")
        if order_change:
            insights.append(
                _trend_insight(
                    "订单数",
                    current_month,
                    previous_month,
                    order_change["current"],
                    order_change["previous"],
                    order_change["change_rate"],
                    partial_period,
                    "单",
                )
            )

    refund_rate = summary.get("refund_rate")
    if refund_rate is not None:
        refund_rate = float(refund_rate)
        if refund_rate >= 0.2:
            severity = "critical"
            title = f"退款率达到 {refund_rate * 100:.1f}%，需要优先检查"
        elif refund_rate >= 0.1:
            severity = "warning"
            title = f"退款率为 {refund_rate * 100:.1f}%，建议关注"
        else:
            severity = "info"
            title = f"退款率为 {refund_rate * 100:.1f}%"
        insights.append(
            {
                "type": "refund",
                "severity": severity,
                "title": title,
                "detail": (
                    f"退款订单 {int(summary.get('refund_order_count') or 0)} 单，"
                    f"总订单 {int(summary.get('order_count') or 0)} 单。"
                ),
                "evidence": {
                    "refund_rate": round(refund_rate, 4),
                    "refund_order_count": int(summary.get("refund_order_count") or 0),
                    "order_count": int(summary.get("order_count") or 0),
                },
            }
        )
        questions.append("当前退款率是否超过需要关注的阈值？")

    total_sales = float(summary.get("sales_amount") or 0)
    if total_sales > 0 and top_products and top_products[0].get("sales_amount") is not None:
        top_product = top_products[0]
        top_sales = float(top_product.get("sales_amount") or 0)
        share = round(top_sales / total_sales, 4)
        comparison["top_product_concentration"] = {
            "product": str(top_product.get("product") or "未知商品"),
            "sales_amount": round(top_sales, 2),
            "sales_share": share,
        }
        if share >= 0.5:
            severity = "warning"
            title = f"头部商品贡献 {share * 100:.1f}% 销售额，集中度较高"
        elif share >= 0.3:
            severity = "info"
            title = f"头部商品贡献 {share * 100:.1f}% 销售额"
        else:
            severity = "positive"
            title = f"头部商品销售占比为 {share * 100:.1f}%"
        insights.append(
            {
                "type": "concentration",
                "severity": severity,
                "title": title,
                "detail": f"商品“{top_product.get('product')}”销售额 {top_sales:,.2f} 元。",
                "evidence": comparison["top_product_concentration"],
            }
        )
        questions.append("销售额最高的商品占总销售额多少？")

    if truncated:
        notes.append("文件只分析了前 100000 行，洞察不代表完整数据集。")
    if not questions:
        questions.append("这份订单数据最值得关注的三个经营信号是什么？")

    decomposition = _build_sales_change_decomposition(comparison, partial_period)
    return {
        "comparison": comparison,
        "sales_change_decomposition": decomposition,
        "insights": insights[:8],
        "suggested_questions": questions[:4],
        "analysis_notes": notes,
    }


def _clean_profile_dataframe(dataframe):
    dataframe = dataframe.copy()
    dataframe.columns = [str(column).strip() or f"未命名列_{index + 1}" for index, column in enumerate(dataframe.columns)]
    return dataframe


def _query_mask(dataframe, detected: Mapping[str, Mapping[str, Any]], instruction: str):
    question = str(instruction or "").strip()
    mask = pd.Series(True, index=dataframe.index)
    filters: List[Dict[str, Any]] = []
    warnings: List[str] = []

    refund_mentioned = bool(re.search(r"退款|退货|售后|refund|returned", question, re.IGNORECASE))
    refund_requested = bool(
        re.search(
            r"(?:只看|仅看|筛选|过滤|仅分析|只分析|分析).{0,8}(?:退款|退货)(?:订单)?|(?:已退款|已退货)(?:订单)?",
            question,
            re.IGNORECASE,
        )
    )
    refund_column = _field_column(detected, "refund_amount")
    status_column = _field_column(detected, "status")
    if refund_requested and (refund_column or status_column):
        refund_mask = pd.Series(False, index=dataframe.index)
        if refund_column:
            refund_values, _ = _numeric_series(dataframe[refund_column])
            refund_mask = refund_mask | refund_values.fillna(0).gt(0)
        if status_column:
            refund_mask = refund_mask | dataframe[status_column].astype("string").str.contains(
                r"退款|退货|refund|returned", case=False, na=False, regex=True
            )
        mask &= refund_mask
        filters.append({"type": "refund", "label": "退款/退货订单"})
    elif refund_requested:
        warnings.append("问题提到了退款，但数据中没有识别到退款金额或订单状态字段")
    elif refund_mentioned and not (refund_column or status_column):
        warnings.append("问题提到了退款情况，但数据中没有识别到退款金额或订单状态字段")

    time_column = _field_column(detected, "order_time")
    month_matches = re.findall(r"(?:(20\d{2})\s*年\s*)?(\d{1,2})\s*月", question)
    if month_matches and time_column:
        parsed_time, parse_rate = _datetime_series(dataframe[time_column])
        if parse_rate >= 0.7:
            available_years = sorted(set(parsed_time.dropna().dt.year.tolist()))
            explicit_years = {int(year) for year, _ in month_matches if year}
            inherited_year = next(iter(explicit_years)) if len(explicit_years) == 1 else None
            periods = []
            for year_text, month_text in month_matches:
                month_number = int(month_text)
                if not 1 <= month_number <= 12:
                    continue
                target_year = int(year_text) if year_text else inherited_year
                if target_year is None and len(available_years) == 1:
                    target_year = available_years[0]
                period = {"year": target_year, "month": month_number}
                if period not in periods:
                    periods.append(period)
            if periods:
                period_mask = pd.Series(False, index=dataframe.index)
                labels = []
                for period in periods:
                    item_mask = parsed_time.dt.month.eq(period["month"])
                    label = f"{period['month']} 月"
                    if period["year"] is not None:
                        item_mask &= parsed_time.dt.year.eq(period["year"])
                        label = f"{period['year']} 年 {period['month']} 月"
                    elif len(available_years) > 1:
                        warnings.append("问题没有指定年份，数据跨多个年份，月份筛选按所有年份匹配")
                    period_mask |= item_mask.fillna(False)
                    labels.append(label)
                mask &= period_mask
                if len(periods) == 1:
                    filters.append({"type": "month", "label": labels[0], **periods[0]})
                else:
                    filters.append({"type": "period", "label": "、".join(labels), "periods": periods})
        else:
            warnings.append(f"字段“{time_column}”日期解析率不足 70%，无法按月份筛选")
    elif month_matches and not time_column:
        warnings.append("问题提到了月份，但数据中没有识别到订单时间字段")

    date_range_filters = parse_date_range_filters(question)
    if date_range_filters:
        range_filter = date_range_filters[0]
        if time_column:
            range_mask, range_warning = apply_date_range(dataframe, detected, range_filter.get("date_from"), range_filter.get("date_to"))
            mask &= range_mask
            filters = [item for item in filters if item.get("type") not in {"month", "period"}]
            filters.append(range_filter)
            if range_warning:
                warnings.append(range_warning)
        else:
            warnings.append("问题指定了日期范围，但数据中没有识别到订单时间字段")

    product_column = _field_column(detected, "product_name")
    product_values = dataframe[product_column].astype("string").fillna("").str.strip() if product_column else None
    quoted_products = [
        value.strip()
        for value in re.findall(r"[\u201c\"\']([^\u201d\"\']+)[\u201d\"\']", question)
        if value.strip()
    ]
    product_names: List[str] = []
    if product_column and product_values is not None:
        available_products = sorted({str(value) for value in product_values if str(value)}, key=len, reverse=True)
        mentioned_products = sorted(
            (value for value in available_products if value in question),
            key=lambda value: (question.find(value), -len(value)),
        )
        product_names = list(dict.fromkeys([*quoted_products, *mentioned_products]))
        valid_products = set(available_products)
        product_names = [value for value in product_names if value in valid_products]
    elif quoted_products:
        warnings.append("问题指定了商品，但数据中没有识别到商品名称字段")

    if product_names and product_column and product_values is not None:
        mask &= product_values.isin(product_names)
        label = "、".join(product_names)
        filters.append({"type": "product", "label": f"商品：{label}", "products": product_names})


    return mask, filters, warnings


def _comparison_scope_without_period(dataframe, detected, filters):
    """Keep non-period filters while restoring the timeline needed for comparisons."""
    mask = pd.Series(True, index=dataframe.index)
    refund_filter = next((item for item in filters if item.get("type") == "refund"), None)
    if refund_filter:
        refund_mask = pd.Series(False, index=dataframe.index)
        refund_column = _field_column(detected, "refund_amount")
        status_column = _field_column(detected, "status")
        if refund_column:
            refund_values, _ = _numeric_series(dataframe[refund_column])
            refund_mask |= refund_values.fillna(0).gt(0)
        if status_column:
            refund_mask |= dataframe[status_column].astype("string").str.contains(
                r"退款|退货|refund|returned", case=False, na=False, regex=True
            )
        mask &= refund_mask

    product_filter = next((item for item in filters if item.get("type") == "product"), None)
    product_column = _field_column(detected, "product_name")
    if product_filter and product_column:
        product_values = dataframe[product_column].astype("string").fillna("").str.strip()
        mask &= product_values.isin(product_filter.get("products") or [])
    return dataframe.loc[mask].copy()


def _profile_filtered_dataframe(dataframe, detected, source_name: str, query: str, filters, warnings):
    if dataframe.empty:
        return {
            "file_name": source_name,
            "query": query,
            "filters": filters,
            "matched_rows": 0,
            "column_count": int(len(dataframe.columns)),
            "business_summary": {"order_count": 0, "order_count_basis": "筛选后数据行数"},
            "monthly_trend": [],
            "top_products": [],
            "business_insights": {
                "comparison": {},
                "sales_change_decomposition": None,
                "insights": [],
                "suggested_questions": [],
                "analysis_notes": ["筛选后没有匹配数据，不能据此判断经营表现。"],
            },
            "preview_rows": [],
            "warnings": list(warnings),
        }

    business_summary, monthly_trend, top_products, business_warnings = _business_analysis(dataframe, detected)
    all_warnings = list(warnings) + list(business_warnings)
    insights = _build_business_insights(business_summary, monthly_trend, top_products, False)
    return {
        "file_name": source_name,
        "query": query,
        "filters": filters,
        "matched_rows": int(len(dataframe)),
        "column_count": int(len(dataframe.columns)),
        "business_summary": business_summary,
        "monthly_trend": monthly_trend,
        "top_products": top_products,
        "business_insights": insights,
        "preview_rows": _preview_rows(dataframe),
        "warnings": all_warnings,
    }


def profile_data_file(
    file_path: Path | str,
    field_mapping: Optional[Mapping[str, Any]] = None,
    dedup_strategy: str = "exact",
    anomaly_thresholds: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    path = Path(file_path).resolve()
    if not path.is_file():
        raise ValueError("数据文件不存在")
    if not is_supported_data_file(path):
        raise ValueError(f"暂不支持的数据文件格式：{path.suffix.lower()}")

    dataframe, sheet_name, sheet_names, encoding = _load_dataframe(path)
    dataframe = _clean_profile_dataframe(dataframe)
    truncated = len(dataframe) > MAX_PROFILE_ROWS
    if truncated:
        dataframe = dataframe.head(MAX_PROFILE_ROWS).copy()

    warnings: List[str] = []
    if truncated:
        warnings.append(f"文件行数较多，本次指标仅基于前 {MAX_PROFILE_ROWS} 行")
    if len(dataframe.columns) > MAX_PROFILE_COLUMNS:
        warnings.append(f"字段超过 {MAX_PROFILE_COLUMNS} 个，字段质量列表仅展示前 {MAX_PROFILE_COLUMNS} 个")

    detected = _resolve_detected_fields(dataframe.columns, field_mapping)
    if not detected:
        warnings.append("未识别到常见订单字段，当前仅展示基础数据质量信息")
    data_quality = _data_quality_report(dataframe, detected)
    analysis_dataframe, deduplication = _apply_deduplication(dataframe, detected, dedup_strategy)
    if deduplication.get("removed_rows"):
        warnings.append(
            f"已按“{deduplication['label']}”处理，移除 {deduplication['removed_rows']} 行重复记录"
        )
    if deduplication.get("warning"):
        warnings.append(str(deduplication["warning"]))

    column_profiles = _column_profiles(dataframe)
    high_null_columns = [item["name"] for item in column_profiles if item["null_rate"] >= 0.5]
    if high_null_columns:
        warnings.append(f"高缺失字段：{', '.join(high_null_columns[:5])}")

    business_summary, monthly_trend, top_products, business_warnings = _business_analysis(
        analysis_dataframe,
        detected,
    )
    warnings.extend(business_warnings)
    business_insights = _build_business_insights(business_summary, monthly_trend, top_products, truncated)
    product_contributions = _build_product_contributions(analysis_dataframe, detected)
    product_change_waterfall = _build_product_change_waterfall(analysis_dataframe, detected)
    analysis_confidence = _build_analysis_confidence(detected, business_summary, truncated, warnings)

    return {
        "file_name": path.name,
        "extension": path.suffix.lower(),
        "size": path.stat().st_size,
        "sheet_name": sheet_name,
        "sheet_names": sheet_names[:20],
        "encoding": encoding,
        "profiled_rows": int(len(analysis_dataframe)),
        "row_count": int(len(analysis_dataframe)) if not truncated else None,
        "original_row_count": int(len(dataframe)),
        "column_count": int(len(dataframe.columns)),
        "available_columns": [str(column) for column in dataframe.columns[:MAX_PROFILE_COLUMNS]],
        "truncated": truncated,
        "detected_fields": detected,
        "field_mapping": {
            field: value.get("column")
            for field, value in detected.items()
            if value.get("column")
        },
        "data_quality": data_quality,
        "deduplication": deduplication,
        "business_summary": business_summary,
        "monthly_trend": monthly_trend,
        "top_products": top_products,
        "product_contributions": product_contributions,
        "product_change_waterfall": product_change_waterfall,
        "anomalies": detect_analysis_anomalies(
            business_summary,
            thresholds=anomaly_thresholds,
        ),
        "business_insights": business_insights,
        "analysis_confidence": analysis_confidence,
        "column_profiles": column_profiles,
        "preview_rows": _preview_rows(dataframe),
        "warnings": warnings,
    }


def query_data_file(
    file_path: Path | str,
    instruction: str,
    field_mapping: Optional[Mapping[str, Any]] = None,
    dedup_strategy: str = "exact",
    anomaly_thresholds: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """按自然语言做有限、可解释的订单筛选，并同时保留全量证据。"""
    path = Path(file_path).resolve()
    if not path.is_file():
        raise ValueError("数据文件不存在")
    if not is_supported_data_file(path):
        raise ValueError(f"暂不支持的数据文件格式：{path.suffix.lower()}")

    dataframe, sheet_name, sheet_names, encoding = _load_dataframe(path)
    dataframe = _clean_profile_dataframe(dataframe)
    truncated = len(dataframe) > MAX_PROFILE_ROWS
    if truncated:
        dataframe = dataframe.head(MAX_PROFILE_ROWS).copy()
    detected = _resolve_detected_fields(dataframe.columns, field_mapping)
    data_quality = _data_quality_report(dataframe, detected)
    dataframe, deduplication = _apply_deduplication(dataframe, detected, dedup_strategy)
    mask, filters, query_warnings = _query_mask(dataframe, detected, instruction)
    filtered = dataframe.loc[mask].copy()
    has_filter = bool(filters)
    if not has_filter:
        filtered = dataframe.copy()
        query_warnings.append("未识别到可执行的筛选条件，以下结果基于全量数据")
    elif filtered.empty:
        query_warnings.append("筛选条件已执行，但没有匹配到数据行")
    if deduplication.get("removed_rows"):
        query_warnings.append(
            f"分析前已按“{deduplication['label']}”移除 {deduplication['removed_rows']} 行重复记录"
        )
    if deduplication.get("warning"):
        query_warnings.append(str(deduplication["warning"]))

    filtered_profile = _profile_filtered_dataframe(
        filtered,
        detected,
        path.name,
        instruction,
        filters,
        query_warnings,
    )
    full_profile = profile_data_file(
        path,
        field_mapping=field_mapping,
        dedup_strategy=dedup_strategy,
        anomaly_thresholds=anomaly_thresholds,
    )
    comparison_groups = _build_comparison_groups(filtered, detected, filters)
    filtered_product_contributions = _build_product_contributions(filtered, detected)
    full_product_contributions = full_profile.get("product_contributions") or []
    product_contributions = filtered_product_contributions if has_filter else full_product_contributions
    contribution_basis = "筛选后数据" if has_filter and filtered_product_contributions else "全量数据" if not has_filter and full_product_contributions else None
    has_period_filter = any(item.get("type") in {"month", "period", "date_range"} for item in filters)
    waterfall_source = (
        _comparison_scope_without_period(dataframe, detected, filters)
        if has_filter and not filtered.empty and has_period_filter
        else filtered
    )
    filtered_waterfall = _build_product_change_waterfall(waterfall_source, detected)
    full_waterfall = full_profile.get("product_change_waterfall")
    product_change_waterfall = filtered_waterfall if has_filter else full_waterfall
    waterfall_basis = (
        "保留其他筛选的全量趋势证据"
        if has_filter and has_period_filter and filtered_waterfall
        else "筛选后数据"
        if has_filter and filtered_waterfall
        else "全量趋势证据"
        if not has_filter and full_waterfall
        else None
    )
    result_warnings = query_warnings + ([f"文件只分析了前 {MAX_PROFILE_ROWS} 行"] if truncated else [])
    analysis_confidence = _build_analysis_confidence(
        detected,
        filtered_profile.get("business_summary") or {},
        truncated,
        result_warnings,
        matched_rows=int(len(filtered)),
        total_rows=int(len(dataframe)),
        has_filter=has_filter,
    )
    filtered_decomposition = (filtered_profile.get("business_insights") or {}).get("sales_change_decomposition")
    full_decomposition = (full_profile.get("business_insights") or {}).get("sales_change_decomposition")
    sales_change_decomposition = filtered_decomposition or full_decomposition
    decomposition_basis = "筛选后数据" if filtered_decomposition else "全量趋势证据" if full_decomposition else None
    filtered_profile["analysis_confidence"] = analysis_confidence
    return {
        "file_name": path.name,
        "sheet_name": sheet_name,
        "encoding": encoding,
        "query": instruction,
        "filters": filters,
        "matched_rows": int(len(filtered)),
        "total_rows": int(len(dataframe)),
        "original_total_rows": int(data_quality.get("row_count") or len(dataframe)),
        "detected_fields": detected,
        "available_columns": [str(column) for column in dataframe.columns[:MAX_PROFILE_COLUMNS]],
        "data_quality": data_quality,
        "deduplication": deduplication,
        "order_records": _build_order_records(filtered, detected, path.name) if deduplication.get("applied_strategy") in {"order_id", "store_order_id"} else [],
        "filtered_profile": filtered_profile,
        "comparison_groups": comparison_groups,
        "product_contributions": product_contributions,
        "contribution_basis": contribution_basis,
        "product_change_waterfall": product_change_waterfall,
        "waterfall_basis": waterfall_basis,
        "sales_change_decomposition": sales_change_decomposition,
        "anomalies": detect_analysis_anomalies(
            filtered_profile.get("business_summary") or {},
            thresholds=anomaly_thresholds,
        ),
        "decomposition_basis": decomposition_basis,
        "analysis_confidence": analysis_confidence,
        "full_evidence": {
            "business_summary": full_profile.get("business_summary") or {},
            "monthly_trend": full_profile.get("monthly_trend") or [],
            "top_products": full_profile.get("top_products") or [],
            "product_contributions": full_profile.get("product_contributions") or [],
            "product_change_waterfall": full_profile.get("product_change_waterfall"),
            "business_insights": full_profile.get("business_insights") or {},
            "analysis_confidence": full_profile.get("analysis_confidence") or {},
        },
        "warnings": result_warnings,
    }

def _normalize_anomaly_thresholds(thresholds: Optional[Mapping[str, Any]] = None) -> Dict[str, float]:
    values = thresholds or {}

    def number(name: str, default: float, minimum: float, maximum: float) -> float:
        try:
            value = float(values.get(name, default))
        except (TypeError, ValueError):
            value = default
        return round(min(max(value, minimum), maximum), 4)

    refund_warning = number("refund_warning", 0.1, 0.0, 1.0)
    refund_critical = number("refund_critical", 0.2, refund_warning, 1.0)
    return {
        "refund_warning": refund_warning,
        "refund_critical": refund_critical,
        "store_gap_ratio": number("store_gap_ratio", 0.25, 0.01, 1.0),
    }


def build_cross_file_summary(
    analyses: List[Mapping[str, Any]],
    thresholds: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Aggregate several uploaded files without mixing row-level evidence."""
    stores: List[Dict[str, Any]] = []
    totals = {"order_count": 0, "sales_amount": 0.0, "refund_amount": 0.0, "refund_order_count": 0, "quantity": 0.0}
    product_totals: Dict[str, Dict[str, float]] = {}
    warnings: List[str] = []
    quality_scores: List[float] = []
    quality_issues: List[Dict[str, Any]] = []
    removed_rows = 0
    dedup_labels: List[str] = []
    for analysis in analyses:
        profile = analysis.get("filtered_profile") or {}
        summary = profile.get("business_summary") or {}
        store_name = str(summary.get("store_name") or analysis.get("store_name") or analysis.get("file_name") or "未命名文件")
        quality = analysis.get("data_quality") or {}
        deduplication = analysis.get("deduplication") or {}
        row = {
            "name": store_name,
            "file_name": analysis.get("file_name"),
            "matched_rows": int(analysis.get("matched_rows") or 0),
            "total_rows": int(analysis.get("total_rows") or 0),
            "order_count": int(summary.get("order_count") or 0),
            "sales_amount": round(float(summary.get("sales_amount") or 0), 2),
            "refund_amount": round(float(summary.get("refund_amount") or 0), 2),
            "refund_rate": summary.get("refund_rate"),
            "date_start": summary.get("date_start"),
            "date_end": summary.get("date_end"),
            "quality_score": quality.get("score"),
            "dedup_removed_rows": int(deduplication.get("removed_rows") or 0),
        }
        stores.append(row)
        if quality.get("score") is not None:
            quality_scores.append(float(quality["score"]))
        for issue in quality.get("issues") or []:
            quality_issues.append({**issue, "file_name": analysis.get("file_name")})
        removed_rows += int(deduplication.get("removed_rows") or 0)
        if deduplication.get("label"):
            dedup_labels.append(str(deduplication["label"]))
        for key in totals:
            totals[key] += float(summary.get(key) or 0)
        for item in analysis.get("product_contributions") or []:
            product = str(item.get("product") or "未命名商品")
            target = product_totals.setdefault(product, {"order_count": 0.0, "sales_amount": 0.0})
            target["order_count"] += float(item.get("order_count") or 0)
            target["sales_amount"] += float(item.get("sales_amount") or 0)
        warnings.extend(str(item) for item in analysis.get("warnings") or [])
    cross_file_removed_orders = 0
    strategies = {
        str((analysis.get("deduplication") or {}).get("applied_strategy") or "")
        for analysis in analyses
    }
    can_cross_dedup = bool(strategies) and strategies.issubset({"order_id", "store_order_id"})
    if can_cross_dedup:
        unique_records: List[Dict[str, Any]] = []
        seen_keys = set()
        for analysis in analyses:
            strategy = str((analysis.get("deduplication") or {}).get("applied_strategy") or "")
            for record in analysis.get("order_records") or []:
                order_id = str(record.get("order_id") or "").strip()
                if not order_id:
                    continue
                if strategy == "store_order_id":
                    key = (str(record.get("store_name") or "").strip(), order_id)
                else:
                    key = (order_id,)
                if key in seen_keys:
                    cross_file_removed_orders += 1
                    continue
                seen_keys.add(key)
                unique_records.append(dict(record))
        if unique_records:
            totals = {"order_count": 0, "sales_amount": 0.0, "refund_amount": 0.0, "refund_order_count": 0, "quantity": 0.0}
            product_totals = {}
            store_by_file = {str(item.get("file_name") or ""): item for item in stores}
            for item in stores:
                item["order_count"] = 0
                item["sales_amount"] = 0.0
                item["refund_amount"] = 0.0
                item["refund_order_count"] = 0
            for record in unique_records:
                totals["order_count"] += 1
                totals["sales_amount"] += float(record.get("sales_amount") or 0)
                totals["refund_amount"] += float(record.get("refund_amount") or 0)
                totals["refund_order_count"] += int(record.get("refund_order_count") or 0)
                totals["quantity"] += float(record.get("quantity") or 0)
                store = store_by_file.get(str(record.get("file_name") or ""))
                if store is not None:
                    store["order_count"] += 1
                    store["sales_amount"] += float(record.get("sales_amount") or 0)
                    store["refund_amount"] += float(record.get("refund_amount") or 0)
                    store["refund_order_count"] += int(record.get("refund_order_count") or 0)
                product = str(record.get("product") or "未命名商品")
                target = product_totals.setdefault(product, {"order_count": 0.0, "sales_amount": 0.0})
                target["order_count"] += 1
                target["sales_amount"] += float(record.get("sales_amount") or 0)
            for item in stores:
                item["sales_amount"] = round(float(item.get("sales_amount") or 0), 2)
                item["refund_amount"] = round(float(item.get("refund_amount") or 0), 2)
                item["refund_rate"] = round(int(item.get("refund_order_count") or 0) / int(item.get("order_count") or 1), 4) if item.get("order_count") else None
    totals["order_count"] = int(round(totals["order_count"]))
    totals["refund_order_count"] = int(round(totals["refund_order_count"]))
    totals["sales_amount"] = round(totals["sales_amount"], 2)
    totals["refund_amount"] = round(totals["refund_amount"], 2)
    totals["quantity"] = round(totals["quantity"], 2)
    totals["average_order_value"] = round(totals["sales_amount"] / totals["order_count"], 2) if totals["order_count"] else None
    totals["refund_rate"] = round(totals["refund_order_count"] / totals["order_count"], 4) if totals["order_count"] else None
    products = sorted(
        ({"product": name, **values} for name, values in product_totals.items()),
        key=lambda item: (-item["sales_amount"], item["product"]),
    )
    product_sales_total = sum(item["sales_amount"] for item in products)
    cumulative = 0.0
    for item in products:
        item["sales_share"] = round(item["sales_amount"] / product_sales_total, 4) if product_sales_total else 0.0
        cumulative += item["sales_share"]
        item["cumulative_share"] = round(cumulative, 4)
    normalized_thresholds = _normalize_anomaly_thresholds(thresholds)
    return {
        "file_count": len(stores),
        "stores": stores,
        "totals": totals,
        "product_contributions": products[:12],
        "warnings": list(dict.fromkeys(warnings))[:12],
        "anomalies": detect_analysis_anomalies(totals, stores, normalized_thresholds),
        "quality": {
            "average_score": round(sum(quality_scores) / len(quality_scores), 1) if quality_scores else None,
            "issue_count": len(quality_issues),
            "critical_issue_count": sum(1 for item in quality_issues if item.get("severity") == "critical"),
            "issues": quality_issues[:20],
        },
        "deduplication": {
            "removed_rows": removed_rows,
            "cross_file_removed_orders": cross_file_removed_orders,
            "labels": list(dict.fromkeys(dedup_labels)),
        },
        "thresholds": normalized_thresholds,
    }


def detect_analysis_anomalies(
    summary: Mapping[str, Any],
    stores: Optional[List[Mapping[str, Any]]] = None,
    thresholds: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Flag deterministic operational signals; never claim a causal explanation."""
    values = _normalize_anomaly_thresholds(thresholds)
    anomalies: List[Dict[str, Any]] = []
    refund_rate = summary.get("refund_rate")
    if refund_rate is not None and float(refund_rate) >= values["refund_critical"]:
        anomalies.append({"type": "refund_rate", "severity": "critical", "title": "退款率偏高", "detail": f"退款率为 {float(refund_rate) * 100:.1f}%，已达到严重阈值 {values['refund_critical'] * 100:.1f}%"})
    elif refund_rate is not None and float(refund_rate) >= values["refund_warning"]:
        anomalies.append({"type": "refund_rate", "severity": "warning", "title": "退款率需要关注", "detail": f"退款率为 {float(refund_rate) * 100:.1f}%，已达到提醒阈值 {values['refund_warning'] * 100:.1f}%"})
    if stores:
        positive = [item for item in stores if float(item.get("sales_amount") or 0) > 0]
        if len(positive) >= 2:
            amounts = [float(item.get("sales_amount") or 0) for item in positive]
            peak = max(amounts)
            low = min(amounts)
            if peak > 0 and low / peak <= values["store_gap_ratio"]:
                low_store = min(positive, key=lambda item: float(item.get("sales_amount") or 0))
                anomalies.append({"type": "store_gap", "severity": "warning", "title": "文件/店铺销售额差异较大", "detail": f"{low_store.get('name') or '某文件'}销售额仅为最高店铺的 {low / peak * 100:.1f}%，低于设定阈值 {values['store_gap_ratio'] * 100:.1f}%"})
    return anomalies

def parse_date_range_filters(instruction: str) -> List[Dict[str, Any]]:
    text = str(instruction or "")
    patterns = [
        r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})日?\s*(?:至|到|起?\s*[-~—])\s*(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})日?",
        r"从\s*(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})日?\s*到\s*(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})日?",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        values = [int(value) for value in match.groups()]
        start = date(values[0], values[1], values[2])
        end = date(values[3], values[4], values[5])
        if start > end:
            start, end = end, start
        return [{"type": "date_range", "label": f"{start.isoformat()} 至 {end.isoformat()}", "date_from": start.isoformat(), "date_to": end.isoformat()}]
    return []


def apply_date_range(dataframe, detected: Mapping[str, Mapping[str, Any]], date_from: Optional[str], date_to: Optional[str]):
    time_column = _field_column(detected, "order_time")
    if not time_column or (not date_from and not date_to):
        return pd.Series(True, index=dataframe.index), None
    parsed, parse_rate = _datetime_series(dataframe[time_column])
    if parse_rate < 0.7:
        return pd.Series(True, index=dataframe.index), f"字段“{time_column}”日期解析率不足 70%，无法按日期范围筛选"
    start = pd.Timestamp(date_from) if date_from else parsed.min()
    end = pd.Timestamp(date_to) + pd.Timedelta(days=1) if date_to else parsed.max() + pd.Timedelta(days=1)
    mask = parsed.ge(start) & parsed.lt(end)
    label = f"{start.date().isoformat()} 至 {(end - pd.Timedelta(days=1)).date().isoformat()}"
    return mask.fillna(False), {"type": "date_range", "label": label, "date_from": str(start.date()), "date_to": str((end - pd.Timedelta(days=1)).date())}
def query_to_agent_text(result: Mapping[str, Any]) -> str:
    payload = {
        "文件": result.get("file_name"),
        "用户问题": result.get("query"),
        "筛选条件": result.get("filters") or [],
        "匹配行数": result.get("matched_rows"),
        "总行数": result.get("total_rows"),
        "筛选后结果": result.get("filtered_profile") or {},
        "分组对比": result.get("comparison_groups") or [],
        "商品销售贡献": result.get("product_contributions") or [],
        "商品贡献口径": result.get("contribution_basis"),
        "商品销售变化瀑布": result.get("product_change_waterfall") or {},
        "瀑布图口径": result.get("waterfall_basis"),
        "销售额变化拆解": result.get("sales_change_decomposition") or {},
        "拆解口径": result.get("decomposition_basis"),
        "分析可信度": result.get("analysis_confidence") or {},
        "全量证据": result.get("full_evidence") or {},
        "注意事项": result.get("warnings") or [],
        "分析约束": "只能基于筛选结果和全量证据回答；数据无法证明的原因必须明确说无法确定，不要编造。",
    }
    return "[自然语言订单筛选结果]\n" + json.dumps(payload, ensure_ascii=False, indent=2)


def profile_to_agent_text(profile: Mapping[str, Any]) -> str:
    """把结构化画像转换成适合 Agent 消化的紧凑文本，预览中的敏感字段已脱敏。"""
    detected = {
        FIELD_LABELS.get(field, field): value.get("column")
        for field, value in (profile.get("detected_fields") or {}).items()
    }
    payload = {
        "文件": profile.get("file_name"),
        "工作表": profile.get("sheet_name"),
        "分析行数": profile.get("profiled_rows"),
        "字段数": profile.get("column_count"),
        "是否截断": profile.get("truncated"),
        "识别字段": detected,
        "经营指标": profile.get("business_summary") or {},
        "月度趋势": profile.get("monthly_trend") or [],
        "商品排行": profile.get("top_products") or [],
        "商品销售贡献": profile.get("product_contributions") or [],
        "商品销售变化瀑布": profile.get("product_change_waterfall") or {},
        "经营洞察": profile.get("business_insights") or {},
        "分析可信度": profile.get("analysis_confidence") or {},
        "字段质量": (profile.get("column_profiles") or [])[:80],
        "脱敏预览": profile.get("preview_rows") or [],
        "注意事项": profile.get("warnings") or [],
        "分析约束": "只能基于以上结构化指标描述现象；无法由数据证明的原因必须明确说无法确定，不要编造。",
    }
    return "[结构化数据画像]\n" + json.dumps(payload, ensure_ascii=False, indent=2)
