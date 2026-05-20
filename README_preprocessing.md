# 데이터 전처리 파이프라인 가이드

**연구 주제**: 시군구별 청년 당뇨병 진료 패턴과 지역 식생활 환경, 고용·인구·공간 요인의 연관성 분석

---

## 폴더 구조

```
대회/
├── 데이터/데이터-1차 정제/       ← 원본 공공데이터 (수정하지 말 것)
├── data_raw/
│   └── sdc_private/              ← SDC 방문 후 수령할 민간 데이터 보관 위치
├── data_clean/                   ← 공간 경계 데이터 (clean_boundary.gpkg)
├── data_intermediate/            ← 전처리 완료 중간 데이터
│   ├── standardized_long_format.csv   ★ 메인 분석 파일
│   └── region_code_candidates.csv
├── outputs/
│   ├── inventory/                ← 데이터 요약 보고서
│   │   ├── data_inventory.csv
│   │   ├── variable_candidates.csv
│   │   └── merge_key_report.csv
│   └── logs/
│       └── preprocess_log.txt
├── scripts/
│   ├── preprocess_all.py         ← 메인 실행 파일
│   ├── utils_region.py           ← 지역명 표준화 유틸리티
│   └── spatial_weight_template.py ← 공간가중치행렬 코드 템플릿
└── README_preprocessing.md       ← 이 파일
```

---

## 처리된 데이터 목록 (17개 파일)

| # | 파일명 | 데이터 유형 | 지역 단위 | SIG_CD 보유 | Merge Key |
|---|--------|------------|---------|------------|-----------|
| 1 | 202212_202312_연령별인구현황_연간.csv | 연령별 인구 | 시군구 | ✗ | 행정구역 |
| 2 | GRDP_시_군_구_*.csv | 지역내총생산 | 시군구 | ✗ | 행정구역별(1)+(2) |
| 3 | 지역별고용조사.csv | 고용조사 | 시군구 | ✗ | 행정구역별 |
| 4 | 지역별 당뇨병 진료현황(2019~2023).xlsx | 당뇨병 진료 | 시군구 | ✗ | 시도+시군구 |
| 5 | 지역별 당뇨병 진료현황(2020~2024).xlsx | 당뇨병 진료 | 시군구 | ✗ | 시도+시군구 |
| 6~9 | 시군구별_요양기관_현황_*.csv (4개) | 요양기관 현황 | 시군구 | ✗ | 시군구별(1)+(2) |
| 10 | 전국체육시설 현황(표준데이터).csv | 체육시설 | 시군구 | ✗ | 시도+시군구 |
| 11~14 | 상반기 경활조사 (2022~2025, 4개) | 경제활동인구 | 시군구 | ✓ | 4자리_행정구역시군구코드 |
| 15~17 | 하반기 경활조사 (2022~2024, 3개) | 경제활동인구 | 시군구 | ✓ | 행정구역코드 |

---

## 표준 Long Format 구조

모든 데이터를 아래 7개 컬럼으로 통일했습니다 (`data_intermediate/standardized_long_format.csv`):

| 컬럼 | 타입 | 설명 |
|------|------|------|
| SIG_CD | str | 시군구 5자리 행정구역코드 (없으면 빈 문자열) |
| SIG_KOR | str | 시군구 한글명 ('서울특별시 강남구' 형태) |
| year | str | 연도 ('2022', '2023' 등) |
| period | str | 기간 구분 ('연간', '상반기', '하반기') |
| variable_name | str | 변수명 |
| value | float | 값 |
| source_file | str | 원본 파일명 |

**현재 총 44,717행 (모든 소스 합산)**

---

## Merge 전략

### 우선 순위 1: SIG_CD 기준
경제활동인구조사 파일들은 `SIG_CD` 보유 → 직접 merge 가능

```python
import pandas as pd

long = pd.read_csv("data_intermediate/standardized_long_format.csv")

# SIG_CD가 있는 데이터만
df_with_code = long[long["SIG_CD"] != ""]

# SIG_CD + year 기준으로 pivot
pivot = df_with_code.pivot_table(
    index=["SIG_CD", "year"],
    columns="variable_name",
    values="value",
    aggfunc="first"
).reset_index()
```

### 우선 순위 2: SIG_KOR 기준 (지역명)
SIG_CD가 없는 파일은 정제된 지역명으로 merge:

