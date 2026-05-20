"""
preprocess_all.py
=================
공모전 데이터 전처리 파이프라인 (메인 실행 파일)

실행 방법:
    python scripts/preprocess_all.py

생성 파일:
    outputs/inventory/data_inventory.csv        ← 파일별 요약 정보
    outputs/inventory/variable_candidates.csv   ← 분석 관련 변수 후보
    outputs/inventory/merge_key_report.csv      ← merge key 가용성 보고
    data_intermediate/standardized_long_format.csv   ← 표준 long format
    data_intermediate/region_code_candidates.csv     ← 지역코드 후보 목록
    outputs/logs/preprocess_log.txt             ← 처리 로그
"""

import os
import sys
import re
import logging
import traceback
from pathlib import Path
from datetime import datetime

import pandas as pd
import numpy as np

# ─────────────────────────────────────────────
# 경로 설정
# ─────────────────────────────────────────────
# 이 스크립트가 있는 곳의 상위 = 프로젝트 루트
BASE_DIR = Path(__file__).resolve().parent.parent

DATA_RAW_DIR = BASE_DIR / "데이터" / "데이터-1차 정제"
OUTPUT_INVENTORY = BASE_DIR / "outputs" / "inventory"
OUTPUT_LOGS = BASE_DIR / "outputs" / "logs"
DATA_INTERMEDIATE = BASE_DIR / "data_intermediate"

# scripts 폴더를 sys.path에 추가 (utils_region import용)
sys.path.insert(0, str(BASE_DIR / "scripts"))
from utils_region import (
    normalize_region_name,
    detect_region_columns,
    standardize_sig_cd,
    build_sig_cd_map,
)

# ─────────────────────────────────────────────
# 로거 설정
# ─────────────────────────────────────────────
LOG_FILE = OUTPUT_LOGS / "preprocess_log.txt"
OUTPUT_LOGS.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# 분석 관련 핵심 키워드 목록
# ─────────────────────────────────────────────
ANALYSIS_KEYWORDS = [
    "당뇨", "수진", "진료", "요양", "의료",
    "고용률", "취업자", "고용", "실업", "경제활동",
    "인구", "인구밀도", "평균나이", "연령",
    "사업체", "종사자",
    "편의점", "배달", "음식", "외식",
    "카드", "소비", "매출",
    "GRDP", "지역내총생산",
    "체육", "시설",
]


# ─────────────────────────────────────────────
# 유틸 함수들
# ─────────────────────────────────────────────

def try_read_csv(filepath: Path) -> tuple[pd.DataFrame | None, str]:
    """
    CSV 파일을 다양한 인코딩으로 시도하며 읽습니다.

    Returns
    -------
    (DataFrame 또는 None, 성공한 인코딩 문자열)
    """
    for enc in ["utf-8", "utf-8-sig", "cp949", "euc-kr"]:
        try:
            df = pd.read_csv(filepath, encoding=enc, low_memory=False)
            return df, enc
        except Exception:
            continue
    return None, "실패"


def try_read_excel(filepath: Path, sheet_name=None) -> tuple[pd.DataFrame | None, str]:
    """
    Excel 파일을 읽습니다. sheet_name=None이면 첫 번째 시트 사용.

    Returns
    -------
    (DataFrame 또는 None, 시트명)
    """
    try:
        xl = pd.ExcelFile(filepath)
        sheets = xl.sheet_names
        target = sheet_name if sheet_name in sheets else sheets[0]
        df = xl.parse(target)
        return df, target
    except Exception:
        return None, "실패"


def count_missing(df: pd.DataFrame) -> int:
    """DataFrame 전체의 결측치 개수를 반환합니다."""
    return int(df.isna().sum().sum())


def to_numeric_safe(series: pd.Series) -> pd.Series:
    """
    쉼표 포함 숫자 문자열('9,355,332')도 처리하는 숫자 변환 함수입니다.
    변환 실패 시 NaN을 반환합니다.
    """
    cleaned = series.astype(str).str.replace(",", "", regex=False).str.strip()
    return pd.to_numeric(cleaned, errors="coerce")


def detect_time_columns(df: pd.DataFrame) -> list[str]:
    """
    연도·기간 관련 컬럼을 탐지합니다.
    예) '2022', '2022년', '2022.1/2', '기준연도', 'year'
    """
    time_cols = []
    pattern = re.compile(r"^(19|20)\d{2}")
    for col in df.columns:
        col_str = str(col)
        if pattern.match(col_str):
            time_cols.append(col_str)
        elif any(kw in col_str for kw in ["연도", "년도", "기준", "year", "반기", "분기", "월"]):
            time_cols.append(col_str)
    return time_cols


def detect_analysis_columns(df: pd.DataFrame) -> list[str]:
    """ANALYSIS_KEYWORDS 중 하나라도 포함된 컬럼명을 반환합니다."""
    result = []
    for col in df.columns:
        col_lower = str(col)
        if any(kw in col_lower for kw in ANALYSIS_KEYWORDS):
            result.append(col)
    return result


def detect_region_unit(df: pd.DataFrame, region_info: dict) -> str:
    """
    지역 단위를 추측합니다: 시도 / 시군구 / 읍면동 / 집계구 / 알수없음
    """
    # 컬럼명 기반 추정
    all_cols = " ".join(str(c) for c in df.columns)
    if "읍면동" in all_cols or "EMD" in all_cols:
        return "읍면동"
    if "집계구" in all_cols:
        return "집계구"
    if region_info.get("sigungu_col") or "시군구" in all_cols:
        return "시군구"
    if region_info.get("sido_col") or "시도" in all_cols:
        return "시도"

    # 데이터 값 기반 추정 (행 수 기준)
    nrow = len(df)
    if nrow <= 17:
        return "시도"
    if 17 < nrow <= 260:
        return "시군구"
    if nrow > 260:
        return "읍면동이상"

    return "알수없음"


