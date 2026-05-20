"""
utils_region.py
===============
시군구 지역명·코드 표준화 유틸리티 모음

사용 방법 예시:
    from utils_region import normalize_region_name, name_to_sig_cd, build_sig_cd_map

설계 원칙:
- 어떤 형태의 지역명이 들어와도 "시도명 + 시군구명" 두 파트로 정리
- SIG_CD(5자리 행정구역코드)를 최우선 merge key로 사용
- SIG_CD가 없으면 표준화된 지역명으로 대체
"""

import re
import pandas as pd


# ─────────────────────────────────────────────
# 1. 시도 약어 → 전체명 매핑 테이블
#    (데이터에 따라 '서울', '서울특별시', '서울시' 등 다양하게 등장)
# ─────────────────────────────────────────────
SIDO_ALIASES = {
    "서울": "서울특별시",
    "서울시": "서울특별시",
    "부산": "부산광역시",
    "부산시": "부산광역시",
    "대구": "대구광역시",
    "대구시": "대구광역시",
    "인천": "인천광역시",
    "인천시": "인천광역시",
    "광주": "광주광역시",
    "광주시": "광주광역시",
    "대전": "대전광역시",
    "대전시": "대전광역시",
    "울산": "울산광역시",
    "울산시": "울산광역시",
    "세종": "세종특별자치시",
    "세종시": "세종특별자치시",
    "경기": "경기도",
    "경기도": "경기도",
    "강원": "강원특별자치도",
    "강원도": "강원특별자치도",
    "충북": "충청북도",
    "충청북도": "충청북도",
    "충남": "충청남도",
    "충청남도": "충청남도",
    "전북": "전북특별자치도",
    "전라북도": "전북특별자치도",
    "전남": "전라남도",
    "전라남도": "전라남도",
    "경북": "경상북도",
    "경상북도": "경상북도",
    "경남": "경상남도",
    "경상남도": "경상남도",
    "제주": "제주특별자치도",
    "제주도": "제주특별자치도",
}


# ─────────────────────────────────────────────
# 2. 시군구코드(SIG_CD) ↔ 지역명 기본 매핑 테이블
#    (통계청 2023년 기준 행정구역코드 일부 수록)
#    전체 목록은 KOSIS → 행정구역코드 참조
# ─────────────────────────────────────────────
SIG_CD_MAP = {
    # 서울
    "11110": ("서울특별시", "종로구"),
    "11140": ("서울특별시", "중구"),
    "11170": ("서울특별시", "용산구"),
    "11200": ("서울특별시", "성동구"),
    "11215": ("서울특별시", "광진구"),
    "11230": ("서울특별시", "동대문구"),
    "11260": ("서울특별시", "중랑구"),
    "11290": ("서울특별시", "성북구"),
    "11305": ("서울특별시", "강북구"),
    "11320": ("서울특별시", "도봉구"),
    "11350": ("서울특별시", "노원구"),
    "11380": ("서울특별시", "은평구"),
    "11410": ("서울특별시", "서대문구"),
    "11440": ("서울특별시", "마포구"),
    "11470": ("서울특별시", "양천구"),
    "11500": ("서울특별시", "강서구"),
    "11530": ("서울특별시", "구로구"),
    "11545": ("서울특별시", "금천구"),
    "11560": ("서울특별시", "영등포구"),
    "11590": ("서울특별시", "동작구"),
    "11620": ("서울특별시", "관악구"),
    "11650": ("서울특별시", "서초구"),
    "11680": ("서울특별시", "강남구"),
    "11710": ("서울특별시", "송파구"),
    "11740": ("서울특별시", "강동구"),
    # 부산
    "26110": ("부산광역시", "중구"),
    "26140": ("부산광역시", "서구"),
    "26170": ("부산광역시", "동구"),
    "26200": ("부산광역시", "영도구"),
    "26230": ("부산광역시", "부산진구"),
    "26260": ("부산광역시", "동래구"),
    "26290": ("부산광역시", "남구"),
    "26320": ("부산광역시", "북구"),
    "26350": ("부산광역시", "해운대구"),
    "26380": ("부산광역시", "사하구"),
    "26410": ("부산광역시", "금정구"),
    "26440": ("부산광역시", "강서구"),
    "26470": ("부산광역시", "연제구"),
    "26500": ("부산광역시", "수영구"),
    "26530": ("부산광역시", "사상구"),
    "26710": ("부산광역시", "기장군"),
    # 대구
    "27110": ("대구광역시", "중구"),
    "27140": ("대구광역시", "동구"),
    "27170": ("대구광역시", "서구"),
    "27200": ("대구광역시", "남구"),
    "27230": ("대구광역시", "북구"),
    "27260": ("대구광역시", "수성구"),
    "27290": ("대구광역시", "달서구"),
    "27710": ("대구광역시", "달성군"),
    "27720": ("대구광역시", "군위군"),
    # 인천
    "28110": ("인천광역시", "중구"),
    "28140": ("인천광역시", "동구"),
    "28177": ("인천광역시", "미추홀구"),
    "28185": ("인천광역시", "연수구"),
    "28200": ("인천광역시", "남동구"),
    "28237": ("인천광역시", "부평구"),
    "28245": ("인천광역시", "계양구"),
    "28260": ("인천광역시", "서구"),
    "28710": ("인천광역시", "강화군"),
    "28720": ("인천광역시", "옹진군"),
    # 광주
    "29110": ("광주광역시", "동구"),
    "29140": ("광주광역시", "서구"),
    "29155": ("광주광역시", "남구"),
    "29170": ("광주광역시", "북구"),
    "29200": ("광주광역시", "광산구"),
    # 대전
    "30110": ("대전광역시", "동구"),
    "30140": ("대전광역시", "중구"),
    "30170": ("대전광역시", "서구"),
    "30200": ("대전광역시", "유성구"),
    "30230": ("대전광역시", "대덕구"),
    # 울산
    "31110": ("울산광역시", "중구"),
    "31140": ("울산광역시", "남구"),
    "31170": ("울산광역시", "동구"),
    "31200": ("울산광역시", "북구"),
    "31710": ("울산광역시", "울주군"),
    # 세종
    "36110": ("세종특별자치시", "세종시"),
}

