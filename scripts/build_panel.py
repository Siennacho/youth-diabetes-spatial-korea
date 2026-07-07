"""
build_panel.py — Phase 1: 분석 패널 데이터 구축
=================================================

실행:
    python scripts/build_panel.py

생성 파일:
    data_intermediate/sig_cd_master.csv          ← 표준 SIG_CD ↔ 지역명 매핑
    data_intermediate/analysis_panel.csv         ← 분석용 wide format 패널 (★ 핵심)
    outputs/inventory/panel_summary.csv          ← 패널 기초 통계
    outputs/inventory/panel_missing_report.csv   ← 결측치 현황
"""

import sys
import warnings
from pathlib import Path

import pandas as pd
import numpy as np

warnings.filterwarnings("ignore")

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / "scripts"))
from spatial_merge_test import standardize_sig_kor

LONG_CSV   = BASE_DIR / "data_intermediate" / "standardized_long_format.csv"
CENSUS_XLS = BASE_DIR / "데이터" / "데이터-1차 정제" / "센서스 공간정보 지역 코드.xlsx"
OUT_INT    = BASE_DIR / "data_intermediate"
OUT_INV    = BASE_DIR / "outputs" / "inventory"

print("=" * 60)
print("Phase 1: 분석 패널 데이터 구축")
print("=" * 60)


# ────────────────────────────────────────────────────────────
# Step 1. 센서스 지역코드 → SIG_CD 표준 매핑 테이블
# ────────────────────────────────────────────────────────────

def build_sig_master() -> pd.DataFrame:
    """
    센서스 공간정보 지역코드 Excel에서
    SIG_CD ↔ 시도명 ↔ 시군구명 매핑 테이블을 생성합니다.
    2022년~2025년 시트를 통합해 시간에 따른 행정구역 변경도 포함합니다.

    Returns
    -------
    pd.DataFrame  컬럼: SIG_CD(5자리), 시도명칭, 시군구명칭, FULL_NM
    """
    xl = pd.ExcelFile(str(CENSUS_XLS))
    # 2022년 이후 시트만 사용 (분석 대상 연도)
    target_sheets = [s for s in xl.sheet_names if any(
        y in s for y in ["2022", "2023", "2024", "2025"]
    )]
    print(f"  센서스 시트 사용: {target_sheets}")

    frames = []
    for sheet in target_sheets:
        df = xl.parse(sheet, header=1)
        df = df[["시도코드", "시도명칭", "시군구코드", "시군구명칭"]].drop_duplicates()
        df["시도코드_str"] = df["시도코드"].astype(str).str.zfill(2)
        df["시군구코드_str"] = df["시군구코드"].astype(str).str.zfill(3)
        df["SIG_CD"] = df["시도코드_str"] + df["시군구코드_str"]
        frames.append(df)

    master = pd.concat(frames).drop_duplicates(subset="SIG_CD").reset_index(drop=True)
    master["FULL_NM"] = master["시도명칭"] + " " + master["시군구명칭"]
    master = master[["SIG_CD", "시도명칭", "시군구명칭", "FULL_NM"]].sort_values("SIG_CD")

    print(f"  SIG_CD 마스터: {len(master)}개 시군구")
    return master


# ────────────────────────────────────────────────────────────
# Step 2. long format에 SIG_CD 부여
# ────────────────────────────────────────────────────────────

def attach_sig_cd(long: pd.DataFrame, master: pd.DataFrame) -> pd.DataFrame:
    """
    standardized_long_format.csv의 각 행에 표준 SIG_CD를 부여합니다.

    전략:
    1. SIG_CD가 이미 있는 행 (경활조사)
       - 5자리: 그대로 사용
       - 4자리: ×10 변환 (경활 코드 체계: 1101 → 11010)
    2. SIG_KOR만 있는 행 → standardize_sig_kor() → FULL_NM 매칭 → SIG_CD 부여
    """
    master_str = master.copy()
    master_str["SIG_CD"] = master_str["SIG_CD"].astype(str)
    nm2cd = dict(zip(master_str["FULL_NM"], master_str["SIG_CD"]))
    cd_set = set(master_str["SIG_CD"])

    long = long.copy()
    long["SIG_KOR_CLEAN"] = long["SIG_KOR"].apply(
        lambda x: standardize_sig_kor(str(x)) if pd.notna(x) else ""
    )

    def resolve_sig_cd(row):
        existing = str(row["SIG_CD"]).strip() if pd.notna(row["SIG_CD"]) else ""
        if existing and existing not in ("nan", ""):
            # float 형식(1101.0) 처리
            try:
                raw = str(int(float(existing)))
            except ValueError:
                raw = existing

            if len(raw) == 5 and raw.isdigit():
                return raw if raw in cd_set else ""

            # 경활 4자리 → ×10 변환
            if len(raw) == 4 and raw.isdigit():
                converted = str(int(raw) * 10).zfill(5)
                if converted in cd_set:
                    return converted

            return ""

        clean = row["SIG_KOR_CLEAN"]
        if clean and clean in nm2cd:
            return nm2cd[clean]
        return ""

    long["SIG_CD_STD"] = long.apply(resolve_sig_cd, axis=1)

    matched = (long["SIG_CD_STD"] != "").sum()
    total = len(long)
    print(f"  SIG_CD 부여: {matched:,}/{total:,}행 ({matched/total*100:.1f}%)")
    return long