# ─────────────────────────────────────────────
# 파일별 처리 함수들
# ─────────────────────────────────────────────

def process_population(filepath: Path, long_records: list, region_cands: list) -> dict:
    """
    202212_202312_연령별인구현황_연간.csv 처리
    - 행정구역 컬럼에서 지역명 표준화
    - wide → long 변환 (연령구간별 인구)
    """
    logger.info(f"처리 시작: {filepath.name}")
    info = {"file": filepath.name, "status": "실패"}

    try:
        df, enc = try_read_csv(filepath)
        if df is None:
            raise ValueError("모든 인코딩 실패")

        info["encoding"] = enc
        info["rows"] = len(df)
        info["cols"] = len(df.columns)
        info["missing"] = count_missing(df)
        info["columns_preview"] = str(list(df.columns[:8]))

        region_info = detect_region_columns(df)
        info["region_unit"] = detect_region_unit(df, region_info)
        info["merge_key"] = region_info.get("region_col") or "행정구역"
        info["time_columns"] = str(detect_time_columns(df))
        info["analysis_cols"] = str(detect_analysis_columns(df))
        info["has_sig_cd"] = bool(region_info.get("sig_cd_col"))
        info["source_type"] = "인구 (연령별)"
        info["status"] = "성공"

        # 지역 후보 수집
        region_col = region_info.get("region_col") or "행정구역"
        if region_col in df.columns:
            for v in df[region_col].dropna().unique():
                parsed = normalize_region_name(str(v))
                region_cands.append({
                    "source_file": filepath.name,
                    "raw_value": v,
                    "sido": parsed["sido"],
                    "sigungu": parsed["sigungu"],
                    "full_name": parsed["full_name"],
                    "region_col": region_col,
                })

        # wide → long 변환
        # 연령 관련 value 컬럼만 추출 (총인구수 등)
        id_cols = [region_col] if region_col in df.columns else []
        year_pattern = re.compile(r"^(\d{4})년_")
        value_cols = [c for c in df.columns if year_pattern.match(str(c))]

        if id_cols and value_cols:
            df_sub = df[id_cols + value_cols].copy()
            df_melted = df_sub.melt(id_vars=id_cols, var_name="raw_period", value_name="value")
            df_melted["year"] = df_melted["raw_period"].str.extract(r"^(\d{4})")[0]
            df_melted["variable_name"] = df_melted["raw_period"].str.replace(
                r"^\d{4}년_", "", regex=True
            )
            df_melted["period"] = "연간"

            parsed_regions = df_melted[region_col].apply(
                lambda x: normalize_region_name(str(x))
            )
            df_melted["SIG_KOR"] = parsed_regions.apply(lambda d: d["full_name"])
            df_melted["SIG_CD"] = ""
            df_melted["source_file"] = filepath.name
            df_melted["value"] = to_numeric_safe(df_melted["value"])

            long_records.append(
                df_melted[["SIG_CD", "SIG_KOR", "year", "period",
                           "variable_name", "value", "source_file"]]
            )
            logger.info(f"  → long format {len(df_melted)}행 생성")

    except Exception as e:
        info["status"] = f"오류: {e}"
        logger.error(f"  오류 발생: {e}\n{traceback.format_exc()}")

    return info


def process_grdp(filepath: Path, long_records: list, region_cands: list) -> dict:
    """
    GRDP_시_군_구_*.csv 처리
    - 행정구역별(1)=시도, 행정구역별(2)=시군구
    - wide(연도 컬럼) → long 변환
    """
    logger.info(f"처리 시작: {filepath.name}")
    info = {"file": filepath.name, "status": "실패"}

    try:
        df, enc = try_read_csv(filepath)
        if df is None:
            raise ValueError("모든 인코딩 실패")

        info["encoding"] = enc
        info["rows"] = len(df)
        info["cols"] = len(df.columns)
        info["missing"] = count_missing(df)
        info["columns_preview"] = str(list(df.columns[:8]))

        region_info = detect_region_columns(df)
        info["region_unit"] = "시군구"
        info["merge_key"] = "행정구역별(1)+행정구역별(2)"
        info["time_columns"] = str(detect_time_columns(df))
        info["analysis_cols"] = str(detect_analysis_columns(df))
        info["has_sig_cd"] = False
        info["source_type"] = "GRDP"
        info["status"] = "성공"

        # 지역 후보
        sido_col = "행정구역별(1)"
        sigungu_col = "행정구역별(2)"
        if sido_col in df.columns and sigungu_col in df.columns:
            for _, row in df[[sido_col, sigungu_col]].dropna().drop_duplicates().iterrows():
                sido_val = str(row[sido_col]).strip()
                sig_val = str(row[sigungu_col]).strip()
                if sido_val and sig_val:
                    region_cands.append({
                        "source_file": filepath.name,
                        "raw_value": f"{sido_val} {sig_val}",
                        "sido": sido_val,
                        "sigungu": sig_val,
                        "full_name": f"{sido_val} {sig_val}",
                        "region_col": "행정구역별(1)+행정구역별(2)",
                    })

        # wide → long (연도 컬럼 감지)
        year_cols = [c for c in df.columns if re.match(r"^\d{4}$", str(c))]
        if year_cols and sido_col in df.columns:
            id_cols = [c for c in [sido_col, sigungu_col] if c in df.columns]
            df_sub = df[id_cols + year_cols].copy()
            df_melted = df_sub.melt(id_vars=id_cols, var_name="year", value_name="value")
            df_melted["SIG_KOR"] = (
                df_melted[sido_col].astype(str) + " " + df_melted[sigungu_col].astype(str)
            ).str.strip()
            df_melted["SIG_CD"] = ""
            df_melted["period"] = "연간"
            df_melted["variable_name"] = "GRDP"
            df_melted["source_file"] = filepath.name
            df_melted["value"] = to_numeric_safe(df_melted["value"])

            long_records.append(
                df_melted[["SIG_CD", "SIG_KOR", "year", "period",
                           "variable_name", "value", "source_file"]]
            )
            logger.info(f"  → long format {len(df_melted)}행 생성")

    except Exception as e:
        info["status"] = f"오류: {e}"
        logger.error(f"  오류 발생: {e}\n{traceback.format_exc()}")

    return info