# 역방향 조회: (시도명, 시군구명) → SIG_CD
_REVERSE_MAP: dict[tuple, str] = {v: k for k, v in SIG_CD_MAP.items()}


def normalize_sido(raw: str) -> str:
    """
    시도명을 공식 전체명으로 변환합니다.
    예) '서울' → '서울특별시', '경기' → '경기도'

    Parameters
    ----------
    raw : str
        정제 전 시도명 문자열

    Returns
    -------
    str
        표준화된 시도 전체명. 매핑 실패 시 원본 반환.
    """
    raw = raw.strip()
    return SIDO_ALIASES.get(raw, raw)


def normalize_sigungu(raw: str) -> str:
    """
    시군구명의 앞뒤 공백, 특수문자를 제거하고 반환합니다.
    (현재는 단순 strip; 필요 시 확장)

    Parameters
    ----------
    raw : str
        정제 전 시군구명 문자열

    Returns
    -------
    str
        정제된 시군구명
    """
    return raw.strip()


def normalize_region_name(raw: str) -> dict:
    """
    다양한 형태의 지역명 문자열을 표준 부품으로 분해합니다.

    지원 입력 형태:
      - '서울특별시 종로구'
      - '서울 종로구'
      - '종로구'            (시도 정보 없을 때)
      - '서울종로구'         (띄어쓰기 없는 경우)

    Parameters
    ----------
    raw : str
        정제 전 지역명 문자열

    Returns
    -------
    dict with keys:
        sido      : 표준 시도명 (불명확하면 '')
        sigungu   : 시군구명
        full_name : 'sido sigungu' 형태 합성 문자열
    """
    raw = str(raw).strip()

    # 연도·숫자·괄호 등 노이즈 제거
    raw = re.sub(r"\(.*?\)", "", raw).strip()

    # '합계', '전국', '전체' 등 집계행 감지
    if raw in {"합계", "전국", "전체", "소계", "계", "-", "nan", ""}:
        return {"sido": "", "sigungu": raw, "full_name": raw}

    # 공백 기준으로 분리
    parts = raw.split()

    sido = ""
    sigungu = ""

    if len(parts) >= 2:
        sido_candidate = parts[0]
        sigungu_candidate = " ".join(parts[1:])
        sido = normalize_sido(sido_candidate)
        sigungu = normalize_sigungu(sigungu_candidate)
    elif len(parts) == 1:
        # 시도 접미어 패턴으로 분리 시도
        m = re.match(
            r"^(서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)"
            r"(특별시|광역시|특별자치시|도|특별자치도)?"
            r"(.+)$",
            parts[0],
        )
        if m:
            sido_raw = m.group(1) + (m.group(2) or "")
            sido = normalize_sido(sido_raw) if m.group(2) else normalize_sido(m.group(1))
            sigungu = normalize_sigungu(m.group(3))
        else:
            # 시도 정보 없이 시군구만 있는 경우
            sigungu = normalize_sigungu(parts[0])
    else:
        sigungu = raw

    full_name = f"{sido} {sigungu}".strip()
    return {"sido": sido, "sigungu": sigungu, "full_name": full_name}


