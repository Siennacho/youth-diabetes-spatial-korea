"""
spatial_merge_test.py
=====================
Shapefile 전처리 + standardized_long_format.csv와의 merge 검증

실행 방법:
    python scripts/spatial_merge_test.py

생성 파일:
    data_clean/clean_boundary.gpkg           ← GeoPackage (geopandas 분석용)
    data_clean/clean_boundary.geojson        ← GeoJSON (웹 시각화용)
    outputs/inventory/boundary_report.csv    ← Shapefile 기본 정보
    outputs/inventory/spatial_merge_report.csv ← merge 성공률
    outputs/inventory/unmatched_regions.csv  ← 매칭 실패 지역 목록
"""

import sys
import logging
import traceback
from pathlib import Path

import pandas as pd
import geopandas as gpd
from shapely.validation import make_valid

# ─────────────────────────────────────────────
# 경로 설정
# ─────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
SHP_PATH = BASE_DIR / "data_raw" / "shapefiles" / "BND_SIGUNGU_PG.shp"
LONG_CSV = BASE_DIR / "data_intermediate" / "standardized_long_format.csv"
DATA_CLEAN = BASE_DIR / "data_clean"
INVENTORY = BASE_DIR / "outputs" / "inventory"
LOG_DIR = BASE_DIR / "outputs" / "logs"

DATA_CLEAN.mkdir(parents=True, exist_ok=True)
INVENTORY.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(BASE_DIR / "scripts"))
from utils_region import normalize_region_name, normalize_sido

# ─────────────────────────────────────────────
# 로거 설정
# ─────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "spatial_merge_log.txt", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# 시도 코드 → 시도명 매핑 (Shapefile SIGUNGU_CD 앞 2자리 기준)
# 행정안전부 시도코드 기준
# ─────────────────────────────────────────────
SIDO_CODE_MAP = {
    "11": "서울특별시",
    "21": "부산광역시",
    "22": "대구광역시",
    "23": "인천광역시",
    "24": "광주광역시",
    "25": "대전광역시",
    "26": "울산광역시",
    "29": "세종특별자치시",
    "31": "경기도",
    "32": "강원특별자치도",
    "33": "충청북도",
    "34": "충청남도",
    "35": "전북특별자치도",
    "36": "전라남도",
    "37": "경상북도",
    "38": "경상남도",
    "39": "제주특별자치도",
}

# 시도 약어가 앞에 붙어 있어도 분리하면 안 되는 시군구명 (공식 명칭에 시도 약어 포함)
# 예) '부산진구' → 부산광역시 부산진구 (진구가 아님)
NO_STRIP_SIGUNGU = {
    "부산진구",   # 부산광역시 부산진구
    "부산대학교",
}

# 폐지·개명된 시군구 이름 → 현행 명칭 매핑 (한국 행정구역 개편 이력)
REGION_NAME_FIX = {
    "인천광역시 남구": "인천광역시 미추홀구",           # 2018년 미추홀구로 개명
    "경상남도 통합창원시": "경상남도 창원시",            # 통합창원시 → 창원시
    "충청북도 통합청주시": "충청북도 청주시",            # 통합청주시 → 청주시
    "경기도 남양주시 별내동": "",                        # 읍면동 단위
    "세종특별자치시 세종특별자치시": "세종특별자치시 세종시",  # 세종 특수케이스
    "부산광역시 진구": "부산광역시 부산진구",            # strip 과잉 보정
}

# 시(市) 접두어 제거 대상 목록 (고용조사에서 시군구명에 시명이 붙어있는 경우)
# 예) '성남수정구' → '수정구', '수원권선구' → '권선구'
CITY_PREFIXES_TO_STRIP = [
    "성남", "수원", "안양", "안산", "고양", "용인", "부천",
    "청주", "천안", "전주", "포항", "창원", "마산",
]

# 시도 약어 매핑 (long format에서 '서울 강남구' 같은 형태 처리용)
SIDO_ABBR_TO_FULL = {
    "서울": "서울특별시",
    "부산": "부산광역시",
    "대구": "대구광역시",
    "인천": "인천광역시",
    "광주": "광주광역시",
    "대전": "대전광역시",
    "울산": "울산광역시",
    "세종": "세종특별자치시",
    "경기": "경기도",
    "강원": "강원특별자치도",
    "충북": "충청북도",
    "충남": "충청남도",
    "전북": "전북특별자치도",
    "전남": "전라남도",
    "경북": "경상북도",
    "경남": "경상남도",
    "제주": "제주특별자치도",
}


