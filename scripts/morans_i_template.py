"""
morans_i_template.py
====================
전역 / 국소 Moran's I 공간자기상관 분석 템플릿

연구 주제: 시군구별 청년 당뇨병 진료 패턴과 지역 요인의 연관성

실행 방법:
    python scripts/morans_i_template.py

필요 패키지:
    pip install geopandas libpysal esda splot matplotlib

생성 파일:
    outputs/spatial/global_morans_i_report.csv    ← 전역 Moran's I 결과
    outputs/spatial/local_morans_i_report.csv     ← 국소 LISA 결과
    outputs/spatial/morans_i_scatter.png          ← Moran Scatter Plot
    outputs/spatial/lisa_cluster_map.png          ← LISA 클러스터 지도

분석 흐름:
    1. clean_boundary.gpkg 로드 (시군구 경계 + 당뇨 데이터)
    2. Queen contiguity 공간가중치행렬 W 생성
    3. 전역 Moran's I 계산 → 공간자기상관 전반 유무 확인
    4. 국소 LISA 계산 → High-High / Low-Low / High-Low / Low-High 클러스터 탐지
    5. Moran Scatter Plot 저장
    6. LISA 클러스터 지도 저장
"""

import sys
import warnings
from pathlib import Path

import pandas as pd
import geopandas as gpd
import numpy as np
import matplotlib
matplotlib.use("Agg")   # 화면 없는 환경에서도 이미지 저장 가능
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib import rcParams

# 한글 폰트 설정 (macOS 기준)
rcParams["font.family"] = "AppleGothic"
rcParams["axes.unicode_minus"] = False

from libpysal.weights import Queen
import esda

warnings.filterwarnings("ignore")

# ─────────────────────────────────────────────
# 경로 설정
# ─────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
GPKG_PATH = BASE_DIR / "data_clean" / "clean_boundary.gpkg"
LONG_CSV = BASE_DIR / "data_intermediate" / "standardized_long_format.csv"
OUT_SPATIAL = BASE_DIR / "outputs" / "spatial"
OUT_SPATIAL.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(BASE_DIR / "scripts"))
from spatial_merge_test import standardize_sig_kor


# ─────────────────────────────────────────────
# 유틸 함수
# ─────────────────────────────────────────────

def load_analysis_data(variable: str, year: str) -> gpd.GeoDataFrame:
    """
    분석 변수와 연도를 지정하면 시군구 경계 + 해당 변수값이 결합된
    GeoDataFrame을 반환합니다.

    Parameters
    ----------
    variable : str   분석할 변수명 (예: '환자수', '고용률 (%)')
    year     : str   분석 연도    (예: '2023', '2022')

    Returns
    -------
    gpd.GeoDataFrame   'value' 컬럼에 분석값이 담긴 GeoDataFrame
                       값이 없는 시군구는 행에서 제거됨
    """
    print(f"데이터 로드: 변수={variable}, 연도={year}")

    # 경계 데이터
    gdf = gpd.read_file(str(GPKG_PATH), layer="sigungu_boundary")
    gdf = gdf.sort_values("SIGUNGU_CD").reset_index(drop=True)

    # long format에서 해당 변수 추출
    long = pd.read_csv(LONG_CSV)
    target = long[
        (long["variable_name"] == variable) &
        (long["year"] == year) &
        long["SIG_KOR"].notna()
    ].copy()

    if target.empty:
        raise ValueError(f"{year}년 '{variable}' 데이터가 없습니다.")

    # SIG_KOR 표준화
    target["SIG_KOR_CLEAN"] = target["SIG_KOR"].apply(standardize_sig_kor)
    target = target[target["SIG_KOR_CLEAN"] != ""]
    target = target.drop_duplicates(subset=["SIG_KOR_CLEAN"])

    # merge
    gdf["SIG_KOR_CLEAN"] = gdf["FULL_NM"]
    merged = gdf.merge(target[["SIG_KOR_CLEAN", "value"]], on="SIG_KOR_CLEAN", how="left")

    # 값이 없는 시군구 제거 (공간가중치행렬에서 섬 발생 방지)
    n_before = len(merged)
    merged = merged.dropna(subset=["value"]).reset_index(drop=True)
    n_after = len(merged)
    print(f"  유효 시군구: {n_after}/{n_before}")

    return merged