def process_employment(filepath: Path, long_records: list, region_cands: list) -> dict:
    """
    지역별고용조사.csv 처리
    - 행정구역별, 연령별, 항목 컬럼 보유
    - 반기(2022.1/2, 2022.2/2 등) → long 변환
    """
    logger.info(f"처리 시작: {filepath.name}")
    info = {"file": filepath.name, "status": "실패"}

    try:
        df, enc = try_read_csv(filepath)
        if df is None:
            raise ValueError("모든 인코딩 실패")

        info["encoding"] = enc
        info["rows"] = len(df)
        info["cols"] = len(df.columns)
        info["missing"] = count_missing(df)
        info["columns_preview"] = str(list(df.columns[:10]))

        region_info = detect_region_columns(df)
        info["region_unit"] = detect_region_unit(df, region_info)
        info["merge_key"] = "행정구역별"
        info["time_columns"] = str(detect_time_columns(df))
        info["analysis_cols"] = str(detect_analysis_columns(df))
        info["has_sig_cd"] = False
        info["source_type"] = "지역별 고용조사"
        info["status"] = "성공"

        # 지역 후보
        region_col = "행정구역별"
        if region_col in df.columns:
            for v in df[region_col].dropna().unique():
                parsed = normalize_region_name(str(v))
                region_cands.append({
                    "source_file": filepath.name,
                    "raw_value": v,
                    "sido": parsed["sido"],
                    "sigungu": parsed["sigungu"],
                    "full_name": parsed["full_name"],
                    "region_col": region_col,
                })

        # wide → long (반기 컬럼: '2022.1/2', '2022.2/2' 형태)
        period_cols = [c for c in df.columns if re.match(r"^\d{4}\.\d/\d$", str(c))]
        id_cols = [c for c in ["행정구역별", "연령별", "항목"] if c in df.columns]

        if period_cols and id_cols:
            df_sub = df[id_cols + period_cols].copy()
            df_melted = df_sub.melt(id_vars=id_cols, var_name="raw_period", value_name="value")

            # '2022.1/2' → year='2022', period='상반기'
            def parse_period(s):
                m = re.match(r"^(\d{4})\.(\d)/\d$", str(s))
                if m:
                    half = "상반기" if m.group(2) == "1" else "하반기"
                    return m.group(1), half
                return "", s

            df_melted[["year", "period"]] = pd.DataFrame(
                df_melted["raw_period"].apply(parse_period).tolist(),
                index=df_melted.index,
            )
            df_melted["variable_name"] = df_melted.get("항목", "고용조사").astype(str)
            df_melted["SIG_KOR"] = df_melted[region_col].apply(
                lambda x: normalize_region_name(str(x))["full_name"]
            ) if region_col in df_melted.columns else ""
            df_melted["SIG_CD"] = ""
            df_melted["source_file"] = filepath.name
            df_melted["value"] = to_numeric_safe(df_melted["value"])

            long_records.append(
                df_melted[["SIG_CD", "SIG_KOR", "year", "period",
                           "variable_name", "value", "source_file"]]
            )
            logger.info(f"  → long format {len(df_melted)}행 생성")

    except Exception as e:
        info["status"] = f"오류: {e}"
        logger.error(f"  오류 발생: {e}\n{traceback.format_exc()}")

    return info