def name_to_sig_cd(sido: str, sigungu: str) -> str:
    """
    시도명과 시군구명으로 SIG_CD(5자리 코드)를 조회합니다.
    매핑 테이블에 없으면 빈 문자열을 반환합니다.

    Parameters
    ----------
    sido    : str   표준 시도 전체명
    sigungu : str   시군구명

    Returns
    -------
    str   SIG_CD 5자리 문자열, 없으면 ''
    """
    return _REVERSE_MAP.get((sido, sigungu), "")


def build_sig_cd_map(df: pd.DataFrame, sido_col: str, sigungu_col: str) -> pd.Series:
    """
    DataFrame의 시도·시군구 컬럼을 읽어 SIG_CD 시리즈를 생성합니다.
    내장 매핑 테이블에 없는 지역은 '' 로 채워집니다.

    Parameters
    ----------
    df         : pd.DataFrame   대상 데이터프레임
    sido_col   : str            시도명 컬럼명
    sigungu_col: str            시군구명 컬럼명

    Returns
    -------
    pd.Series   SIG_CD 값들 (index는 df와 동일)

    사용 예시
    ---------
    df['SIG_CD'] = build_sig_cd_map(df, sido_col='시도', sigungu_col='시군구')
    """
    def _lookup(row):
        sido = normalize_sido(str(row[sido_col]))
        sigungu = normalize_sigungu(str(row[sigungu_col]))
        return name_to_sig_cd(sido, sigungu)

    return df.apply(_lookup, axis=1)


def detect_region_columns(df: pd.DataFrame) -> dict:
    """
    DataFrame 컬럼명에서 지역 관련 컬럼 후보를 자동 탐지합니다.

    Returns
    -------
    dict with keys:
        sig_cd_col      : SIG_CD 코드로 추정되는 컬럼명 (없으면 None)
        sido_col        : 시도명 컬럼 후보 (없으면 None)
        sigungu_col     : 시군구명 컬럼 후보 (없으면 None)
        region_col      : 시도+시군구 합쳐진 컬럼 후보 (없으면 None)
    """
    cols = list(df.columns)
    result = {
        "sig_cd_col": None,
        "sido_col": None,
        "sigungu_col": None,
        "region_col": None,
    }

    # SIG_CD 패턴: 5자리 숫자 코드이거나 컬럼명에 '코드' 포함
    sig_keywords = ["SIG_CD", "시군구코드", "행정구역코드", "4자리_행정구역시군구코드",
                    "행정구역시군구코드", "지역코드", "근무사업체소재지코드"]
    for col in cols:
        if col in sig_keywords or "시군구코드" in col:
            result["sig_cd_col"] = col
            break

    # 시도 컬럼
    sido_keywords = ["시도", "시도명", "광역시도", "행정구역별(1)", "시도별"]
    for col in cols:
        if col in sido_keywords or col.startswith("시도"):
            result["sido_col"] = col
            break

    # 시군구 컬럼
    sigungu_keywords = ["시군구", "시군구명", "행정구역별(2)", "시군구별(2)", "시군구별"]
    for col in cols:
        if col in sigungu_keywords:
            result["sigungu_col"] = col
            break

    # 시도+시군구 합친 컬럼
    region_keywords = ["행정구역", "지역", "지역명", "행정구역별", "읍면동명"]
    for col in cols:
        if col in region_keywords or "행정구역" in col:
            result["region_col"] = col
            break

    return result


def standardize_sig_cd(code) -> str:
    """
    다양한 형태의 SIG_CD를 5자리 문자열로 통일합니다.
    예) 11110 → '11110', 11110.0 → '11110', '1111' → '11110' (앞 0 채움)

    Parameters
    ----------
    code : int, float, str

    Returns
    -------
    str   5자리 SIG_CD 문자열, 변환 실패 시 ''
    """
    try:
        code_str = str(int(float(code)))
        return code_str.zfill(5)
    except Exception:
        return ""