def build_weights_matrix(gdf: gpd.GeoDataFrame) -> Queen:
    """
    Queen contiguity 공간가중치행렬을 생성하고 행 표준화합니다.

    Queen contiguity 기준:
    - 꼭짓점만 닿아도 인접으로 인식 (Rook보다 더 많은 이웃)
    - 한국처럼 복잡한 경계를 가진 경우 Queen이 일반적으로 적합

    Parameters
    ----------
    gdf : gpd.GeoDataFrame   분석 대상 GeoDataFrame (geometry 컬럼 필수)

    Returns
    -------
    libpysal.weights.Queen   행 표준화된 공간가중치행렬
    """
    print("공간가중치행렬(Queen) 생성 중...")
    W = Queen.from_dataframe(gdf, use_index=False)

    # 행 표준화: 각 행의 가중치 합 = 1
    # 이렇게 하면 이웃 수가 달라도 공정하게 비교 가능
    W.transform = "R"
    print(f"  시군구 수: {W.n}, 평균 이웃 수: {W.mean_neighbors:.2f}")
    print(f"  이웃 없는 섬: {len(W.islands)}개")

    return W


def run_global_morans_i(
    y: np.ndarray, W: Queen, variable: str, year: str, n_permutations: int = 999
) -> pd.DataFrame:
    """
    전역 Moran's I를 계산합니다.

    해석 방법:
    - I > 0 : 양의 공간자기상관 (비슷한 값끼리 공간적으로 뭉침)
    - I ≈ 0 : 공간적 무작위 분포
    - I < 0 : 음의 공간자기상관 (서로 다른 값끼리 인접)
    - p < 0.05 : 통계적으로 유의미

    Parameters
    ----------
    y              : np.ndarray   분석 변수 값 배열
    W              : Queen        공간가중치행렬
    variable       : str          변수명 (리포트용)
    year           : str          연도 (리포트용)
    n_permutations : int          유의성 검정을 위한 순열 횟수 (기본 999)

    Returns
    -------
    pd.DataFrame   Moran's I 결과 테이블
    """
    print(f"전역 Moran's I 계산 (순열={n_permutations}회)")
    mi = esda.Moran(y, W, permutations=n_permutations)

    result = {
        "변수명": variable,
        "연도": year,
        "Moran_I": round(mi.I, 4),
        "기댓값_E[I]": round(mi.EI, 4),
        "분산_Var[I]": round(mi.VI_norm, 6),
        "z_score": round(mi.z_norm, 4),
        "p_value_norm": round(mi.p_norm, 4),
        "p_value_sim": round(mi.p_sim, 4),
        "시뮬레이션_횟수": n_permutations,
        "해석": (
            "양의 공간자기상관 (유의)" if mi.I > 0 and mi.p_sim < 0.05 else
            "음의 공간자기상관 (유의)" if mi.I < 0 and mi.p_sim < 0.05 else
            "공간적 무작위 분포 (비유의)"
        ),
    }

    print(f"  Moran's I = {mi.I:.4f}, p-value = {mi.p_sim:.4f} → {result['해석']}")
    return pd.DataFrame([result]), mi


def run_local_morans_i(
    y: np.ndarray, W: Queen, gdf: gpd.GeoDataFrame, n_permutations: int = 999
) -> tuple[pd.DataFrame, esda.Moran_Local]:
    """
    국소 LISA (Local Indicators of Spatial Association)를 계산합니다.

    클러스터 유형:
    - HH (High-High): 높은 값 지역이 높은 값 이웃에 둘러싸임 → 핫스팟
    - LL (Low-Low) : 낮은 값 지역이 낮은 값 이웃에 둘러싸임 → 콜드스팟
    - HL (High-Low): 높은 값이지만 이웃은 낮음 → 공간 이상치
    - LH (Low-High): 낮은 값이지만 이웃은 높음 → 공간 이상치
    - NS (Not Sig) : 통계적으로 유의하지 않음

    Parameters
    ----------
    y              : np.ndarray   분석 변수 값 배열
    W              : Queen        공간가중치행렬
    gdf            : gpd.GeoDataFrame   시군구 GeoDataFrame
    n_permutations : int

    Returns
    -------
    (결과 DataFrame, Moran_Local 객체)
    """
    print(f"국소 LISA 계산 (순열={n_permutations}회)")
    lisa = esda.Moran_Local(y, W, permutations=n_permutations)

    # 클러스터 유형 라벨링
    # lisa.q: 사분면 (1=HH, 2=LH, 3=LL, 4=HL)
    # lisa.p_sim: 시뮬레이션 기반 p-value
    sig_mask = lisa.p_sim < 0.05
    labels = pd.Series("NS", index=range(len(y)))
    labels[sig_mask & (lisa.q == 1)] = "HH"
    labels[sig_mask & (lisa.q == 3)] = "LL"
    labels[sig_mask & (lisa.q == 4)] = "HL"
    labels[sig_mask & (lisa.q == 2)] = "LH"

    df_lisa = pd.DataFrame({
        "SIGUNGU_CD": gdf["SIGUNGU_CD"].values,
        "FULL_NM": gdf["FULL_NM"].values,
        "value": y,
        "local_I": lisa.Is,
        "p_sim": lisa.p_sim,
        "quadrant": lisa.q,
        "cluster_type": labels.values,
        "significant": sig_mask,
    })

    print("  LISA 클러스터 분포:")
    print(df_lisa["cluster_type"].value_counts().to_string())

    return df_lisa, lisa


