"""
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
