# 데이터 전처리 및 공간분석 파이프라인

**연구 주제**: 시군구별 청년 당뇨병 진료 패턴과 지역 식생활 환경, 고용·인구·공간 요인의 연관성 분석  
**GitHub**: https://github.com/Siennacho/2026-  
**마지막 업데이트**: 2026-05-20

---

## 진행 현황 요약

| 단계 | 작업 | 상태 |
|------|------|------|
| 1 | 공공데이터 17개 파일 inventory 및 구조 파악 | ✅ 완료 |
| 2 | Long format 변환 (44,717행, 62개 변수) | ✅ 완료 |
| 3 | 지역명 표준화 유틸리티 | ✅ 완료 |
| 4 | 시군구 Shapefile 전처리 및 Merge 검증 (83.6%) | ✅ 완료 |
| 5 | 전역 Moran's I — 환자수 I=0.40, p<0.001 (유의) | ✅ 완료 |
| 6 | 국소 LISA 클러스터 지도 (HH/LL 핫스팟) | ✅ 완료 |
| 7 | 코로플레스 지도 (정적·연도비교) | ✅ 완료 |
| 8 | SDC 민간데이터 연계 placeholder | ✅ 완료 |
| 9 | GitHub push | ✅ 완료 |
| 10 | 청년 인구비율·의료접근성 변수 계산 | 🔴 미완료 |
| 11 | 분석 패널 데이터 (wide format) 구축 | 🔴 미완료 |
| 12 | 회귀 모형 (OLS → Spatial Lag/Error) | 🔴 미완료 |
| 13 | SDC 방문 후 카드소비·배달 데이터 연계 | 🔴 SDC 방문 후 |

---

## 폴더 구조

```
대회/
├── 데이터/데이터-1차 정제/       ← 원본 공공데이터 (수정하지 말 것)
│   └── BND_SIGUNGU_PG/           ← 시군구 경계 Shapefile
├── data_raw/
│   └── sdc_private/              ← SDC 방문 후 수령할 민간 데이터 보관 위치
├── data_clean/                   ← 공간 경계 데이터
│   ├── clean_boundary.gpkg       ← GeoPackage (geopandas 분석용)
│   └── clean_boundary.geojson    ← GeoJSON (웹 시각화용)
├── data_intermediate/            ← 전처리 완료 중간 데이터
│   ├── standardized_long_format.csv   ★ 메인 분석 파일 (44,717행)
│   └── region_code_candidates.csv
├── outputs/
│   ├── inventory/                ← 데이터 요약 보고서
│   │   ├── data_inventory.csv
│   │   ├── variable_candidates.csv
│   │   ├── merge_key_report.csv
│   │   ├── boundary_report.csv
│   │   ├── spatial_merge_report.csv
│   │   └── unmatched_regions.csv
│   ├── spatial/                  ← 공간분석 결과
│   │   ├── global_morans_i_*.csv
│   │   ├── local_morans_i_*.csv
│   │   ├── morans_scatter_*.png
│   │   └── lisa_cluster_map_*.png
│   ├── maps/                     ← 코로플레스 지도
│   │   ├── choropleth_정적_*.png
│   │   └── choropleth_연도비교_*.png
│   └── logs/
│       ├── preprocess_log.txt
│       └── spatial_merge_log.txt
└── scripts/
    ├── preprocess_all.py         ← 메인 전처리 파이프라인
    ├── utils_region.py           ← 지역명 표준화 유틸리티
    ├── spatial_merge_test.py     ← Shapefile 전처리 및 merge 검증
    ├── morans_i_template.py      ← Moran's I / LISA 분석
    ├── choropleth_template.py    ← 코로플레스 지도 생성
    └── spatial_weight_template.py ← 공간가중치행렬 코드 템플릿
```

---

## 처리된 데이터 목록 (17개 파일)