def process_diabetes_excel(filepath: Path, long_records: list, region_cands: list) -> dict:
    """
    지역별 당뇨병 진료현황 Excel 처리
    - '시군구별' 시트 활용
    - 멀티 헤더 정리 후 wide → long 변환
    """
    logger.info(f"처리 시작: {filepath.name}")
    info = {"file": filepath.name, "status": "실패"}

    try:
        xl = pd.ExcelFile(filepath)
        target_sheet = "시군구별"
        if target_sheet not in xl.sheet_names:
            target_sheet = xl.sheet_names[0]

        # 헤더가 4~5행에 걸쳐 있으므로 raw로 읽고 수동 정리
        df_raw = xl.parse(target_sheet, header=None)

        # 헤더 구조: 연도 행(4번째) + 변수명 행(5번째) + 데이터(6번째~)
        # 파일에 따라 위치가 다를 수 있으므로 패턴으로 탐지
        year_row = None
        var_row = None
        for i, row in df_raw.iterrows():
            row_vals = [str(v) for v in row.values if pd.notna(v)]
            # 연도 패턴: '2019년', '2020년' 등 포함 행
            if any(re.match(r"^\d{4}년?$", v) for v in row_vals):
                year_row = i
            # 변수명 패턴: '요양급여비용' 포함 행 (연도행 바로 다음)
            if "요양급여비용" in row_vals or "환자수" in row_vals:
                var_row = i
                break

        # fallback
        if year_row is None and var_row is None:
            for i, row in df_raw.iterrows():
                if "시도" in row.values:
                    year_row = i
                    var_row = i + 1
                    break

        if year_row is None:
            raise ValueError("헤더 행을 찾을 수 없음")

        data_row = (var_row or year_row) + 1

        # 연도 값 가져오기
        years_raw = df_raw.iloc[year_row].tolist()
        vars_raw = df_raw.iloc[var_row].tolist() if var_row is not None else [""] * len(years_raw)

        # 열 인덱스별 (year, variable) 매핑 구성
        col_labels = []
        current_year = None
        for yr, vr in zip(years_raw, vars_raw):
            yr_str = str(yr).replace("년", "").strip() if pd.notna(yr) else ""
            if yr_str.isdigit() and len(yr_str) == 4:
                current_year = yr_str
            col_labels.append((current_year, str(vr) if pd.notna(vr) else ""))

        # 실제 데이터 부분
        df_data = df_raw.iloc[data_row:].reset_index(drop=True)
        df_data.columns = range(len(df_data.columns))

        # 시도·시군구 열 인덱스 (일반적으로 0, 1)
        sido_idx = 0
        sig_idx = 1

        info["encoding"] = "xlsx"
        info["rows"] = len(df_data)
        info["cols"] = len(df_data.columns)
        info["missing"] = count_missing(df_data)
        info["columns_preview"] = str([lb for lb in col_labels[:8]])
        info["region_unit"] = "시군구"
        info["merge_key"] = "시도+시군구"
        info["has_sig_cd"] = False
        info["source_type"] = "당뇨병 진료현황"
        info["status"] = "성공"

        # 지역 후보 수집
        for _, row in df_data.iterrows():
            sido_v = str(row.get(sido_idx, "")).strip()
            sig_v = str(row.get(sig_idx, "")).strip()
            if sido_v and sig_v and sido_v != "nan" and sig_v != "nan":
                region_cands.append({
                    "source_file": filepath.name,
                    "raw_value": f"{sido_v} {sig_v}",
                    "sido": sido_v,
                    "sigungu": sig_v,
                    "full_name": f"{sido_v} {sig_v}",
                    "region_col": "시도+시군구",
                })

        # wide → long
        rows_long = []
        for _, row in df_data.iterrows():
            sido_v = str(row.get(sido_idx, "")).strip()
            sig_v = str(row.get(sig_idx, "")).strip()
            if not sido_v or sido_v == "nan":
                continue
            for col_idx, (yr, var_nm) in enumerate(col_labels):
                if col_idx <= sig_idx:
                    continue
                if yr is None or not var_nm or var_nm in {"nan", ""}:
                    continue
                val = row.get(col_idx)
                rows_long.append({
                    "SIG_CD": "",
                    "SIG_KOR": f"{sido_v} {sig_v}",
                    "year": yr,
                    "period": "연간",
                    "variable_name": var_nm,
                    "value": to_numeric_safe(pd.Series([val])).iloc[0],
                    "source_file": filepath.name,
                })

        if rows_long:
            df_long = pd.DataFrame(rows_long)
            info["time_columns"] = str(sorted(df_long["year"].dropna().unique().tolist()))
            info["analysis_cols"] = str(df_long["variable_name"].unique().tolist())
            long_records.append(df_long)
            logger.info(f"  → long format {len(df_long)}행 생성")

    except Exception as e:
        info["status"] = f"오류: {e}"
        logger.error(f"  오류 발생: {e}\n{traceback.format_exc()}")

    return info


def process_medical_institutions(filepath: Path, long_records: list, region_cands: list) -> dict:
    """
    시군구별 요양기관 현황 CSV 처리 (지역별 분할된 4개 파일 모두 동일 처리)
    - 시군구별(1)=시도, 시군구별(2)=시군구
    - wide(연도.기관유형) → long 변환
    """
    logger.info(f"처리 시작: {filepath.name}")
    info = {"file": filepath.name, "status": "실패"}

    try:
        df, enc = try_read_csv(filepath)
        if df is None:
            raise ValueError("모든 인코딩 실패")

        info["encoding"] = enc
        info["rows"] = len(df)
        info["cols"] = len(df.columns)
        info["missing"] = count_missing(df)
        info["columns_preview"] = str(list(df.columns[:8]))

        region_info = detect_region_columns(df)
        info["region_unit"] = "시군구"
        info["merge_key"] = "시군구별(1)+시군구별(2)"
        info["has_sig_cd"] = False
        info["source_type"] = "요양기관 현황"
        info["status"] = "성공"

        sido_col = "시군구별(1)"
        sig_col = "시군구별(2)"

        # 지역 후보
        if sido_col in df.columns and sig_col in df.columns:
            for _, row in df[[sido_col, sig_col]].dropna().drop_duplicates().iterrows():
                sido_v = str(row[sido_col]).strip()
                sig_v = str(row[sig_col]).strip()
                if sido_v and sig_v:
                    region_cands.append({
                        "source_file": filepath.name,
                        "raw_value": f"{sido_v} {sig_v}",
                        "sido": sido_v,
                        "sigungu": sig_v,
                        "full_name": f"{sido_v} {sig_v}",
                        "region_col": "시군구별(1)+시군구별(2)",
                    })

        # wide → long
        # 컬럼명 패턴: '2022', '2022.1', '2022.2', ... (연도.유형번호)
        id_cols = [c for c in [sido_col, sig_col] if c in df.columns]
        value_cols = [
            c for c in df.columns
            if re.match(r"^\d{4}(\.?\d+)?$", str(c)) and c not in id_cols
        ]

        time_cols = detect_time_columns(df)
        info["time_columns"] = str(time_cols)
        info["analysis_cols"] = str(detect_analysis_columns(df))

        if id_cols and value_cols:
            df_sub = df[id_cols + value_cols].copy()
            df_melted = df_sub.melt(id_vars=id_cols, var_name="raw_col", value_name="value")
            df_melted["year"] = df_melted["raw_col"].str.extract(r"^(\d{4})")[0]
            df_melted["variable_name"] = "요양기관수_" + df_melted["raw_col"].astype(str)
            df_melted["period"] = "연간"
            df_melted["SIG_KOR"] = (
                df_melted[sido_col].astype(str) + " " + df_melted[sig_col].astype(str)
            ).str.strip()
            df_melted["SIG_CD"] = ""
            df_melted["source_file"] = filepath.name
            df_melted["value"] = to_numeric_safe(df_melted["value"])

            long_records.append(
                df_melted[["SIG_CD", "SIG_KOR", "year", "period",
                           "variable_name", "value", "source_file"]]
            )
            logger.info(f"  → long format {len(df_melted)}행 생성")

    except Exception as e:
        info["status"] = f"오류: {e}"
        logger.error(f"  오류 발생: {e}\n{traceback.format_exc()}")

    return info