# ────────────────────────────────────────────────────────────
# Step 3. 분석에 필요한 변수 추출 및 연간 집계
# ────────────────────────────────────────────────────────────

# 분석 대상 연도
ANALYSIS_YEARS = ["2022", "2023"]

# 추출할 변수 정의
# (variable_name 패턴, 새 컬럼명, 집계방식)
VAR_SPEC = [
    # ── 종속변수: 당뇨 ──────────────────────────────────────
    ("환자수",           "당뇨_환자수",         "sum"),
    ("요양급여비용",      "당뇨_요양급여비용",    "sum"),
    ("입내원일수",        "당뇨_입내원일수",      "sum"),

    # ── 인구 ─────────────────────────────────────────────────
    ("거주자_총인구수",   "총인구수",            "first"),
    ("거주자_20~24세",   "인구_20_24",          "first"),
    ("거주자_25~29세",   "인구_25_29",          "first"),
    ("거주자_30~34세",   "인구_30_34",          "first"),
    ("거주자_35~39세",   "인구_35_39",          "first"),

    # ── 고용 (시도 수준 → 패널에서는 참고용) ──────────────────
    ("고용률 (%)",       "고용률_참고",          "mean"),
    ("취업자 (천명)",    "취업자수_천명_참고",   "mean"),

    # ── 청년 고용 (경활 시군구) ───────────────────────────────
    ("청년_취업자수",    "청년_취업자수",        "sum"),
    ("청년_총인원",      "청년_총인원",          "sum"),

    # ── 경제 ─────────────────────────────────────────────────
    ("GRDP",            "GRDP",               "first"),
]
# 요양기관수 · 체육시설수는 별도 함수로 처리 (연도·집계 방식이 특수함)


def extract_variable(long: pd.DataFrame, var_name: str,
                     new_col: str, agg: str, year: str) -> pd.DataFrame:
    """
    long format에서 특정 변수·연도를 추출해
    SIG_CD 기준으로 집계한 DataFrame을 반환합니다.
    """
    # variable_name에 var_name이 포함된 행 필터
    mask = long["variable_name"].str.contains(var_name, regex=False, na=False)
    mask &= (long["year"] == year)
    mask &= (long["SIG_CD_STD"] != "")

    sub = long[mask].copy()
    if sub.empty:
        return pd.DataFrame(columns=["SIG_CD", new_col])

    sub["value"] = pd.to_numeric(sub["value"], errors="coerce")

    if agg == "sum":
        result = sub.groupby("SIG_CD_STD")["value"].sum()
    elif agg == "mean":
        result = sub.groupby("SIG_CD_STD")["value"].mean()
    else:
        result = sub.groupby("SIG_CD_STD")["value"].first()

    return result.reset_index().rename(
        columns={"SIG_CD_STD": "SIG_CD", "value": new_col}
    )


def extract_medical_institutions(long: pd.DataFrame, year: str) -> pd.DataFrame:
    """
    요양기관수_YYYY, 요양기관수_YYYY.1 ... 등 세부 의료기관 종류를 모두 합산해
    시군구별 총 요양기관수를 반환합니다.
    """
    prefix = f"요양기관수_{year}"
    mask = long["variable_name"].str.startswith(prefix, na=False)
    mask &= (long["year"] == year)
    mask &= (long["SIG_CD_STD"] != "")

    sub = long[mask].copy()
    if sub.empty:
        return pd.DataFrame(columns=["SIG_CD", "요양기관수"])

    sub["value"] = pd.to_numeric(sub["value"], errors="coerce")
    result = sub.groupby("SIG_CD_STD")["value"].sum()
    return result.reset_index().rename(
        columns={"SIG_CD_STD": "SIG_CD", "value": "요양기관수"}
    )


def extract_sports_facilities(long: pd.DataFrame) -> pd.DataFrame:
    """
    체육시설수는 연도가 '미상'이므로 양쪽 분석 연도에 공통 적용합니다.
    """
    mask = long["variable_name"].str.contains("체육시설수", na=False)
    mask &= (long["SIG_CD_STD"] != "")
    sub = long[mask].copy()
    if sub.empty:
        return pd.DataFrame(columns=["SIG_CD", "체육시설수"])
    sub["value"] = pd.to_numeric(sub["value"], errors="coerce")
    result = sub.groupby("SIG_CD_STD")["value"].sum()
    return result.reset_index().rename(
        columns={"SIG_CD_STD": "SIG_CD", "value": "체육시설수"}
    )