| # | 파일명 | 데이터 유형 | 지역 단위 | SIG_CD | Merge Key |
|---|--------|-----------|---------|--------|-----------|
| 1 | 202212_202312_연령별인구현황_연간.csv | 연령별 인구 | 시군구 | ✗ | 행정구역 |
| 2 | GRDP_시_군_구_*.csv | 지역내총생산 | 시군구 | ✗ | 행정구역별(1)+(2) |
| 3 | 지역별고용조사.csv | 고용조사 | 시군구 | ✗ | 행정구역별 |
| 4 | 지역별 당뇨병 진료현황(2019~2023).xlsx | 당뇨병 진료 | 시군구 | ✗ | 시도+시군구 |
| 5 | 지역별 당뇨병 진료현황(2020~2024).xlsx | 당뇨병 진료 | 시군구 | ✗ | 시도+시군구 |
| 6~9 | 시군구별_요양기관_현황_*.csv (4개) | 요양기관 현황 | 시군구 | ✗ | 시군구별(1)+(2) |
| 10 | 전국체육시설 현황(표준데이터).csv | 체육시설 | 시군구 | ✗ | 시도+시군구 |
| 11~14 | 상반기 경활조사 2022~2025 (4개) | 경제활동인구 | 시군구 | ✓ | 4자리_행정구역시군구코드 |
| 15~17 | 하반기 경활조사 2022~2024 (3개) | 경제활동인구 | 시군구 | ✓ | 행정구역코드 |

---

## Shapefile 정보

| 항목 | 내용 |
|------|------|
| 원본 파일 | `BND_SIGUNGU_PG.shp` |
| 기준일자 | 2025년 6월 30일 |
| 시군구 수 | 252개 |
| 원본 CRS | EPSG:5186 (TM) |
| 저장 CRS | EPSG:4326 (WGS84) |
| geometry 오류 | 없음 (모두 유효) |
| Merge 성공률 | 83.6% (당뇨 데이터 기준 249/252) |

---

## 공간분석 결과 요약

### 전역 Moran's I (Queen contiguity, 999회 순열 검정)

| 변수 | 연도 | Moran's I | p-value | 해석 |
|------|------|-----------|---------|------|
| 환자수 | 2022 | **0.3800** | 0.001 | 양의 공간자기상관 (유의) |
| 환자수 | 2023 | **0.4000** | 0.001 | 양의 공간자기상관 (유의) |
| 요양급여비용 | 2023 | **0.3380** | 0.001 | 양의 공간자기상관 (유의) |
| 입내원일수 | 2023 | **0.3634** | 0.001 | 양의 공간자기상관 (유의) |

→ **모든 지표에서 강한 양의 공간군집 확인** → 공간회귀모형 적용 필요

### 분석 모형 방향

Moran's I가 유의하므로 OLS 대신 **공간회귀모형** 사용 권장:

| 모형 | 설명 | 패키지 |
|------|------|--------|
| SLM (Spatial Lag) | 당뇨 환자수가 이웃 지역에 전파 효과 | `spreg` |
| SEM (Spatial Error) | 공간적으로 상관된 오차항 보정 | `spreg` |
| GWR | 지역마다 다른 계수 추정 | `mgwr` |

---

## 표준 Long Format 구조

`data_intermediate/standardized_long_format.csv` — 총 **44,717행 × 7열**

| 컬럼 | 타입 | 설명 |
|------|------|------|
| SIG_CD | str | 시군구 5자리 행정구역코드 (없으면 빈 문자열) |
| SIG_KOR | str | 시군구 한글명 ('서울특별시 강남구' 형태) |
| year | str | 연도 ('2022', '2023' 등) |
| period | str | 기간 구분 ('연간', '상반기', '하반기') |
| variable_name | str | 변수명 (62종) |
| value | float | 값 |
| source_file | str | 원본 파일명 |

**연도 범위**: 2019 ~ 2025 (변수별 상이)

---

## 변수 후보 목록

| 카테고리 | 주요 변수 | 소스 |
|---------|---------|------|
| **당뇨 (종속변수)** | 환자수, 요양급여비용, 입내원일수 | 당뇨병 진료현황.xlsx |
| **의료 접근성** | 요양기관수 (유형별) | 시군구별_요양기관_현황.csv |
| **고용** | 고용률, 취업자수 | 지역별고용조사.csv |
| **인구** | 연령구간별 인구수 (20~34세) | 연령별인구현황_연간.csv |
| **청년 고용** | 청년_취업자수, 청년_총인원 | 경활조사 상반기/하반기 |
| **경제** | GRDP | GRDP_시_군_구.csv |
| **체육** | 체육시설수 | 전국체육시설현황.csv |
| **식생활 (SDC 예정)** | 카드소비(음식/배달), 편의점 수 | SDC 민간데이터 |