```python
# SIG_KOR을 key로 먼저 merge 후, SIG_CD로 보완
from scripts.utils_region import normalize_region_name

df["SIG_KOR_clean"] = df["SIG_KOR"].apply(
    lambda x: normalize_region_name(x)["full_name"]
)
```

### 지역명 표준화 함수 (`scripts/utils_region.py`)

```python
from scripts.utils_region import normalize_region_name, normalize_sido

# 다양한 지역명 → 표준화
normalize_region_name("서울 종로구")
# → {'sido': '서울특별시', 'sigungu': '종로구', 'full_name': '서울특별시 종로구'}

normalize_region_name("서울특별시 강남구 (11680)")
# → {'sido': '서울특별시', 'sigungu': '강남구', 'full_name': '서울특별시 강남구'}

normalize_sido("경기")
# → '경기도'
```

---

## 주요 주의사항

### 1. 시간 기준 불일치
| 데이터 | 시간 단위 |
|--------|---------|
| 당뇨병 진료현황 | 연간 (2019~2024) |
| 고용조사 | 반기 (상반기/하반기) |
| 인구현황 | 연간 (2022~2023) |
| 경활조사 | 반기 |
| 체육시설 | 기준시점 미상 |

→ 분석 시 **연간 집계 기준**으로 통일 권장 (반기 → 연간 평균)

### 2. 하반기 경활조사 SIG_CD 컬럼명 차이
- 상반기: `4자리_행정구역시군구코드`
- 하반기: `행정구역코드`

→ `preprocess_all.py`에서 자동 감지 처리됨

### 3. 인구 데이터 숫자 형식
원본 CSV에 쉼표 포함 ('9,355,332') → `to_numeric_safe()` 함수로 처리

### 4. Shapefile 없음
시군구 경계 Shapefile이 없어 공간분석을 위해 별도 다운로드 필요:
- **SGIS 통계지리정보서비스**: https://sgis.kostat.go.kr
- **행정안전부 행정구역 경계**: https://www.data.go.kr
- 다운로드 후 `data_raw/` 또는 `data_clean/`에 저장 후 `preprocess_all.py` 재실행

---

## 변수 후보 목록 (주요)

`outputs/inventory/variable_candidates.csv` 참조

| 카테고리 | 주요 변수 | 소스 파일 |
|---------|---------|---------|
| **당뇨** | 요양급여비용, 입내원일수, 환자수 | 당뇨병 진료현황.xlsx |
| **의료** | 요양기관수 (유형별) | 시군구별_요양기관_현황.csv |
| **고용** | 고용률, 취업자수, 실업률 | 지역별고용조사.csv |
| **인구** | 연령구간별 인구수 (20~34세) | 연령별인구현황_연간.csv |
| **경제** | GRDP | GRDP_시_군_구.csv |
| **체육** | 체육시설수 | 전국체육시설현황.csv |
| **청년고용** | 청년_취업자수, 청년_총인원 | 상반기/하반기 경활조사 |

---

## SDC 방문 후 추가 데이터 연계

SDC 데이터 수령 후 `data_raw/sdc_private/` 폴더에 저장하고 아래 절차를 따르세요:

1. `data_raw/sdc_private/README_SDC.md` 에 안내된 merge 코드 사용
2. 필요 컬럼: `SIG_CD` (5자리), `year` (4자리 문자열)
3. `standardized_long_format.csv`와 동일한 7컬럼 구조로 변환 후 concat

**예상 SDC 데이터**:
- 카드소비 데이터 (음식점/편의점/배달 카테고리)
- 배달앱 주문 데이터 (시군구별)
- 편의점 점포수 및 매출

---

## 공간분석 준비

Shapefile 확보 후 아래 스크립트를 실행하면 자동으로 `clean_boundary.gpkg` 생성:

```bash
python scripts/preprocess_all.py
```

공간가중치행렬(Queen contiguity) 계산 코드는 `scripts/spatial_weight_template.py` 참조:

```bash
# 필요 패키지 설치
pip install geopandas libpysal esda

# 실행
python scripts/spatial_weight_template.py
```

---

## 재실행 방법

```bash
# 프로젝트 루트에서 실행
cd "/Users/choseohyeon/Desktop/대회"
python scripts/preprocess_all.py

# 필요 패키지 (최초 1회)
pip install pandas openpyxl geopandas libpysal esda
```

---

## 파일 수정 이력

| 날짜 | 내용 |
|------|------|
| 2026-05-20 | 초기 전처리 파이프라인 구축 (17개 파일, 44,717행 long format 생성) |