def process_sports_facilities(filepath: Path, long_records: list, region_cands: list) -> dict:
    """
    전국체육시설 현황(표준데이터).csv 처리
    - 시도, 시군구 컬럼 존재 (개별 시설 단위 데이터)
    - 시군구별 시설 수 집계 후 long format 생성
    """
    logger.info(f"처리 시작: {filepath.name}")
    info = {"file": filepath.name, "status": "실패"}

    try:
        df, enc = try_read_csv(filepath)
        if df is None:
            raise ValueError("모든 인코딩 실패")

        info["encoding"] = enc
        info["rows"] = len(df)
        info["cols"] = len(df.columns)
        info["missing"] = count_missing(df)
        info["columns_preview"] = str(list(df.columns[:10]))

        region_info = detect_region_columns(df)
        info["region_unit"] = "시군구"
        info["merge_key"] = "시도+시군구"
        info["has_sig_cd"] = False
        info["time_columns"] = "없음 (데이터 기준시점 확인 필요)"
        info["analysis_cols"] = str(detect_analysis_columns(df))
        info["source_type"] = "체육시설 현황"
        info["status"] = "성공"

        # 지역 후보
        if "시도" in df.columns and "시군구" in df.columns:
            for _, row in df[["시도", "시군구"]].dropna().drop_duplicates().iterrows():
                region_cands.append({
                    "source_file": filepath.name,
                    "raw_value": f"{row['시도']} {row['시군구']}",
                    "sido": str(row["시도"]).strip(),
                    "sigungu": str(row["시군구"]).strip(),
                    "full_name": f"{str(row['시도']).strip()} {str(row['시군구']).strip()}",
                    "region_col": "시도+시군구",
                })

            # 시군구별 시설 수 집계
            agg = (
                df.groupby(["시도", "시군구"])
                .size()
                .reset_index(name="value")
            )
            agg["SIG_KOR"] = agg["시도"] + " " + agg["시군구"]
            agg["SIG_CD"] = ""
            agg["year"] = "미상"
            agg["period"] = "시점"
            agg["variable_name"] = "체육시설수"
            agg["source_file"] = filepath.name
            long_records.append(
                agg[["SIG_CD", "SIG_KOR", "year", "period", "variable_name", "value", "source_file"]]
            )
            logger.info(f"  → long format {len(agg)}행 생성 (시군구별 집계)")

    except Exception as e:
        info["status"] = f"오류: {e}"
        logger.error(f"  오류 발생: {e}\n{traceback.format_exc()}")

    return info