def get_sido_from_code(sigungu_cd: str) -> str:
    """
    SIGUNGU_CD 앞 2자리로 시도명을 반환합니다.

    Parameters
    ----------
    sigungu_cd : str   예) '11010', '26010'

    Returns
    -------
    str   시도 전체명. 없으면 ''
    """
    prefix = str(sigungu_cd)[:2]
    return SIDO_CODE_MAP.get(prefix, "")


def standardize_sig_kor(raw: str) -> str:
    """
    long format의 SIG_KOR 값을 '시도전체명 시군구명' 형태로 통일합니다.

    처리 사례:
      '서울 강남구'          → '서울특별시 강남구'
      '서울특별시 강남구'     → '서울특별시 강남구'
      '부산 부산남구'         → '부산광역시 남구'   ← 시도명 중복 제거
      '인천 인천미추홀구'     → '인천광역시 미추홀구'
      '서울특별시 특별시'     → '' (시도 집계행 → 필터 대상)
      '합계' / '전국'        → ''

    Parameters
    ----------
    raw : str   정제 전 SIG_KOR 값

    Returns
    -------
    str   표준화된 '시도 시군구' 문자열. 집계행이면 ''
    """
    raw = str(raw).strip()
    if not raw or raw == "nan":
        return ""

    # 집계행 필터 (분석 대상이 아닌 합계 행)
    SKIP_KEYWORDS = {"합계", "전국", "전체", "소계", "계", "전체합계"}
    if raw in SKIP_KEYWORDS:
        return ""

    parts = raw.split()
    if len(parts) < 2:
        return ""   # 시도명만 있는 행은 집계행으로 처리

    sido_raw = parts[0]
    sigungu_raw = " ".join(parts[1:])

    # 시도 약어 → 전체명 변환
    sido_full = SIDO_ABBR_TO_FULL.get(sido_raw, sido_raw)

    # 시도 집계 행 감지 (예: '서울특별시 특별시', '부산광역시 광역시')
    sido_suffixes = {"특별시", "광역시", "특별자치시", "도", "특별자치도", "시"}
    if sigungu_raw in sido_suffixes:
        return ""   # 시도 합계행

    # 헤더행 / 집계행 추가 필터
    SKIP_KEYWORDS_SIGUNGU = {"소계", "합계", "행정구역별(1)", "행정구역별(2)",
                              "시군구별(1)", "시군구별(2)"}
    if sigungu_raw in SKIP_KEYWORDS_SIGUNGU or "행정구역별" in sigungu_raw:
        return ""

    # 출장소·사무소 등 행정 편의 단위 필터
    SKIP_SUFFIXES = ("출장소", "사무소", "청사", "분소")
    if sigungu_raw.endswith(SKIP_SUFFIXES):
        return ""

    # 시군구명에 시도 약어가 중복된 경우 제거
    # 단, NO_STRIP_SIGUNGU에 있는 이름은 그대로 유지
    # 예) '부산남구' → '남구' (O), '부산진구' → '부산진구' (X, NO_STRIP)
    if sigungu_raw not in NO_STRIP_SIGUNGU:
        for abbr in SIDO_ABBR_TO_FULL:
            if sigungu_raw.startswith(abbr) and len(sigungu_raw) > len(abbr):
                sigungu_raw = sigungu_raw[len(abbr):]
                break

    # 고용조사 형식: 붙어있는 시명+구명 사이에 '시 ' 삽입
    # 예) '성남수정구' → '성남시 수정구', '수원권선구' → '수원시 권선구'
    # (shapefile이 '경기도 성남시 수정구' 형태이므로 스트립이 아니라 삽입)
    for city_pfx in CITY_PREFIXES_TO_STRIP:
        if sigungu_raw.startswith(city_pfx) and len(sigungu_raw) > len(city_pfx):
            remainder = sigungu_raw[len(city_pfx):]
            # 구/시/군으로 끝나는 경우만 처리 (안전장치)
            if remainder.endswith(("구", "시", "군")) and len(remainder) >= 2:
                sigungu_raw = f"{city_pfx}시 {remainder}"
                break

    full = f"{sido_full} {sigungu_raw}"

    # 개명·폐지 지역 매핑 적용
    full = REGION_NAME_FIX.get(full, full)

    return full


# ─────────────────────────────────────────────
# Step 1. Shapefile 읽기 & 전처리
# ─────────────────────────────────────────────