def plot_moran_scatter(y: np.ndarray, W: Queen, mi: esda.Moran,
                       variable: str, year: str, save_path: Path):
    """
    Moran Scatter Plot을 저장합니다.

    축 의미:
    - X축: 표준화된 변수값 (z-score)
    - Y축: 공간지체 (spatial lag) = 이웃 값들의 가중 평균
    - 기울기 = Moran's I

    사분면:
    - 1사분면 (우상): HH - 핫스팟
    - 3사분면 (좌하): LL - 콜드스팟
    - 2사분면 (좌상): LH - 공간 이상치
    - 4사분면 (우하): HL - 공간 이상치

    Parameters
    ----------
    y          : 분석 변수 배열
    W          : 공간가중치행렬
    mi         : Moran 객체
    variable   : 변수명
    year       : 연도
    save_path  : 저장 경로
    """
    from libpysal.weights.spatial_lag import lag_spatial

    # 표준화
    y_std = (y - y.mean()) / y.std()
    y_lag = lag_spatial(W, y_std)

    fig, ax = plt.subplots(figsize=(8, 8))
    ax.scatter(y_std, y_lag, alpha=0.5, color="steelblue", edgecolor="white", s=40)

    # 회귀선 (기울기 = Moran's I)
    m, b = np.polyfit(y_std, y_lag, 1)
    x_line = np.linspace(y_std.min(), y_std.max(), 100)
    ax.plot(x_line, m * x_line + b, color="tomato", linewidth=2,
            label=f"기울기 = Moran's I = {mi.I:.4f}")

    # 사분면 구분선
    ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax.axvline(0, color="gray", linestyle="--", linewidth=0.8)

    # 사분면 라벨
    x_range = ax.get_xlim()
    y_range = ax.get_ylim()
    ax.text(x_range[1] * 0.6, y_range[1] * 0.8, "HH\n(핫스팟)", fontsize=10, color="tomato")
    ax.text(x_range[0] * 0.7, y_range[0] * 0.8, "LL\n(콜드스팟)", fontsize=10, color="steelblue")
    ax.text(x_range[0] * 0.7, y_range[1] * 0.8, "LH\n(공간이상치)", fontsize=10, color="gray")
    ax.text(x_range[1] * 0.6, y_range[0] * 0.8, "HL\n(공간이상치)", fontsize=10, color="gray")

    ax.set_xlabel(f"{variable} (표준화)", fontsize=12)
    ax.set_ylabel("공간지체 (Spatial Lag)", fontsize=12)
    ax.set_title(f"Moran Scatter Plot\n{variable} ({year}년)\nMoran's I = {mi.I:.4f}, p = {mi.p_sim:.4f}",
                 fontsize=13)
    ax.legend(fontsize=10)
    plt.tight_layout()
    plt.savefig(str(save_path), dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  Moran Scatter Plot 저장: {save_path}")


def plot_lisa_cluster_map(gdf: gpd.GeoDataFrame, df_lisa: pd.DataFrame,
                          variable: str, year: str, save_path: Path):
    """
    LISA 클러스터 지도를 저장합니다.

    색상 의미:
    - 빨강 (HH): 높은 값 핫스팟
    - 파랑 (LL): 낮은 값 콜드스팟
    - 연분홍 (LH): 낮은 값이지만 높은 값 이웃
    - 연파랑 (HL): 높은 값이지만 낮은 값 이웃
    - 회색 (NS): 비유의

    Parameters
    ----------
    gdf      : 시군구 경계 GeoDataFrame
    df_lisa  : LISA 결과 DataFrame
    variable : 변수명
    year     : 연도
    save_path: 저장 경로
    """
    CLUSTER_COLORS = {
        "HH": "#d7191c",  # 강한 빨강
        "LL": "#2c7bb6",  # 강한 파랑
        "LH": "#abd9e9",  # 연파랑
        "HL": "#fdae61",  # 연주황
        "NS": "#eeeeee",  # 회색
    }

    # gdf에 클러스터 정보 결합
    gdf_plot = gdf.copy()
    gdf_plot = gdf_plot.merge(
        df_lisa[["SIGUNGU_CD", "cluster_type"]],
        on="SIGUNGU_CD", how="left"
    )
    gdf_plot["cluster_type"] = gdf_plot["cluster_type"].fillna("NS")
    gdf_plot["color"] = gdf_plot["cluster_type"].map(CLUSTER_COLORS)

    fig, ax = plt.subplots(1, 1, figsize=(12, 14))
    gdf_plot.plot(
        ax=ax,
        color=gdf_plot["color"],
        edgecolor="white",
        linewidth=0.3,
    )

    # 범례
    legend_patches = [
        mpatches.Patch(color=c, label=f"{k} - {desc}")
        for k, c, desc in [
            ("HH", "#d7191c", "High-High (핫스팟)"),
            ("LL", "#2c7bb6", "Low-Low (콜드스팟)"),
            ("LH", "#abd9e9", "Low-High (공간이상치)"),
            ("HL", "#fdae61", "High-Low (공간이상치)"),
            ("NS", "#eeeeee", "비유의 (p≥0.05)"),
        ]
    ]
    ax.legend(handles=legend_patches, loc="lower left", fontsize=10, framealpha=0.9)

    n_hh = (df_lisa["cluster_type"] == "HH").sum()
    n_ll = (df_lisa["cluster_type"] == "LL").sum()
    ax.set_title(
        f"LISA 클러스터 지도: {variable} ({year}년)\n"
        f"핫스팟(HH): {n_hh}개 / 콜드스팟(LL): {n_ll}개",
        fontsize=14,
    )
    ax.set_axis_off()
    plt.tight_layout()
    plt.savefig(str(save_path), dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  LISA 클러스터 지도 저장: {save_path}")


# ─────────────────────────────────────────────
# 메인 실행
# ─────────────────────────────────────────────

def run_spatial_analysis(variable: str, year: str):
    """
    지정한 변수와 연도에 대해 전체 공간자기상관 분석을 실행합니다.

    Parameters
    ----------
    variable : str   분석할 변수명 (예: '환자수', '고용률 (%)')
    year     : str   분석 연도    (예: '2023')
    """
    print(f"\n{'='*60}")
    print(f"공간자기상관 분석: {variable} / {year}년")
    print(f"{'='*60}")

    safe_var = variable.replace(" ", "_").replace("(", "").replace(")", "").replace("%", "pct")

    try:
        # 1. 데이터 로드 (경계 + 분석값 결합)
        gdf = load_analysis_data(variable, year)
        y = gdf["value"].values.astype(float)

        # 2. 공간가중치행렬 생성
        W = build_weights_matrix(gdf)

        if len(W.islands) > 0:
            print(f"  경고: {len(W.islands)}개 섬 지역 제거")
            # 섬 지역 제거 후 재생성
            island_ids = W.islands
            gdf = gdf.drop(index=island_ids).reset_index(drop=True)
            y = gdf["value"].values.astype(float)
            W = build_weights_matrix(gdf)

        # 3. 전역 Moran's I
        df_global, mi = run_global_morans_i(y, W, variable, year)
        global_path = OUT_SPATIAL / f"global_morans_i_{safe_var}_{year}.csv"
        df_global.to_csv(global_path, index=False, encoding="utf-8-sig")
        print(f"  ✓ 전역 Moran's I 저장: {global_path}")

        # 4. 국소 LISA
        df_local, lisa = run_local_morans_i(y, W, gdf)
        local_path = OUT_SPATIAL / f"local_morans_i_{safe_var}_{year}.csv"
        df_local.to_csv(local_path, index=False, encoding="utf-8-sig")
        print(f"  ✓ 국소 LISA 저장: {local_path}")

        # 5. Moran Scatter Plot
        scatter_path = OUT_SPATIAL / f"morans_scatter_{safe_var}_{year}.png"
        plot_moran_scatter(y, W, mi, variable, year, scatter_path)

        # 6. LISA 클러스터 지도
        map_path = OUT_SPATIAL / f"lisa_cluster_map_{safe_var}_{year}.png"
        plot_lisa_cluster_map(gdf, df_local, variable, year, map_path)

    except Exception as e:
        import traceback
        print(f"  오류 발생: {e}")
        traceback.print_exc()


def main():
    """
    분석 실행 목록 (변수명, 연도) 를 정의하고 순서대로 실행합니다.
    원하는 변수/연도를 추가하거나 주석을 해제하세요.
    """
    OUT_SPATIAL.mkdir(parents=True, exist_ok=True)

    analysis_targets = [
        # (변수명, 연도)  ← 변수명은 standardized_long_format.csv의 'variable_name' 컬럼값
        ("환자수", "2023"),          # 당뇨 환자수
        ("환자수", "2022"),
        ("요양급여비용", "2023"),     # 당뇨 진료비
        ("입내원일수", "2023"),       # 입내원 일수
        # ("고용률 (%)", "2023"),    # 고용률 (주석 해제 시 실행)
        # ("취업자 (천명)", "2023"), # 취업자수
    ]

    for variable, year in analysis_targets:
        run_spatial_analysis(variable, year)

    print("\n모든 공간자기상관 분석 완료!")
    print(f"결과 저장 위치: {OUT_SPATIAL}")


if __name__ == "__main__":
    main()