def process_economically_active_survey(
    filepath: Path, long_records: list, region_cands: list, period_label: str
) -> dict:
    """
    경제활동인구조사 상반기/하반기 마이크로데이터 처리
    - 개인 단위 데이터 → 시군구별 집계
    - 4자리_행정구역시군구코드 컬럼 활용 (SIG_CD 기준)
    - 청년(19~34세) 취업 여부 집계

    Parameters
    ----------
    period_label : str   '상반기' 또는 '하반기'
    """
    logger.info(f"처리 시작: {filepath.name}")
    info = {"file": filepath.name, "status": "실패"}

    try:
        df, enc = try_read_csv(filepath)
        if df is None:
            raise ValueError("모든 인코딩 실패")

        info["encoding"] = enc
        info["rows"] = len(df)
        info["cols"] = len(df.columns)
        info["missing"] = count_missing(df)
        info["columns_preview"] = str(list(df.columns[:10]))

        # 연도 추출 (파일명에서)
        year_match = re.search(r"(\d{4})", filepath.stem)
        year = year_match.group(1) if year_match else "미상"

        # 상반기/하반기 컬럼명 차이 대응
        # 상반기: '4자리_행정구역시군구코드', 하반기: '행정구역코드'
        sig_cd_candidates = ["4자리_행정구역시군구코드", "행정구역코드", "사업체직장소재지_행정구역코드"]
        sig_cd_col = next((c for c in sig_cd_candidates if c in df.columns), None)

        region_info = detect_region_columns(df)
        info["region_unit"] = "시군구"
        info["merge_key"] = sig_cd_col if sig_cd_col else "없음"
        info["has_sig_cd"] = bool(sig_cd_col)
        info["time_columns"] = str(["조사연월"])
        info["analysis_cols"] = str(detect_analysis_columns(df))
        info["source_type"] = f"경제활동인구조사 {period_label}"
        info["status"] = "성공"

        if not sig_cd_col:
            logger.warning(f"  SIG_CD 컬럼 없음: {filepath.name}")
            return info

        # 청년 정의: 만연령 19~34세
        df["is_youth"] = df["만연령"].between(19, 34)

        # 취업 여부 컬럼: 상반기=경제활동인구상태코드, 하반기=경제활동구분코드
        employed_col_candidates = ["경제활동인구상태코드", "경제활동구분코드", "조사대상주간_수입목적종사여부"]
        employed_col = next((c for c in employed_col_candidates if c in df.columns), None)

        # SIG_CD 표준화
        df["SIG_CD"] = df[sig_cd_col].apply(standardize_sig_cd)

        # 청년 취업자 수 집계
        if employed_col:
            youth_df = df[df["is_youth"]].copy()
            agg = (
                youth_df.groupby("SIG_CD")
                .agg(
                    청년_취업자수=pd.NamedAgg(
                        column=employed_col,
                        aggfunc=lambda x: (x == 1).sum()
                    ),
                    청년_총인원=pd.NamedAgg(column=employed_col, aggfunc="count"),
                )
                .reset_index()
            )

            rows_long = []
            for _, row in agg.iterrows():
                for var_nm, val in [
                    ("청년_취업자수", row["청년_취업자수"]),
                    ("청년_총인원", row["청년_총인원"]),
                ]:
                    rows_long.append({
                        "SIG_CD": row["SIG_CD"],
                        "SIG_KOR": "",
                        "year": year,
                        "period": period_label,
                        "variable_name": var_nm,
                        "value": val,
                        "source_file": filepath.name,
                    })

            if rows_long:
                df_long = pd.DataFrame(rows_long)
                long_records.append(df_long)
                logger.info(f"  → long format {len(df_long)}행 생성 (청년 취업자 집계)")

        # 지역 후보 (SIG_CD 목록)
        for cd in df["SIG_CD"].dropna().unique():
            if cd:
                region_cands.append({
                    "source_file": filepath.name,
                    "raw_value": cd,
                    "sido": "",
                    "sigungu": "",
                    "full_name": "",
                    "region_col": sig_cd_col,
                })

    except Exception as e:
        info["status"] = f"오류: {e}"
        logger.error(f"  오류 발생: {e}\n{traceback.format_exc()}")

    return info


# ─────────────────────────────────────────────
# 변수 후보 탐색
# ─────────────────────────────────────────────

def find_variable_candidates(inventory: list[dict]) -> pd.DataFrame:
    """
    inventory 목록에서 분석 관련 변수 후보를 정리합니다.

    Returns
    -------
    pd.DataFrame   variable_candidates 테이블
    """
    rows = []
    for item in inventory:
        analysis_cols_str = item.get("analysis_cols", "")
        if not analysis_cols_str or analysis_cols_str in {"[]", "없음"}:
            continue
        # 문자열에서 컬럼명 추출
        cols_str = analysis_cols_str.strip("[]").replace("'", "")
        col_list = [c.strip() for c in cols_str.split(",") if c.strip()]
        for col in col_list:
            category = "기타"
            for kw in ANALYSIS_KEYWORDS:
                if kw in col:
                    category = kw
                    break
            rows.append({
                "source_file": item.get("file", ""),
                "column_name": col,
                "category": category,
                "source_type": item.get("source_type", ""),
                "region_unit": item.get("region_unit", ""),
                "has_sig_cd": item.get("has_sig_cd", False),
            })
    return pd.DataFrame(rows)


# ─────────────────────────────────────────────
# 공간분석 준비 (geopandas)
# ─────────────────────────────────────────────

def prepare_spatial_data(base_dir: Path) -> str:
    """
    Shapefile 또는 GeoJSON을 탐색하고 clean_boundary 파일로 저장합니다.
    파일이 없으면 안내 메시지만 반환합니다.

    Returns
    -------
    str   처리 결과 메시지
    """
    logger.info("공간 데이터 탐색 시작")

    # shapefile/geojson 탐색
    shp_files = list(base_dir.rglob("*.shp"))
    geojson_files = list(base_dir.rglob("*.geojson")) + list(base_dir.rglob("*.json"))

    if not shp_files and not geojson_files:
        msg = "Shapefile/GeoJSON 없음 - 필요 시 SGIS 또는 행정안전부에서 다운로드 필요"
        logger.warning(msg)
        return msg

    try:
        import geopandas as gpd

        target = shp_files[0] if shp_files else geojson_files[0]
        gdf = gpd.read_file(str(target))
        logger.info(f"  공간 데이터 로드: {target.name}, 행={len(gdf)}, 컬럼={list(gdf.columns)}")

        # SIG_CD 컬럼 확인
        sig_cols = [c for c in gdf.columns if "SIG_CD" in c.upper() or "SIGUNGU_CD" in c.upper()]
        if not sig_cols:
            logger.warning("  SIG_CD 컬럼 없음 - 수동 확인 필요")
        else:
            gdf["SIG_CD"] = gdf[sig_cols[0]].apply(standardize_sig_cd)
            logger.info(f"  SIG_CD 컬럼: {sig_cols[0]}")

        # 저장
        out_path = base_dir / "data_clean" / "clean_boundary.gpkg"
        gdf.to_file(str(out_path), driver="GPKG")
        logger.info(f"  → {out_path} 저장 완료")
        return f"성공: {out_path}"

    except ImportError:
        msg = "geopandas 미설치 - 'pip install geopandas' 실행 후 재시도"
        logger.warning(msg)
        return msg
    except Exception as e:
        msg = f"공간 데이터 처리 오류: {e}"
        logger.error(msg)
        return msg


