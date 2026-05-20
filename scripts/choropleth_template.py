"""
choropleth_template.py
======================
시군구별 당뇨 지표 코로플레스 지도 (단계구분도) 생성 템플릿

실행 방법:
    python scripts/choropleth_template.py

필요 패키지:
    pip install geopandas matplotlib mapclassify folium

생성 파일:
    outputs/maps/choropleth_정적_{변수명}_{연도}.png   ← matplotlib 정적 지도
    outputs/maps/choropleth_인터랙티브_{변수명}_{연도}.html ← folium 인터랙티브 지도

지도 종류:
    1. 정적 지도 (matplotlib)
       - Natural Breaks (Jenks) 분류: 데이터 분포에 맞는 색상 구간
       - 시도 경계선 강조
       - 범례 / 제목 포함
    2. 인터랙티브 지도 (folium)
       - 마우스 오버 시 시군구명 + 값 표시
       - choropleth 레이어
       - 저장 후 브라우저에서 열기 가능
"""

import sys
import warnings
from pathlib import Path

import pandas as pd
import geopandas as gpd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
from matplotlib import rcParams
import mapclassify

warnings.filterwarnings("ignore")

# 한글 폰트 설정 (macOS)
rcParams["font.family"] = "AppleGothic"
rcParams["axes.unicode_minus"] = False

# ─────────────────────────────────────────────
# 경로 설정
# ─────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
GPKG_PATH = BASE_DIR / "data_clean" / "clean_boundary.gpkg"
LONG_CSV = BASE_DIR / "data_intermediate" / "standardized_long_format.csv"
OUT_MAPS = BASE_DIR / "outputs" / "maps"
OUT_MAPS.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(BASE_DIR / "scripts"))
from spatial_merge_test import standardize_sig_kor


# ─────────────────────────────────────────────
# 데이터 로드
# ─────────────────────────────────────────────

def load_map_data(variable: str, year: str) -> gpd.GeoDataFrame:
    """
    시각화에 필요한 GeoDataFrame을 준비합니다.
    경계 데이터 + 분석 변수값을 결합하여 반환합니다.

    Parameters
    ----------
    variable : str   분석 변수명
    year     : str   분석 연도

    Returns
    -------
    gpd.GeoDataFrame   'value' 컬럼이 포함된 GeoDataFrame
    """
    # 경계 데이터
    gdf = gpd.read_file(str(GPKG_PATH), layer="sigungu_boundary")

    # long format 데이터
    long = pd.read_csv(LONG_CSV)
    target = long[
        (long["variable_name"] == variable) &
        (long["year"] == year) &
        long["SIG_KOR"].notna()
    ].copy()

    if target.empty:
        raise ValueError(f"'{variable}' / {year}년 데이터 없음")

    target["SIG_KOR_CLEAN"] = target["SIG_KOR"].apply(standardize_sig_kor)
    target = target[target["SIG_KOR_CLEAN"] != ""].drop_duplicates("SIG_KOR_CLEAN")

    gdf["SIG_KOR_CLEAN"] = gdf["FULL_NM"]
    merged = gdf.merge(target[["SIG_KOR_CLEAN", "value"]], on="SIG_KOR_CLEAN", how="left")
    print(f"  유효 데이터: {merged['value'].notna().sum()}/{len(merged)} 시군구")
    return merged


# ─────────────────────────────────────────────
# 1. 정적 지도 (matplotlib)
# ─────────────────────────────────────────────

