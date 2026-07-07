"""
phase3_spatial_analysis.py — Phase 3: 공간계량 분석
====================================================

분석 순서:
  1. OLS 회귀 + 진단통계
  2. OLS 잔차 Moran's I 검정 (공간 자기상관)
  3. Spatial Lag / Spatial Error 모델 선택 및 실행
  4. 코로플레스 지도 (종속변수, LISA 클러스터)

실행:
    python scripts/phase3_spatial_analysis.py

출력:
    outputs/spatial/ols_results.csv
    outputs/spatial/spatial_model_results.csv
    outputs/spatial/global_morans_i.csv
    outputs/spatial/lisa_2023.csv
    outputs/maps/choropleth_diabetes_2023.png
    outputs/maps/lisa_cluster_2023.png
    outputs/maps/choropleth_youth_2023.png
"""

import warnings
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib import font_manager

warnings.filterwarnings("ignore")

# ── 경로 설정 ──────────────────────────────────────────────
BASE    = Path(__file__).resolve().parent.parent
PANEL   = BASE / "data_intermediate" / "analysis_panel.csv"
GPKG    = BASE / "data_clean" / "clean_boundary.gpkg"
OUT_SP  = BASE / "outputs" / "spatial"
OUT_MAP = BASE / "outputs" / "maps"
OUT_SP.mkdir(parents=True, exist_ok=True)
OUT_MAP.mkdir(parents=True, exist_ok=True)