def write_spatial_weight_template(scripts_dir: Path):
    """
    libpysal 공간가중치행렬 코드 템플릿을 생성합니다.
    (실제 계산은 아직 하지 않고 코드만 준비)
    """
    template = '''"""
spatial_weight_template.py
==========================
libpysal Queen contiguity 공간가중치행렬 계산 템플릿

실행 전 필요 패키지:
    pip install geopandas libpysal esda

사용 방법:
    python scripts/spatial_weight_template.py
"""

import geopandas as gpd
import libpysal
from libpysal.weights import Queen
import numpy as np
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# ── 1. 경계 데이터 로드 ──
gdf = gpd.read_file(str(BASE_DIR / "data_clean" / "clean_boundary.gpkg"))
print(f"경계 데이터 로드: {len(gdf)}개 지역")

# ── 2. SIG_CD 기준으로 정렬 (중요: 가중치 행렬과 데이터 순서 일치) ──
gdf = gdf.sort_values("SIG_CD").reset_index(drop=True)

# ── 3. Queen contiguity 공간가중치행렬 생성 ──
#    Queen: 꼭짓점만 맞닿아도 인접으로 처리 (Rook는 변만 인접)
W = Queen.from_dataframe(gdf, use_index=False)

# ── 4. 행 표준화 (각 행의 합 = 1) ──
W.transform = "R"
print(f"공간가중치행렬 생성 완료: {W.n}개 지역, 평균 인접수={W.mean_neighbors:.2f}")

# ── 5. (선택) 분석 데이터와 결합 ──
# analysis_df = pd.read_csv(BASE_DIR / "data_intermediate" / "standardized_long_format.csv")
# 주의: analysis_df의 행 순서가 gdf.SIG_CD 순서와 일치해야 함

# ── 6. (선택) Moran's I 공간자기상관 검정 ──
# from esda.moran import Moran
# y = analysis_df["value"].values
# moran = Moran(y, W)
# print(f"Moran's I = {moran.I:.4f}, p-value = {moran.p_sim:.4f}")
'''

    out_path = scripts_dir / "spatial_weight_template.py"
    out_path.write_text(template, encoding="utf-8")
    logger.info(f"공간가중치 템플릿 저장: {out_path}")


# ─────────────────────────────────────────────
# SDC placeholder
# ─────────────────────────────────────────────

def create_sdc_placeholder(base_dir: Path):
    """
    SDC 방문센터 민간 데이터 수령 후 merge를 위한
    폴더 및 template 파일을 생성합니다.
    """
    sdc_dir = base_dir / "data_raw" / "sdc_private"
    sdc_dir.mkdir(parents=True, exist_ok=True)

    readme = """\
# SDC 방문센터 민간 데이터 Placeholder
==============================================

## 이 폴더는 SDC(통계데이터센터) 방문센터에서 수령한 민간·제한 데이터를 보관합니다.

## 예상 데이터 목록
| 데이터명 | 예상 파일명 | 기준 컬럼 | 기간 |
|---------|-----------|---------|------|
| 카드소비 데이터 | sdc_card_spending.csv | SIG_CD, year | 2020~2024 |
| 배달앱 주문 데이터 | sdc_delivery_orders.csv | SIG_CD, year | 2020~2024 |
| 편의점 소비 데이터 | sdc_convenience_store.csv | SIG_CD, year | 2020~2024 |
| 음식점 업종별 매출 | sdc_restaurant_sales.csv | SIG_CD, year | 2020~2024 |

## Merge 방법
데이터 수령 후 아래 코드를 실행하세요:
```python
import pandas as pd
from pathlib import Path

BASE_DIR = Path("...")  # 프로젝트 루트

# 기존 표준 데이터
base = pd.read_csv(BASE_DIR / "data_intermediate" / "standardized_long_format.csv")

# SDC 데이터 (예시: 카드소비)
sdc = pd.read_csv(BASE_DIR / "data_raw" / "sdc_private" / "sdc_card_spending.csv")
sdc["SIG_CD"] = sdc["SIG_CD"].astype(str).str.zfill(5)
sdc["year"] = sdc["year"].astype(str)

# Long format으로 변환 (필요 시)
# sdc_long = sdc.melt(id_vars=["SIG_CD", "year"], var_name="variable_name", value_name="value")
# sdc_long["source_file"] = "sdc_card_spending.csv"

# 병합
merged = pd.merge(base, sdc, on=["SIG_CD", "year"], how="left")
```
"""

    (sdc_dir / "README_SDC.md").write_text(readme, encoding="utf-8")

    # merge template CSV
    template_df = pd.DataFrame(
        columns=["SIG_CD", "SIG_KOR", "year", "period", "variable_name", "value", "source_file"]
    )
    template_df.to_csv(sdc_dir / "sdc_merge_template.csv", index=False, encoding="utf-8-sig")

    logger.info(f"SDC placeholder 생성: {sdc_dir}")


# ─────────────────────────────────────────────
# 메인 실행
# ─────────────────────────────────────────────