def build_wide_panel(long: pd.DataFrame, master: pd.DataFrame) -> pd.DataFrame:
    """
    SIG_CD × year 기준 wide format 분석 패널을 구축합니다.
    """
    print("\n  wide format 패널 구축 중...")
    sports_df = extract_sports_facilities(long)
    panels = []

    for year in ANALYSIS_YEARS:
        base = master[["SIG_CD", "시도명칭", "시군구명칭", "FULL_NM"]].copy()
        base["year"] = year

        for var_name, new_col, agg in VAR_SPEC:
            extracted = extract_variable(long, var_name, new_col, agg, year)
            if not extracted.empty:
                base = base.merge(extracted, on="SIG_CD", how="left")

        # 요양기관수 (연도별 합산)
        med_df = extract_medical_institutions(long, year)
        if not med_df.empty:
            base = base.merge(med_df, on="SIG_CD", how="left")

        # 체육시설수 (연도 무관)
        if not sports_df.empty:
            base = base.merge(sports_df, on="SIG_CD", how="left")

        panels.append(base)

    panel = pd.concat(panels, ignore_index=True)
    panel = panel.loc[:, ~panel.columns.duplicated()]

    print(f"  패널 shape: {panel.shape}")
    return panel


# ────────────────────────────────────────────────────────────
# Step 4. 파생변수 계산
# ────────────────────────────────────────────────────────────

def add_derived_variables(panel: pd.DataFrame) -> pd.DataFrame:
    """
    분석에 필요한 파생변수를 계산합니다.

    파생변수 목록:
    - 청년인구수: 20~39세 합산
    - 청년인구비율: 청년인구 / 총인구 × 100
    - 인구10만명당_당뇨환자수: 분석의 표준화된 종속변수
    - 1인당_당뇨진료비: 요양급여비용 / 환자수
    - 청년_고용률: 청년_취업자수 / 청년_총인원 × 100
    - 인구천명당_요양기관수: 의료 접근성 지표
    """
    p = panel.copy()

    # 청년 인구 (20~39세)
    youth_cols = ["인구_20_24", "인구_25_29", "인구_30_34", "인구_35_39"]
    existing = [c for c in youth_cols if c in p.columns]
    if existing:
        p["청년인구수_20_39"] = p[existing].sum(axis=1, skipna=False)
        p["청년인구비율"] = (p["청년인구수_20_39"] / p["총인구수"] * 100).round(2)

    # 인구 10만명당 당뇨환자수 (표준화된 종속변수)
    if "당뇨_환자수" in p.columns and "총인구수" in p.columns:
        p["인구10만당_당뇨환자수"] = (
            p["당뇨_환자수"] / p["총인구수"] * 100_000
        ).round(2)

    # 1인당 당뇨 진료비 (천원)
    if "당뇨_요양급여비용" in p.columns and "당뇨_환자수" in p.columns:
        p["1인당_당뇨진료비_천원"] = (
            p["당뇨_요양급여비용"] / p["당뇨_환자수"] / 1000
        ).round(1)

    # 청년 고용률 (경활조사 기반)
    if "청년_취업자수" in p.columns and "청년_총인원" in p.columns:
        p["청년_고용률"] = (
            p["청년_취업자수"] / p["청년_총인원"] * 100
        ).round(2)

    # 인구 1000명당 요양기관수 (의료 접근성)
    if "요양기관수" in p.columns and "총인구수" in p.columns:
        p["인구천명당_요양기관수"] = (
            p["요양기관수"] / p["총인구수"] * 1000
        ).round(4)

    # GRDP per capita 추정 (백만원 단위 가정)
    if "GRDP" in p.columns and "총인구수" in p.columns:
        p["1인당_GRDP"] = (
            p["GRDP"] / p["총인구수"]
        ).round(2)

    print(f"  파생변수 추가 후 컬럼 수: {len(p.columns)}")
    return p


# ────────────────────────────────────────────────────────────
# Step 5. 기초 통계 및 결측 리포트
# ────────────────────────────────────────────────────────────