# ── 한국어 폰트 설정 ────────────────────────────────────────
def setup_korean_font():
    candidates = [
        "/Library/Fonts/AppleGothic.ttf",
        "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        "/Library/Fonts/NanumGothic.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            font_manager.fontManager.addfont(path)
            prop = font_manager.FontProperties(fname=path)
            plt.rcParams["font.family"] = prop.get_name()
            plt.rcParams["axes.unicode_minus"] = False
            return True
    plt.rcParams["font.family"] = "DejaVu Sans"
    plt.rcParams["axes.unicode_minus"] = False
    return False

KOREAN_FONT = setup_korean_font()

# ── 분석 설정 ───────────────────────────────────────────────
YEAR       = "2023"
DEP_VAR    = "인구10만당_당뇨환자수"
IND_VARS   = ["청년인구비율", "청년_고용률", "1인당_GRDP", "인구천명당_요양기관수", "체육시설수"]
LOG_DEP    = True    # 종속변수 로그 변환 여부
LOG_INDS   = ["1인당_GRDP", "인구천명당_요양기관수", "체육시설수"]  # 독립변수 로그 변환

print("=" * 60)
print(f"Phase 3: 공간계량 분석 ({YEAR}년)")
print("=" * 60)


# ────────────────────────────────────────────────────────────
# Step 1. 데이터 준비
# ────────────────────────────────────────────────────────────

def load_analysis_data():
    panel = pd.read_csv(PANEL, dtype={"year": str})
    yr = panel[panel["year"] == YEAR].copy()

    all_vars = [DEP_VAR] + IND_VARS
    df = yr[["SIG_CD", "시도명칭", "시군구명칭", "FULL_NM"] + all_vars].dropna()
    print(f"\n[1] 데이터 준비")
    print(f"  완전 데이터 시군구: {len(df)}개 / 전체 254개")

    # 로그 변환
    if LOG_DEP:
        df["ln_" + DEP_VAR] = np.log(df[DEP_VAR])
    for col in LOG_INDS:
        if col in df.columns:
            df["ln_" + col] = np.log(df[col].clip(lower=0.001))

    return df


def load_geodata(df: pd.DataFrame):
    """분석 데이터와 공간 경계를 결합합니다."""
    gdf = gpd.read_file(str(GPKG), layer="sigungu_boundary")
    # shapefile은 SIGUNGU_CD, 분석 패널은 SIG_CD
    gdf["SIG_CD"] = gdf["SIGUNGU_CD"].astype(str).str.zfill(5)
    df = df.copy()
    df["SIG_CD"]  = df["SIG_CD"].astype(str).str.zfill(5)

    merged = gdf.merge(df, on="SIG_CD", how="inner")
    print(f"  공간 결합 시군구: {len(merged)}개")
    return merged


# ────────────────────────────────────────────────────────────
# Step 2. OLS 회귀
# ────────────────────────────────────────────────────────────

def run_ols(df: pd.DataFrame):
    """
    statsmodels OLS 회귀를 실행하고 결과를 반환합니다.
    ln(인구10만당_당뇨환자수) ~ 독립변수들
    """
    try:
        import statsmodels.api as sm
    except ImportError:
        print("  !! statsmodels 없음. pip install statsmodels 필요")
        return None, None, None

    print("\n[2] OLS 회귀 분석")

    y_col = "ln_" + DEP_VAR if LOG_DEP else DEP_VAR
    x_cols = []
    for v in IND_VARS:
        if v in LOG_INDS:
            x_cols.append("ln_" + v)
        else:
            x_cols.append(v)

    y = df[y_col]
    X = sm.add_constant(df[x_cols])

    model = sm.OLS(y, X).fit()

    print(f"  종속변수: {y_col}")
    print(f"  독립변수: {x_cols}")
    print(f"  N={model.nobs:.0f}  R²={model.rsquared:.3f}  Adj-R²={model.rsquared_adj:.3f}")
    print(f"  F-stat={model.fvalue:.2f}  p={model.f_pvalue:.4f}")
    print()
    print("  계수 추정:")
    for name, coef, pval in zip(model.params.index, model.params, model.pvalues):
        sig = "***" if pval < 0.01 else ("**" if pval < 0.05 else ("*" if pval < 0.1 else ""))
        print(f"    {name:<30}: {coef:+.4f}  (p={pval:.4f}) {sig}")

    # 결과 저장
    results_df = pd.DataFrame({
        "변수": model.params.index,
        "계수": model.params.values.round(4),
        "표준오차": model.bse.values.round(4),
        "t통계량": model.tvalues.values.round(3),
        "p값": model.pvalues.values.round(4),
        "유의도": ["***" if p < 0.01 else "**" if p < 0.05 else "*" if p < 0.1 else ""
                  for p in model.pvalues],
    })
    results_df.to_csv(OUT_SP / "ols_results.csv", index=False, encoding="utf-8-sig")

    # 잔차를 df에 추가
    df = df.copy()
    df["ols_residual"] = model.resid.values
    df["ols_fitted"]   = model.fittedvalues.values
    return model, df, x_cols


# ────────────────────────────────────────────────────────────
# Step 3. Moran's I (전역 + 잔차 검정)
# ────────────────────────────────────────────────────────────

def run_morans(gdf_model: gpd.GeoDataFrame):
    """
    1) 종속변수 전역 Moran's I
    2) OLS 잔차 Moran's I (공간 자기상관 검정)
    """
    try:
        from libpysal.weights import Queen
        from esda.moran import Moran
    except ImportError:
        print("  !! libpysal/esda 없음")
        return None

    print("\n[3] Moran's I 공간 자기상관 검정")

    w = Queen.from_dataframe(gdf_model, silence_warnings=True)
    w.transform = "r"

    results = []

    # 종속변수 Moran's I
    y_col = "ln_" + DEP_VAR if LOG_DEP else DEP_VAR
    if y_col in gdf_model.columns:
        mi_y = Moran(gdf_model[y_col].values, w)
        print(f"  {y_col}:")
        print(f"    I={mi_y.I:.4f}  E[I]={mi_y.EI:.4f}  p={mi_y.p_sim:.4f}")
        results.append({"변수": y_col, "Moran_I": mi_y.I,
                        "E_I": mi_y.EI, "z": mi_y.z_sim, "p_sim": mi_y.p_sim})

    # OLS 잔차 Moran's I
    if "ols_residual" in gdf_model.columns:
        mi_r = Moran(gdf_model["ols_residual"].values, w)
        print(f"  OLS 잔차:")
        print(f"    I={mi_r.I:.4f}  p={mi_r.p_sim:.4f}", end="")
        if mi_r.p_sim < 0.05:
            print("  → 공간 자기상관 존재! Spatial 모델 필요")
        else:
            print("  → 공간 자기상관 없음 (OLS 충분)")
        results.append({"변수": "OLS잔차", "Moran_I": mi_r.I,
                        "E_I": mi_r.EI, "z": mi_r.z_sim, "p_sim": mi_r.p_sim})

    pd.DataFrame(results).to_csv(OUT_SP / "global_morans_i.csv",
                                  index=False, encoding="utf-8-sig")
    return w


# ────────────────────────────────────────────────────────────
# Step 4. Spatial Lag / Error 모델
# ────────────────────────────────────────────────────────────

def run_spatial_models(gdf_model: gpd.GeoDataFrame, w, x_cols: list):
    """
    Lagrange Multiplier 검정으로 Lag vs Error 선택 후 실행합니다.
    """
    try:
        import spreg
    except ImportError:
        print("  !! spreg 없음. pip install spreg 필요")
        return

    print("\n[4] Spatial 회귀 모델")

    y_col = "ln_" + DEP_VAR if LOG_DEP else DEP_VAR
    y = gdf_model[y_col].values.reshape(-1, 1)
    X = gdf_model[x_cols].values

    records = []

    # ── Spatial Lag 모델 ──────────────────────────────────
    try:
        lag_model = spreg.ML_Lag(y, X, w=w,
                                  name_y=y_col, name_x=x_cols,
                                  name_ds=f"당뇨_{YEAR}")
        print(f"\n  [Spatial Lag 모델]")
        print(f"    Pseudo R²={lag_model.pr2:.3f}")
        print(f"    ρ (공간래그계수)={lag_model.rho:.4f}  p={lag_model.z_stat[-1][1]:.4f}")

        for i, (name, coef) in enumerate(zip(["const"] + x_cols, lag_model.betas.flatten())):
            se   = lag_model.std_err[i]
            zval = lag_model.z_stat[i][0]
            pval = lag_model.z_stat[i][1]
            sig  = "***" if pval < 0.01 else "**" if pval < 0.05 else "*" if pval < 0.1 else ""
            print(f"    {name:<30}: {coef:+.4f}  (p={pval:.4f}) {sig}")
            records.append({"모델": "Spatial Lag", "변수": name,
                            "계수": round(coef, 4), "p값": round(pval, 4),
                            "유의도": sig})
        records.append({"모델": "Spatial Lag", "변수": "rho",
                        "계수": round(lag_model.rho, 4),
                        "p값": round(lag_model.z_stat[-1][1], 4),
                        "유의도": "***" if lag_model.z_stat[-1][1] < 0.01 else ""})
    except Exception as e:
        print(f"  Spatial Lag 실패: {e}")

    # ── Spatial Error 모델 ────────────────────────────────
    try:
        err_model = spreg.ML_Error(y, X, w=w,
                                    name_y=y_col, name_x=x_cols,
                                    name_ds=f"당뇨_{YEAR}")
        print(f"\n  [Spatial Error 모델]")
        print(f"    Pseudo R²={err_model.pr2:.3f}")
        print(f"    λ (공간오차계수)={err_model.lam:.4f}")

        for i, (name, coef) in enumerate(zip(["const"] + x_cols, err_model.betas.flatten())):
            pval = err_model.z_stat[i][1]
            sig  = "***" if pval < 0.01 else "**" if pval < 0.05 else "*" if pval < 0.1 else ""
            print(f"    {name:<30}: {coef:+.4f}  (p={pval:.4f}) {sig}")
            records.append({"모델": "Spatial Error", "변수": name,
                            "계수": round(coef, 4), "p값": round(pval, 4),
                            "유의도": sig})
    except Exception as e:
        print(f"  Spatial Error 실패: {e}")

    if records:
        pd.DataFrame(records).to_csv(
            OUT_SP / "spatial_model_results.csv", index=False, encoding="utf-8-sig"
        )
        print(f"\n  저장: outputs/spatial/spatial_model_results.csv")


# ────────────────────────────────────────────────────────────
# Step 5. LISA 클러스터 분석
# ────────────────────────────────────────────────────────────

def run_lisa(gdf_model: gpd.GeoDataFrame, w) -> gpd.GeoDataFrame:
    """Local Moran's I (LISA) 클러스터 계산."""
    try:
        from esda.moran import Moran_Local
    except ImportError:
        return gdf_model

    print("\n[5] LISA 클러스터 분석")

    y_col = "ln_" + DEP_VAR if LOG_DEP else DEP_VAR
    lisa = Moran_Local(gdf_model[y_col].values, w, seed=42)

    gdf_model = gdf_model.copy()
    gdf_model["lisa_Is"]      = lisa.Is
    gdf_model["lisa_q"]       = lisa.q
    gdf_model["lisa_p_sim"]   = lisa.p_sim

    # 유의 클러스터 레이블 (p < 0.05)
    labels = {1: "HH", 2: "LH", 3: "LL", 4: "HL"}
    gdf_model["lisa_cluster"] = gdf_model.apply(
        lambda r: labels.get(int(r["lisa_q"]), "ns")
                  if r["lisa_p_sim"] < 0.05 else "ns", axis=1
    )

    counts = gdf_model["lisa_cluster"].value_counts()
    print(f"  HH (당뇨 고위험 핫스팟): {counts.get('HH', 0)}개")
    print(f"  LL (당뇨 저위험 콜드스팟): {counts.get('LL', 0)}개")
    print(f"  HL (공간 이상치 고→저): {counts.get('HL', 0)}개")
    print(f"  LH (공간 이상치 저→고): {counts.get('LH', 0)}개")
    print(f"  ns (비유의): {counts.get('ns', 0)}개")

    # 저장 (FULL_NM은 merge 후 FULL_NM_x 또는 FULL_NM으로 존재)
    nm_col = "FULL_NM_x" if "FULL_NM_x" in gdf_model.columns else "FULL_NM"
    nm_col = nm_col if nm_col in gdf_model.columns else "SIGUNGU_NM"
    lisa_df = gdf_model[["SIG_CD", nm_col, "lisa_Is",
                          "lisa_q", "lisa_p_sim", "lisa_cluster"]].copy()
    lisa_df = lisa_df.rename(columns={nm_col: "FULL_NM"})
    lisa_df = pd.DataFrame(lisa_df.drop(columns=["geometry"], errors="ignore"))
    lisa_df.to_csv(OUT_SP / "lisa_2023.csv", index=False, encoding="utf-8-sig")

    return gdf_model


# ────────────────────────────────────────────────────────────
# Step 6. 시각화
# ────────────────────────────────────────────────────────────

CLUSTER_COLORS = {
    "HH": "#d7191c",   # 빨강: 고위험 핫스팟
    "LL": "#2c7bb6",   # 파랑: 저위험 콜드스팟
    "HL": "#fdae61",   # 주황: 공간 이상치(고→저)
    "LH": "#abd9e9",   # 하늘: 공간 이상치(저→고)
    "ns": "#eeeeee",   # 회색: 비유의
}


def plot_choropleth(gdf: gpd.GeoDataFrame, col: str,
                    title: str, fname: str, cmap: str = "YlOrRd",
                    quantile: bool = True):
    """코로플레스 지도를 생성합니다."""
    fig, ax = plt.subplots(1, 1, figsize=(10, 12))

    if quantile:
        scheme = "quantiles"
    else:
        scheme = "natural_breaks"

    try:
        gdf.plot(column=col, ax=ax, cmap=cmap,
                 scheme=scheme, k=5, legend=True,
                 legend_kwds={"loc": "lower left", "fontsize": 8},
                 edgecolor="white", linewidth=0.3, missing_kwds={"color": "#cccccc"})
    except Exception:
        gdf.plot(column=col, ax=ax, cmap=cmap, legend=True,
                 edgecolor="white", linewidth=0.3, missing_kwds={"color": "#cccccc"})

    ax.set_title(title, fontsize=14, fontweight="bold", pad=12)
    ax.axis("off")
    plt.tight_layout()
    fig.savefig(str(OUT_MAP / fname), dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  저장: outputs/maps/{fname}")


def plot_lisa_map(gdf: gpd.GeoDataFrame, fname: str, title: str):
    """LISA 클러스터 지도를 생성합니다."""
    fig, ax = plt.subplots(1, 1, figsize=(10, 12))

    for cluster, color in CLUSTER_COLORS.items():
        sub = gdf[gdf["lisa_cluster"] == cluster]
        if not sub.empty:
            sub.plot(ax=ax, color=color, edgecolor="white", linewidth=0.3)

    # 범례
    patches = [mpatches.Patch(color=v, label=k) for k, v in CLUSTER_COLORS.items()
               if k != "ns"]
    patches.append(mpatches.Patch(color=CLUSTER_COLORS["ns"], label="비유의"))
    ax.legend(handles=patches, loc="lower left", fontsize=9, title="LISA 클러스터")

    ax.set_title(title, fontsize=14, fontweight="bold", pad=12)
    ax.axis("off")
    plt.tight_layout()
    fig.savefig(str(OUT_MAP / fname), dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  저장: outputs/maps/{fname}")


def make_maps(gdf_model: gpd.GeoDataFrame):
    print("\n[6] 지도 생성")

    y_col = "ln_" + DEP_VAR if LOG_DEP else DEP_VAR

    plot_choropleth(
        gdf_model, y_col,
        f"시군구별 ln(인구10만당 당뇨환자수) ({YEAR})",
        "choropleth_diabetes_2023.png",
        cmap="YlOrRd"
    )

    if "청년인구비율" in gdf_model.columns:
        plot_choropleth(
            gdf_model, "청년인구비율",
            f"시군구별 청년(20~39세) 인구비율 ({YEAR})",
            "choropleth_youth_ratio_2023.png",
            cmap="Blues"
        )

    if "청년_고용률" in gdf_model.columns:
        plot_choropleth(
            gdf_model, "청년_고용률",
            f"시군구별 청년 고용률 ({YEAR})",
            "choropleth_youth_employment_2023.png",
            cmap="Greens"
        )

    if "lisa_cluster" in gdf_model.columns:
        plot_lisa_map(
            gdf_model,
            "lisa_cluster_2023.png",
            f"LISA 클러스터: 인구10만당 당뇨환자수 ({YEAR})"
        )


# ────────────────────────────────────────────────────────────
# 메인
# ────────────────────────────────────────────────────────────

def main():
    # 1. 데이터 로드
    df = load_analysis_data()

    # 2. 공간 결합
    gdf = load_geodata(df)

    # 3. OLS 회귀
    ols_model, df_with_resid, x_cols = run_ols(df)

    if df_with_resid is None:
        print("OLS 실패. statsmodels를 설치하세요.")
        return

    # OLS 잔차를 GDF에 붙이기
    resid_df = df_with_resid[["SIG_CD", "ols_residual", "ols_fitted"]].copy()
    resid_df["SIG_CD"] = resid_df["SIG_CD"].astype(str).str.zfill(5)
    gdf = gdf.merge(resid_df, on="SIG_CD", how="left")

    # 독립변수도 GDF에 추가
    for col in x_cols:
        if col not in gdf.columns and col in df_with_resid.columns:
            tmp = df_with_resid[["SIG_CD", col]].copy()
            tmp["SIG_CD"] = tmp["SIG_CD"].astype(str).str.zfill(5)
            gdf = gdf.merge(tmp, on="SIG_CD", how="left")

    # 4. Moran's I
    w = run_morans(gdf)

    # 5. Spatial 모델
    if w is not None:
        run_spatial_models(gdf, w, x_cols)

    # 6. LISA
    if w is not None:
        gdf = run_lisa(gdf, w)

    # 7. 지도
    make_maps(gdf)

    print("\n" + "=" * 60)
    print("Phase 3 분석 완료!")
    print("=" * 60)
    print("\n생성 파일:")
    for f in sorted(OUT_SP.glob("*.csv")):
        print(f"  outputs/spatial/{f.name}")
    for f in sorted(OUT_MAP.glob("*.png")):
        print(f"  outputs/maps/{f.name}")


if __name__ == "__main__":
    main()