def make_static_choropleth(
    gdf: gpd.GeoDataFrame,
    variable: str,
    year: str,
    cmap: str = "YlOrRd",
    scheme: str = "NaturalBreaks",
    n_classes: int = 5,
    save_path: Path = None,
):
    """
    matplotlib 기반 정적 코로플레스 지도를 생성합니다.

    Parameters
    ----------
    gdf       : GeoDataFrame   'value' 컬럼이 포함된 데이터
    variable  : str            변수명 (제목용)
    year      : str            연도 (제목용)
    cmap      : str            색상 팔레트 (기본 YlOrRd: 노란-주황-빨강)
    scheme    : str            분류 방법 (NaturalBreaks / Quantiles / EqualInterval)
    n_classes : int            색상 구간 수 (기본 5)
    save_path : Path           저장 경로

    색상 팔레트 추천:
    - 단방향 높을수록 위험: 'YlOrRd', 'Reds', 'OrRd'
    - 단방향 높을수록 좋음: 'YlGn', 'Greens', 'Blues'
    - 양방향 (평균 중심): 'RdBu_r', 'PiYG'
    """
    print(f"정적 지도 생성: {variable} ({year}년)")

    fig, ax = plt.subplots(1, 1, figsize=(13, 15))

    # 값이 있는 시군구만 색상 표시
    gdf_valid = gdf.dropna(subset=["value"])
    gdf_na = gdf[gdf["value"].isna()]

    # 분류 방법 선택
    classifier = getattr(mapclassify, scheme, None)
    if classifier is None:
        classifier = mapclassify.NaturalBreaks

    # 정상 데이터 지도
    gdf_valid.plot(
        column="value",
        ax=ax,
        cmap=cmap,
        scheme=scheme,
        k=n_classes,
        edgecolor="white",
        linewidth=0.3,
        legend=True,
        legend_kwds={
            "loc": "lower left",
            "fmt": "{:.0f}",
            "fontsize": 9,
            "title": variable,
            "title_fontsize": 10,
        },
    )

    # 데이터 없는 시군구는 옅은 회색
    if not gdf_na.empty:
        gdf_na.plot(ax=ax, color="#cccccc", edgecolor="white", linewidth=0.3)

    # 시도 경계선 강조 (SIDO_NM으로 dissolve)
    sido_boundaries = gdf.dissolve(by="SIDO_NM", as_index=False)
    sido_boundaries.boundary.plot(ax=ax, color="black", linewidth=0.8, alpha=0.7)

    ax.set_title(
        f"{variable} 시군구별 분포 ({year}년)\n분류: {scheme} ({n_classes}구간)",
        fontsize=14, pad=15,
    )
    ax.set_axis_off()

    # 결측 범례 추가
    if not gdf_na.empty:
        import matplotlib.patches as mpatches
        na_patch = mpatches.Patch(color="#cccccc", label="데이터 없음")
        existing_legend = ax.get_legend()
        if existing_legend:
            handles = existing_legend.legend_handles + [na_patch]
            labels = [t.get_text() for t in existing_legend.get_texts()] + ["데이터 없음"]
            ax.legend(handles=handles, labels=labels, loc="lower left",
                      fontsize=9, framealpha=0.9)

    plt.tight_layout()
    if save_path:
        plt.savefig(str(save_path), dpi=150, bbox_inches="tight")
        print(f"  저장: {save_path}")
    plt.close()


# ─────────────────────────────────────────────
# 2. 인터랙티브 지도 (folium)
# ─────────────────────────────────────────────

def make_interactive_choropleth(
    gdf: gpd.GeoDataFrame,
    variable: str,
    year: str,
    save_path: Path = None,
):
    """
    folium 기반 인터랙티브 코로플레스 지도를 생성합니다.
    마우스를 올리면 시군구명과 값이 표시됩니다.
    저장된 HTML 파일은 브라우저에서 열어 확인하세요.

    Parameters
    ----------
    gdf       : GeoDataFrame   'value' 컬럼이 포함된 데이터
    variable  : str            변수명
    year      : str            연도
    save_path : Path           저장 경로 (.html)
    """
    import folium
    from folium.features import GeoJsonTooltip

    print(f"인터랙티브 지도 생성: {variable} ({year}년)")

    # NaN 처리 (folium은 NaN을 못 처리)
    gdf_plot = gdf.copy()
    gdf_plot["value_display"] = gdf_plot["value"].fillna(0)
    gdf_plot["tooltip_value"] = gdf_plot["value"].apply(
        lambda x: f"{x:,.0f}" if pd.notna(x) else "데이터 없음"
    )

    # 한국 중심 좌표
    m = folium.Map(location=[36.5, 127.5], zoom_start=7, tiles="CartoDB positron")

    # 색상 스케일: 5분위수 기반
    valid_vals = gdf_plot["value"].dropna()
    if len(valid_vals) == 0:
        print("  경고: 유효 데이터 없음")
        return

    thresholds = list(np.nanpercentile(valid_vals, [0, 20, 40, 60, 80, 100]))

    choropleth = folium.Choropleth(
        geo_data=gdf_plot.__geo_interface__,
        name=variable,
        data=gdf_plot,
        columns=["SIGUNGU_CD", "value_display"],
        key_on="feature.properties.SIGUNGU_CD",
        fill_color="YlOrRd",
        fill_opacity=0.7,
        line_opacity=0.2,
        threshold_scale=thresholds,
        legend_name=f"{variable} ({year}년)",
        highlight=True,
    ).add_to(m)

    # 마우스 오버 툴팁 추가
    tooltip = GeoJsonTooltip(
        fields=["FULL_NM", "tooltip_value"],
        aliases=["시군구:", f"{variable}:"],
        style="font-size: 13px; font-family: 'Malgun Gothic', sans-serif;",
        sticky=True,
    )
    folium.GeoJson(
        gdf_plot.__geo_interface__,
        tooltip=tooltip,
        style_function=lambda x: {
            "fillOpacity": 0,
            "weight": 0,
        },
    ).add_to(m)

    folium.LayerControl().add_to(m)

    if save_path:
        m.save(str(save_path))
        print(f"  저장: {save_path}")
        print(f"  → 브라우저에서 열기: open '{save_path}'")