def make_summary(panel: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """패널 기초통계 및 결측치 리포트를 생성합니다."""
    numeric_cols = panel.select_dtypes(include="number").columns.tolist()

    # 기초 통계
    summary = panel[numeric_cols].describe().T.round(2)
    summary.index.name = "변수명"
    summary = summary.reset_index()

    # 결측 리포트
    missing = pd.DataFrame({
        "변수명": panel.columns,
        "총행수": len(panel),
        "결측수": panel.isna().sum().values,
        "결측률(%)": (panel.isna().mean() * 100).round(1).values,
    })
    missing = missing[missing["결측수"] > 0].sort_values("결측률(%)", ascending=False)

    return summary, missing


# ────────────────────────────────────────────────────────────
# 메인
# ────────────────────────────────────────────────────────────

def main():
    # 1. SIG_CD 마스터 테이블
    print("\n[1/5] SIG_CD 마스터 테이블 생성")
    master = build_sig_master()
    master.to_csv(OUT_INT / "sig_cd_master.csv", index=False, encoding="utf-8-sig")
    print(f"  저장: data_intermediate/sig_cd_master.csv")

    # 2. long format 로드 + SIG_CD 부여
    print("\n[2/5] long format 로드 및 SIG_CD 부여")
    long = pd.read_csv(LONG_CSV)
    print(f"  로드: {len(long):,}행")
    long = attach_sig_cd(long, master)

    # 3. wide format 패널 구축
    print("\n[3/5] wide format 패널 구축")
    panel = build_wide_panel(long, master)

    # 4. 파생변수 계산
    print("\n[4/5] 파생변수 계산")
    panel = add_derived_variables(panel)

    # 4-2. GRDP 2023년 결측 보완 (GRDP 데이터가 2022년만 존재)
    grdp_2022 = panel[panel["year"] == "2022"][["SIG_CD", "GRDP", "1인당_GRDP"]].rename(
        columns={"GRDP": "_grdp22", "1인당_GRDP": "_gdp22"}
    )
    panel = panel.merge(grdp_2022, on="SIG_CD", how="left")
    panel.loc[panel["year"] == "2023", "GRDP"] = panel.loc[panel["year"] == "2023", "_grdp22"]
    panel.loc[panel["year"] == "2023", "1인당_GRDP"] = panel.loc[panel["year"] == "2023", "_gdp22"]
    panel = panel.drop(columns=["_grdp22", "_gdp22"])

    # 5. 저장 및 리포트
    print("\n[5/5] 저장 및 리포트 생성")
    panel.to_csv(OUT_INT / "analysis_panel.csv", index=False, encoding="utf-8-sig")
    print(f"  저장: data_intermediate/analysis_panel.csv")
    print(f"  패널 크기: {panel.shape[0]}행 × {panel.shape[1]}열")

    summary, missing = make_summary(panel)
    summary.to_csv(OUT_INV / "panel_summary.csv", index=False, encoding="utf-8-sig")
    missing.to_csv(OUT_INV / "panel_missing_report.csv", index=False, encoding="utf-8-sig")
    print(f"  저장: outputs/inventory/panel_summary.csv")
    print(f"  저장: outputs/inventory/panel_missing_report.csv")

    # 콘솔 요약 출력
    print("\n" + "=" * 60)
    print("패널 데이터 구축 완료!")
    print("=" * 60)
    print(f"\n분석 패널 크기: {panel.shape[0]}개 행 × {panel.shape[1]}개 변수")
    print(f"시군구 수: {panel['SIG_CD'].nunique()}")
    print(f"연도: {sorted(panel['year'].unique())}")
    print("\n주요 변수 결측률:")
    key_vars = ["당뇨_환자수", "인구10만당_당뇨환자수", "청년인구비율",
                "고용률", "청년_고용률", "GRDP", "인구천명당_요양기관수"]
    for v in key_vars:
        if v in panel.columns:
            miss_pct = panel[v].isna().mean() * 100
            n_valid = panel[v].notna().sum()
            print(f"  {v:<25}: {n_valid}개 유효 ({miss_pct:.1f}% 결측)")

    print("\n종속변수 기초통계 (인구10만당_당뇨환자수):")
    if "인구10만당_당뇨환자수" in panel.columns:
        print(panel.groupby("year")["인구10만당_당뇨환자수"].describe().round(1).to_string())

    print("\n핵심 상관계수 (인구10만당_당뇨환자수 기준, 2023년):")
    key = ["인구10만당_당뇨환자수", "청년인구비율", "청년_고용률",
           "1인당_GRDP", "인구천명당_요양기관수", "체육시설수", "1인당_당뇨진료비_천원"]
    avail = [c for c in key if c in panel.columns]
    sub = panel[panel["year"] == "2023"][avail].dropna()
    if len(sub) > 10:
        corr = sub.corr()["인구10만당_당뇨환자수"].drop("인구10만당_당뇨환자수")
        print(f"  (n={len(sub)} 시군구)")
        for var, val in corr.sort_values(ascending=False).items():
            print(f"  {var:<25}: {val:+.3f}")


if __name__ == "__main__":
    main()