def load_and_clean_shapefile(shp_path: Path) -> gpd.GeoDataFrame:
    """
    Shapefile을 읽고 기본 정제를 수행합니다.

    수행 작업:
    - EPSG:4326 (WGS84)으로 좌표계 변환 (웹지도·geojson 호환)
    - 유효하지 않은 geometry 자동 수정 (make_valid)
    - SIGUNGU_CD를 5자리 문자열로 통일
    - 시도명(SIDO_NM), 통합 지역명(FULL_NM), 정규화 키(MERGE_KEY) 컬럼 추가

    Parameters
    ----------
    shp_path : Path   .shp 파일 경로

    Returns
    -------
    gpd.GeoDataFrame   정제된 GeoDataFrame
    """
    logger.info(f"Shapefile 읽기: {shp_path}")
    gdf = gpd.read_file(str(shp_path))
    logger.info(f"  원본: {len(gdf)}행, CRS={gdf.crs}, 컬럼={list(gdf.columns)}")

    # ── geometry 유효성 검사 & 수정 ──
    invalid_mask = ~gdf.geometry.is_valid
    n_invalid = invalid_mask.sum()
    if n_invalid > 0:
        logger.warning(f"  유효하지 않은 geometry {n_invalid}개 → make_valid 적용")
        gdf.loc[invalid_mask, "geometry"] = gdf.loc[invalid_mask, "geometry"].apply(make_valid)
    else:
        logger.info("  geometry 모두 유효 (오류 없음)")

    # ── CRS 변환: EPSG:5186 → EPSG:4326 ──
    original_crs = gdf.crs
    if gdf.crs and gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(epsg=4326)
        logger.info(f"  CRS 변환: {original_crs} → EPSG:4326")

    # ── SIGUNGU_CD 5자리 문자열 통일 ──
    gdf["SIGUNGU_CD"] = gdf["SIGUNGU_CD"].astype(str).str.zfill(5)

    # ── 시도명 추가 (SIGUNGU_CD 앞 2자리 기반) ──
    gdf["SIDO_NM"] = gdf["SIGUNGU_CD"].apply(get_sido_from_code)

    # ── 통합 지역명: '서울특별시 종로구' 형태 ──
    gdf["FULL_NM"] = gdf["SIDO_NM"] + " " + gdf["SIGUNGU_NM"].str.strip()

    # ── merge용 정규화 키 (소문자·공백 제거) ──
    gdf["MERGE_KEY"] = gdf["FULL_NM"].str.replace(" ", "", regex=False).str.lower()

    logger.info(f"  정제 완료: {len(gdf)}행, CRS={gdf.crs}")
    return gdf


# ─────────────────────────────────────────────
# Step 2. Boundary 기본 리포트 생성
# ─────────────────────────────────────────────

def make_boundary_report(gdf: gpd.GeoDataFrame) -> pd.DataFrame:
    """
    Shapefile의 기본 정보를 요약한 DataFrame을 반환합니다.

    Returns
    -------
    pd.DataFrame   boundary_report 테이블
    """
    report = {
        "총_시군구_수": len(gdf),
        "기준일자": gdf["BASE_DATE"].iloc[0] if "BASE_DATE" in gdf.columns else "미상",
        "CRS": str(gdf.crs),
        "geometry_타입": str(gdf.geometry.geom_type.value_counts().to_dict()),
        "invalid_geometry_수": int((~gdf.geometry.is_valid).sum()),
        "시도별_시군구_수": str(gdf.groupby("SIDO_NM")["SIGUNGU_NM"].count().to_dict()),
        "SIGUNGU_CD_최소": gdf["SIGUNGU_CD"].min(),
        "SIGUNGU_CD_최대": gdf["SIGUNGU_CD"].max(),
        "FULL_NM_예시": str(gdf["FULL_NM"].head(5).tolist()),
    }
    df_report = pd.DataFrame([report])
    logger.info("\n=== Boundary 리포트 ===")
    for k, v in report.items():
        logger.info(f"  {k}: {v}")
    return df_report


# ─────────────────────────────────────────────
# Step 3. long format과 merge 검증
# ─────────────────────────────────────────────