---

## Merge 전략

### SIG_CD 기준 (경활조사)
```python
import pandas as pd

long = pd.read_csv("data_intermediate/standardized_long_format.csv")
df_code = long[long["SIG_CD"] != ""]

pivot = df_code.pivot_table(
    index=["SIG_CD", "year"],
    columns="variable_name",
    values="value",
    aggfunc="first"
).reset_index()
```

### SIG_KOR 기준 (당뇨·인구·고용 등)
```python
from scripts.spatial_merge_test import standardize_sig_kor

long["SIG_KOR_CLEAN"] = long["SIG_KOR"].apply(standardize_sig_kor)

import geopandas as gpd
gdf = gpd.read_file("data_clean/clean_boundary.gpkg", layer="sigungu_boundary")
merged = gdf.merge(long, left_on="FULL_NM", right_on="SIG_KOR_CLEAN", how="left")
```

---

## 주요 주의사항

| 항목 | 내용 |
|------|------|
| 시간 기준 불일치 | 고용조사·경활조사는 반기 → 분석 시 연간 평균으로 통일 권장 |
| SIG_CD 컬럼명 차이 | 상반기=`4자리_행정구역시군구코드`, 하반기=`행정구역코드` → 자동 처리됨 |
| 숫자 형식 | 인구 데이터에 쉼표 포함('9,355,332') → `to_numeric_safe()` 처리됨 |
| Shapefile 코드체계 | Shapefile SIGUNGU_CD ≠ KOSIS SIG_CD → 지역명 기준으로 merge 사용 |
| 폐지 행정구역 | 부천시 원미/소사/오정구(2014 폐지), 인천 남구→미추홀구(2018) 등 → 자동 보정됨 |

---

## SDC 방문 후 데이터 연계

수령 데이터를 `data_raw/sdc_private/` 에 저장 후 아래 코드 실행:

```python
import pandas as pd
from pathlib import Path

BASE_DIR = Path("/Users/choseohyeon/Desktop/대회")

# 기존 표준 데이터
base = pd.read_csv(BASE_DIR / "data_intermediate" / "standardized_long_format.csv")

# SDC 데이터 (예시: 카드소비)
sdc = pd.read_csv(BASE_DIR / "data_raw" / "sdc_private" / "sdc_card_spending.csv")
sdc["SIG_CD"] = sdc["SIG_CD"].astype(str).str.zfill(5)
sdc["year"] = sdc["year"].astype(str)

# Long format 변환 후 concat
sdc_long = sdc.melt(
    id_vars=["SIG_CD", "year"],
    var_name="variable_name",
    value_name="value"
)
sdc_long["SIG_KOR"] = ""
sdc_long["period"] = "연간"
sdc_long["source_file"] = "sdc_card_spending.csv"

combined = pd.concat([base, sdc_long], ignore_index=True)
combined.to_csv(BASE_DIR / "data_intermediate" / "standardized_long_format.csv",
                index=False, encoding="utf-8-sig")
```

---

## 스크립트 실행 순서

```bash
cd "/Users/choseohyeon/Desktop/대회"

# 1. 전처리 파이프라인 (데이터 추가 시 재실행)
python scripts/preprocess_all.py

# 2. Shapefile 전처리 및 merge 검증
python scripts/spatial_merge_test.py

# 3. Moran's I 및 LISA 분석
python scripts/morans_i_template.py

# 4. 코로플레스 지도 생성
python scripts/choropleth_template.py
```

---

## GitHub 업데이트 방법

```bash
cd "/Users/choseohyeon/Desktop/대회"
git add .
git commit -m "작업 내용 설명"
git push
```

---

## 파일 수정 이력

| 날짜 | 내용 |
|------|------|
| 2026-05-20 | 초기 전처리 파이프라인 구축 (17개 파일, 44,717행 long format 생성) |
| 2026-05-20 | Shapefile 전처리 (252개 시군구, EPSG:4326 변환, merge 83.6%) |
| 2026-05-20 | 전역 Moran's I (환자수 I=0.40, p<0.001), LISA 클러스터 지도 생성 |
| 2026-05-20 | 코로플레스 지도 생성 (정적 4장 + 연도비교 1장) |
| 2026-05-20 | GitHub 초기 push (github.com/Siennacho/2026-) |