def main():
    logger.info("=" * 60)
    logger.info(f"전처리 파이프라인 시작: {datetime.now()}")
    logger.info(f"데이터 경로: {DATA_RAW_DIR}")
    logger.info("=" * 60)

    OUTPUT_INVENTORY.mkdir(parents=True, exist_ok=True)
    DATA_INTERMEDIATE.mkdir(parents=True, exist_ok=True)

    inventory: list[dict] = []
    long_records: list[pd.DataFrame] = []
    region_cands: list[dict] = []

    # ── 파일별 처리 ──────────────────────────────────

    # 1. 연령별 인구현황
    try:
        info = process_population(
            DATA_RAW_DIR / "202212_202312_연령별인구현황_연간.csv",
            long_records, region_cands,
        )
        inventory.append(info)
    except Exception as e:
        logger.error(f"인구 파일 처리 실패: {e}")

    # 2. GRDP
    try:
        grdp_files = list(DATA_RAW_DIR.glob("GRDP*.csv"))
        for f in grdp_files:
            info = process_grdp(f, long_records, region_cands)
            inventory.append(info)
    except Exception as e:
        logger.error(f"GRDP 파일 처리 실패: {e}")

    # 3. 지역별 고용조사
    try:
        info = process_employment(
            DATA_RAW_DIR / "지역별고용조사.csv",
            long_records, region_cands,
        )
        inventory.append(info)
    except Exception as e:
        logger.error(f"고용조사 파일 처리 실패: {e}")

    # 4. 당뇨병 진료현황 (2개 파일)
    diabetes_dir = DATA_RAW_DIR / "지역별 당뇨병 진료 현황"
    for xlsx_file in sorted(diabetes_dir.glob("*.xlsx")):
        try:
            info = process_diabetes_excel(xlsx_file, long_records, region_cands)
            inventory.append(info)
        except Exception as e:
            logger.error(f"당뇨병 파일 처리 실패: {xlsx_file.name} - {e}")

    # 5. 요양기관 현황 (4개 파일)
    medical_dir = DATA_RAW_DIR / "시군구 별 의료기관 현황"
    for csv_file in sorted(medical_dir.glob("*.csv")):
        try:
            info = process_medical_institutions(csv_file, long_records, region_cands)
            inventory.append(info)
        except Exception as e:
            logger.error(f"의료기관 파일 처리 실패: {csv_file.name} - {e}")

    # 6. 체육시설 현황
    try:
        info = process_sports_facilities(
            DATA_RAW_DIR / "전국체육시설 현황(표준데이터).csv",
            long_records, region_cands,
        )
        inventory.append(info)
    except Exception as e:
        logger.error(f"체육시설 파일 처리 실패: {e}")

    # 7. 경제활동인구조사 상반기
    first_half_dir = DATA_RAW_DIR / "상반기(A형_시군구_대분류)(2021~)_20260506_26517_데이터"
    for csv_file in sorted(first_half_dir.glob("*.csv")):
        try:
            info = process_economically_active_survey(
                csv_file, long_records, region_cands, "상반기"
            )
            inventory.append(info)
        except Exception as e:
            logger.error(f"상반기 파일 처리 실패: {csv_file.name} - {e}")

    # 8. 경제활동인구조사 하반기
    second_half_dir = DATA_RAW_DIR / "하반기(A형_시군구_대분류)(2021~)_20260506_77749_데이터"
    for csv_file in sorted(second_half_dir.glob("*.csv")):
        try:
            info = process_economically_active_survey(
                csv_file, long_records, region_cands, "하반기"
            )
            inventory.append(info)
        except Exception as e:
            logger.error(f"하반기 파일 처리 실패: {csv_file.name} - {e}")

    # ── 결과 저장 ────────────────────────────────────

    # inventory 저장
    df_inventory = pd.DataFrame(inventory)
    inv_path = OUTPUT_INVENTORY / "data_inventory.csv"
    df_inventory.to_csv(inv_path, index=False, encoding="utf-8-sig")
    logger.info(f"\n✓ inventory 저장: {inv_path} ({len(df_inventory)}개 파일)")

    # merge key 보고서
    merge_cols = ["file", "source_type", "region_unit", "has_sig_cd", "merge_key", "status"]
    merge_cols_exist = [c for c in merge_cols if c in df_inventory.columns]
    df_merge = df_inventory[merge_cols_exist].copy()
    merge_path = OUTPUT_INVENTORY / "merge_key_report.csv"
    df_merge.to_csv(merge_path, index=False, encoding="utf-8-sig")
    logger.info(f"✓ merge key 보고서 저장: {merge_path}")

    # 변수 후보
    df_vars = find_variable_candidates(inventory)
    var_path = OUTPUT_INVENTORY / "variable_candidates.csv"
    df_vars.to_csv(var_path, index=False, encoding="utf-8-sig")
    logger.info(f"✓ 변수 후보 저장: {var_path} ({len(df_vars)}개 변수)")

    # long format 통합
    if long_records:
        df_long_all = pd.concat(long_records, ignore_index=True)
        # 기본 정제
        df_long_all["SIG_CD"] = df_long_all["SIG_CD"].astype(str).str.strip()
        df_long_all["year"] = df_long_all["year"].astype(str).str.strip()
        long_path = DATA_INTERMEDIATE / "standardized_long_format.csv"
        df_long_all.to_csv(long_path, index=False, encoding="utf-8-sig")
        logger.info(f"✓ long format 저장: {long_path} ({len(df_long_all):,}행)")
    else:
        logger.warning("long format 데이터 없음")

    # 지역 후보 저장
    if region_cands:
        df_regions = pd.DataFrame(region_cands).drop_duplicates(
            subset=["source_file", "raw_value"]
        )
        reg_path = DATA_INTERMEDIATE / "region_code_candidates.csv"
        df_regions.to_csv(reg_path, index=False, encoding="utf-8-sig")
        logger.info(f"✓ 지역 코드 후보 저장: {reg_path} ({len(df_regions)}개)")

    # 공간분석 준비
    spatial_result = prepare_spatial_data(BASE_DIR)
    logger.info(f"공간 데이터: {spatial_result}")
    write_spatial_weight_template(BASE_DIR / "scripts")

    # SDC placeholder
    create_sdc_placeholder(BASE_DIR)

    logger.info("\n" + "=" * 60)
    logger.info("전처리 파이프라인 완료!")
    logger.info(f"종료 시각: {datetime.now()}")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