# ─────────────────────────────────────────────
# 3. 다중 연도 비교 지도 (subplot)
# ─────────────────────────────────────────────

def make_multi_year_choropleth(
    variable: str,
    years: list[str],
    cmap: str = "YlOrRd",
    save_path: Path = None,
):
    """
    여러 연도의 지도를 나란히 비교하는 서브플롯 지도를 생성합니다.

    Parameters
    ----------
    variable  : str        분석 변수명
    years     : list[str]  비교할 연도 목록 (예: ['2020','2021','2022','2023'])
    cmap      : str        색상 팔레트
    save_path : Path       저장 경로
    """
    print(f"다중 연도 비교 지도: {variable} / {years}")

    n = len(years)
    cols = min(n, 3)
    rows = (n + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(7 * cols, 8 * rows))
    if n == 1:
        axes = [[axes]]
    elif rows == 1:
        axes = [axes]

    # 전체 연도 걸쳐 공통 vmin/vmax 계산 (색상 일관성)
    all_vals = []
    gdfs = {}
    for yr in years:
        try:
            gdf = load_map_data(variable, yr)
            gdfs[yr] = gdf
            all_vals.extend(gdf["value"].dropna().tolist())
        except Exception as e:
            print(f"  {yr}년 데이터 로드 실패: {e}")

    if not all_vals:
        print("  오류: 데이터 없음")
        return

    vmin, vmax = np.percentile(all_vals, [2, 98])  # 극단값 제외

    norm = mcolors.Normalize(vmin=vmin, vmax=vmax)
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    sm.set_array([])

    for idx, yr in enumerate(years):
        row, col = divmod(idx, cols)
        ax = axes[row][col]

        if yr not in gdfs:
            ax.set_visible(False)
            continue

        gdf = gdfs[yr]
        gdf.plot(
            column="value",
            ax=ax,
            cmap=cmap,
            vmin=vmin, vmax=vmax,
            edgecolor="white",
            linewidth=0.2,
            missing_kwds={"color": "#dddddd"},
        )
        # 시도 경계선
        gdf.dissolve(by="SIDO_NM").boundary.plot(
            ax=ax, color="black", linewidth=0.6, alpha=0.6
        )
        ax.set_title(f"{yr}년", fontsize=12)
        ax.set_axis_off()

    # 비어있는 subplot 숨기기
    for idx in range(n, rows * cols):
        row, col = divmod(idx, cols)
        axes[row][col].set_visible(False)

    # 공통 컬러바
    cbar = fig.colorbar(sm, ax=axes, orientation="horizontal",
                        fraction=0.03, pad=0.02, shrink=0.6)
    cbar.set_label(variable, fontsize=11)

    fig.suptitle(f"{variable} 연도별 변화\n({years[0]}~{years[-1]}년)", fontsize=15, y=1.01)
    plt.tight_layout()

    if save_path:
        plt.savefig(str(save_path), dpi=150, bbox_inches="tight")
        print(f"  저장: {save_path}")
    plt.close()


# ─────────────────────────────────────────────
# 메인 실행
# ─────────────────────────────────────────────

def main():
    """
    지도 생성 목록을 정의하고 실행합니다.
    """
    print("=" * 60)
    print("코로플레스 지도 생성 시작")
    print("=" * 60)

    tasks = [
        # (변수명, 연도)
        ("환자수", "2023"),
        ("환자수", "2022"),
        ("요양급여비용", "2023"),
        ("입내원일수", "2023"),
        # ("고용률 (%)", "2023"),  # 주석 해제 시 활성화
    ]

    for variable, year in tasks:
        safe_var = variable.replace(" ", "_").replace("(", "").replace(")", "").replace("%", "pct")

        try:
            gdf = load_map_data(variable, year)

            # 1. 정적 지도
            static_path = OUT_MAPS / f"choropleth_정적_{safe_var}_{year}.png"
            make_static_choropleth(gdf, variable, year, save_path=static_path)

            # 2. 인터랙티브 지도
            html_path = OUT_MAPS / f"choropleth_인터랙티브_{safe_var}_{year}.html"
            make_interactive_choropleth(gdf, variable, year, save_path=html_path)

        except Exception as e:
            import traceback
            print(f"  오류: {variable}/{year} - {e}")
            traceback.print_exc()

    # 3. 다중 연도 비교 (2020~2023)
    try:
        multi_path = OUT_MAPS / "choropleth_연도비교_환자수_2020_2023.png"
        make_multi_year_choropleth(
            variable="환자수",
            years=["2020", "2021", "2022", "2023"],
            save_path=multi_path,
        )
    except Exception as e:
        import traceback
        print(f"  다중 연도 지도 오류: {e}")
        traceback.print_exc()

    print("\n모든 지도 생성 완료!")
    print(f"저장 위치: {OUT_MAPS}")


if __name__ == "__main__":
    main()