def run_merge_test(
    gdf: gpd.GeoDataFrame, long_df: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Shapefile ↔ standardized_long_format.csv merge 가능성을 검증합니다.

    전략:
    1. SIG_KOR 표준화 → '시도전체명 시군구명' 형태로 통일
    2. FULL_NM(shapefile) ↔ SIG_KOR_CLEAN(long) 문자열 매칭
    3. 불일치 지역 목록 생성

    Parameters
    ----------
    gdf     : gpd.GeoDataFrame   정제된 Shapefile
    long_df : pd.DataFrame       standardized_long_format

    Returns
    -------
    (merge_report_df, unmatched_shp_df, unmatched_long_df)
    """
    logger.info("Merge 검증 시작")

    # ── Shapefile 쪽 MERGE_KEY 세트 ──
    shp_keys = set(gdf["FULL_NM"].str.replace(" ", "", regex=False).str.lower())
    shp_full_nm_set = set(gdf["FULL_NM"])

    # ── long format 쪽 SIG_KOR 표준화 ──
    # SIG_KOR이 있는 행만 (경활조사는 SIG_KOR이 빈 문자열)
    df_with_kor = long_df[long_df["SIG_KOR"].notna() & (long_df["SIG_KOR"] != "")].copy()
    df_with_kor["SIG_KOR_CLEAN"] = df_with_kor["SIG_KOR"].apply(standardize_sig_kor)

    # 고유 지역명 목록
    unique_kor = df_with_kor["SIG_KOR_CLEAN"].dropna().unique()

    matched = []
    unmatched_long = []

    for kor in unique_kor:
        if not kor or kor == "nan":
            continue
        # 정확 매칭 시도
        if kor in shp_full_nm_set:
            matched.append(kor)
        else:
            # fuzzy 시도: 공백 제거 후 비교
            kor_key = kor.replace(" ", "").lower()
            if kor_key in shp_keys:
                matched.append(kor)
                logger.debug(f"  공백제거 매칭: {kor}")
            else:
                unmatched_long.append(kor)

    # Shapefile에는 있지만 long format에 없는 지역
    long_key_set = set(
        k.replace(" ", "").lower()
        for k in unique_kor
        if k and k != "nan"
    )
    unmatched_shp = [
        {"FULL_NM": nm, "SIGUNGU_CD": row["SIGUNGU_CD"], "SIGUNGU_NM": row["SIGUNGU_NM"]}
        for _, row in gdf.iterrows()
        for nm in [row["FULL_NM"]]
        if nm.replace(" ", "").lower() not in long_key_set
    ]

    total_shp = len(gdf)
    total_long_unique = len(unique_kor)
    n_matched = len(matched)
    n_unmatched_long = len(unmatched_long)
    n_unmatched_shp = len(unmatched_shp)
    match_rate = n_matched / total_long_unique * 100 if total_long_unique > 0 else 0

    logger.info(f"  Shapefile 총 시군구: {total_shp}")
    logger.info(f"  long format 고유 SIG_KOR: {total_long_unique}")
    logger.info(f"  매칭 성공: {n_matched} ({match_rate:.1f}%)")
    logger.info(f"  long에만 있고 미매칭: {n_unmatched_long}")
    logger.info(f"  shp에만 있고 미매칭: {n_unmatched_shp}")

    # ── 리포트 DataFrames ──
    merge_report = pd.DataFrame([{
        "shapefile_총시군구수": total_shp,
        "long_format_고유SIG_KOR수": total_long_unique,
        "매칭_성공수": n_matched,
        "매칭_성공률(%)": round(match_rate, 2),
        "long_미매칭수": n_unmatched_long,
        "shp_미매칭수": n_unmatched_shp,
        "merge_전략": "FULL_NM (시도명+시군구명) 문자열 매칭",
        "비고": "SIG_CD 코드체계 불일치로 지역명 기준 merge 사용",
    }])

    df_unmatched = pd.DataFrame({
        "source": "long_format",
        "SIG_KOR_CLEAN": unmatched_long,
    })
    df_unmatched_shp = pd.DataFrame(unmatched_shp)
    if not df_unmatched_shp.empty:
        df_unmatched_shp["source"] = "shapefile"

    df_unmatched_all = pd.concat([df_unmatched, df_unmatched_shp], ignore_index=True)

    return merge_report, df_unmatched_all, df_with_kor


# ─────────────────────────────────────────────
# Step 4. GeoDataFrame에 당뇨병 데이터 붙이기 (merge 예시)
# ─────────────────────────────────────────────

def merge_diabetes_to_gdf(
    gdf: gpd.GeoDataFrame, long_df: pd.DataFrame, year: str = "2023"
) -> gpd.GeoDataFrame:
    """
    특정 연도의 당뇨병 환자수를 Shapefile에 병합합니다.
    (공간 시각화 및 Moran's I 계산 직전 단계)

    Parameters
    ----------
    gdf     : gpd.GeoDataFrame   정제된 Shapefile
    long_df : pd.DataFrame       standardized_long_format
    year    : str                분석 연도

    Returns
    -------
    gpd.GeoDataFrame   당뇨 데이터가 병합된 GeoDataFrame
    """
    logger.info(f"당뇨병 데이터 merge (연도={year})")

    # 당뇨병 환자수만 필터링
    diabetes = long_df[
        (long_df["variable_name"] == "환자수") &
        (long_df["year"] == year) &
        long_df["SIG_KOR"].notna()
    ].copy()

    if diabetes.empty:
        logger.warning(f"  {year}년 당뇨병 환자수 데이터 없음")
        return gdf

    # SIG_KOR 표준화
    diabetes["SIG_KOR_CLEAN"] = diabetes["SIG_KOR"].apply(standardize_sig_kor)
    diabetes = diabetes[["SIG_KOR_CLEAN", "value", "source_file"]].rename(
        columns={"value": f"당뇨환자수_{year}", "source_file": f"source_{year}"}
    )
    # 중복 시 첫 번째 값 사용 (2020~2024파일과 2019~2023파일이 겹치는 경우)
    diabetes = diabetes.drop_duplicates(subset=["SIG_KOR_CLEAN"])

    # Shapefile에 FULL_NM → SIG_KOR_CLEAN 매핑
    gdf_merge = gdf.copy()
    gdf_merge["SIG_KOR_CLEAN"] = gdf_merge["FULL_NM"]

    # merge
    merged = gdf_merge.merge(diabetes, on="SIG_KOR_CLEAN", how="left")
    n_filled = merged[f"당뇨환자수_{year}"].notna().sum()
    logger.info(f"  merge 완료: {n_filled}/{len(merged)} 시군구 당뇨 데이터 보유")

    return merged


# ─────────────────────────────────────────────
# Step 5. 저장
# ─────────────────────────────────────────────

def save_outputs(gdf_clean: gpd.GeoDataFrame, gdf_merged: gpd.GeoDataFrame):
    """
    정제된 GeoDataFrame을 GeoPackage / GeoJSON으로 저장합니다.

    Parameters
    ----------
    gdf_clean  : 기본 정제 GeoDataFrame
    gdf_merged : 당뇨 데이터 병합 GeoDataFrame
    """
    # ── GeoPackage 저장 (geopandas 분석용, 레이어 다중 저장 가능) ──
    gpkg_path = DATA_CLEAN / "clean_boundary.gpkg"
    gdf_clean.to_file(str(gpkg_path), driver="GPKG", layer="sigungu_boundary")
    if "당뇨환자수_2023" in gdf_merged.columns:
        gdf_merged.to_file(str(gpkg_path), driver="GPKG", layer="sigungu_diabetes_2023")
    logger.info(f"✓ GeoPackage 저장: {gpkg_path}")

    # ── GeoJSON 저장 (웹 시각화·folium 호환) ──
    geojson_path = DATA_CLEAN / "clean_boundary.geojson"
    # GeoJSON은 EPSG:4326만 지원하므로 확인
    if gdf_clean.crs.to_epsg() != 4326:
        gdf_clean = gdf_clean.to_crs(epsg=4326)
    gdf_clean.to_file(str(geojson_path), driver="GeoJSON")
    logger.info(f"✓ GeoJSON 저장: {geojson_path}")


# ─────────────────────────────────────────────
# 메인 실행
# ─────────────────────────────────────────────

def main():
    logger.info("=" * 60)
    logger.info("공간 merge 검증 시작")
    logger.info("=" * 60)

    try:
        # 1. Shapefile 읽기 & 정제
        gdf = load_and_clean_shapefile(SHP_PATH)

        # 2. boundary 리포트
        df_boundary = make_boundary_report(gdf)
        df_boundary.to_csv(INVENTORY / "boundary_report.csv", index=False, encoding="utf-8-sig")
        logger.info(f"✓ boundary_report.csv 저장")

        # 3. long format 읽기
        logger.info(f"\nlong format 읽기: {LONG_CSV}")
        long_df = pd.read_csv(LONG_CSV)
        logger.info(f"  {len(long_df):,}행 로드")

        # 4. merge 검증
        merge_report, df_unmatched, df_with_kor = run_merge_test(gdf, long_df)
        merge_report.to_csv(INVENTORY / "spatial_merge_report.csv", index=False, encoding="utf-8-sig")
        df_unmatched.to_csv(INVENTORY / "unmatched_regions.csv", index=False, encoding="utf-8-sig")
        logger.info(f"✓ spatial_merge_report.csv 저장")
        logger.info(f"✓ unmatched_regions.csv 저장 ({len(df_unmatched)}개 미매칭)")

        # 5. 당뇨 데이터 merge
        gdf_merged = merge_diabetes_to_gdf(gdf, long_df, year="2023")

        # 6. 저장
        save_outputs(gdf, gdf_merged)

    except Exception as e:
        logger.error(f"오류 발생: {e}\n{traceback.format_exc()}")
        raise

    logger.info("\n" + "=" * 60)
    logger.info("공간 merge 검증 완료!")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
