import html
import io
import json
import os
import re
import sqlite3
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots
from pykrx import stock as krx_stock

# ==============================================================================
# 1. 기본 설정 및 시드 테마 DB
# ==============================================================================
st.set_page_config(
    page_title="국내 주식 자금 흐름 추적 & 테마·대장주 발굴 시스템",
    layout="wide",
    initial_sidebar_state="expanded",
)

DATA_DIR = Path("./data")
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "moneyflow.db"
DART_CORP_CACHE = DATA_DIR / "dart_corp_codes.json"


def get_secret(key: str, default: str = "") -> str:
    """Streamlit Cloud Secrets 또는 환경변수에서 키를 안전하게 읽습니다."""
    try:
        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    val = os.getenv(key)
    return val.strip() if val else default


THEME_SCORE_WEIGHTS = {
    "거래대금 증가율": 25.0,
    "외국인·기관 순매수": 20.0,
    "테마 내 상승 종목 확산": 15.0,
    "거래량 증가": 15.0,
    "시장 대비 상대강도": 15.0,
    "상승 지속성 및 추세": 10.0,
}

STOCK_SCORE_WEIGHTS = {
    "테마 및 산업 성장성": 20.0,
    "기업 경쟁력 및 사업성": 15.0,
    "재무 건전성": 15.0,
    "외국인·기관 수급": 20.0,
    "기술적 분석": 20.0,
    "최근 이슈 및 촉매": 10.0,
}

DEFAULT_FILTERS = {
    "max_5d_return": 10.0,
    "min_vol_ratio": 2.0,
    "min_up_days_5d": 3,
    "min_mkt_cap_uk": 1000,
    "max_stocks": 2000,
}

STAGE_COLORS = {
    "1단계: 자금 유입 초기": "#2E86DE",
    "2단계: 수급 유입 확대": "#10AC84",
    "3단계: 테마 확산": "#F79F1F",
    "4단계: 과열 및 집중": "#EE5253",
    "5단계: 자금 이탈": "#576574",
    "관망/중립": "#8395A7",
}

THEME_SEED_DB = {
    "AI 반도체": {
        "industry_stage": "성장 중 (고속 확장기)",
        "outlook": "글로벌 빅테크 AI 데이터센터 CAPEX 확대에 따라 AI 가속기·패키징·설계 생태계 중장기 성장 지속",
        "stocks": {
            "000660": ("글로벌 HBM 및 AI 서버용 DRAM 선도 공급사", "핵심 메모리 공급사", 98),
            "005930": ("파운드리·HBM·AI 서버 메모리 종합 반도체 기업", "종합 반도체 IDM", 95),
            "042700": ("HBM 제조 핵심 공정인 TC본더 글로벌 1위 장비사", "핵심 후공정 장비", 95),
            "007660": ("AI 가속기용 초다층 MLB 기판 글로벌 주요 공급사", "핵심 PCB 기판", 92),
            "058470": ("AI 칩 테스트 소켓·핀 공급사", "테스트 부품", 88),
            "403870": ("AI·차량용 고성능 SoC 설계 전문 디자인하우스", "반도체 디자인", 85),
            "399720": ("CXL·AI 반도체 팹리스 IP/설계 기업", "반도체 IP/설계", 82),
        },
    },
    "HBM": {
        "industry_stage": "성장 중",
        "outlook": "HBM3E에서 HBM4로의 세대 전환과 적층 단수 증가로 본딩·검사 장비 및 소재 수요 확대",
        "stocks": {
            "000660": ("엔비디아향 HBM 주력 공급 및 시장 점유율 선도", "HBM 제조 대장", 99),
            "005930": ("HBM3E/HBM4 양산 및 공급망 확대 추진", "HBM 제조사", 93),
            "042700": ("HBM 적층용 TC본더 핵심 장비 공급", "본딩 장비", 96),
            "039030": ("HBM 레이저 어닐링·다이싱 장비 공급", "레이저 후공정 장비", 90),
            "084370": ("HBM 리플로우·본딩 장비 개발 및 공급", "후공정 장비", 86),
            "319660": ("HBM 웨이퍼 검사·계측 장비 공급", "검사 장비", 88),
            "095340": ("HBM 테스트 소켓 공급", "테스트 부품", 85),
        },
    },
    "반도체 장비": {
        "industry_stage": "성숙~재성장(미세화·후공정)",
        "outlook": "선단 공정 미세화 및 어드밴스드 패키징 투자 사이클에 연동",
        "stocks": {
            "042700": ("후공정 본딩 및 패키지 장비 주력", "후공정 장비", 95),
            "039030": ("레이저 마커·어닐링·그루빙 장비", "전/후공정 장비", 92),
            "240810": ("ALD/CVD 전공정 증착 장비 주력", "전공정 증착 장비", 94),
            "036930": ("반도체 증착(ALD) 장비 글로벌 기술력 보유", "전공정 장비", 90),
            "089030": ("메모리·비메모리 번인 테스터 장비", "테스트 장비", 88),
            "131970": ("반도체 패키징·테스트 OSAT 및 관련 장비 연계", "후공정 테스트", 84),
        },
    },
    "반도체 소재": {
        "industry_stage": "성장 중 (국산화·고순도화)",
        "outlook": "공정 미세화와 단수 증가로 식각가스·전구체·포토레지스트 소모량 구조적 증가",
        "stocks": {
            "357780": ("반도체 식각액·전구체 등 핵심 케미칼 공급", "핵심 공정 소재", 95),
            "005290": ("포토레지스트(PR)·신너 등 노광 공정 핵심 소재", "노광 소재", 95),
            "272290": ("전공정 웨이퍼/소재 공급", "기판/소재", 84),
            "064760": ("식각 공정용 실리콘 카바이드(SiC) 링 주력", "식각 파츠", 93),
            "036830": ("특수가스 및 전구체 소재 공급", "공정 가스/소재", 88),
            "092040": ("EUV/반도체 블랭크마스크 소재", "노광 마스크 소재", 90),
        },
    },
    "전력 인프라": {
        "industry_stage": "성장 중 (슈퍼사이클)",
        "outlook": "북미 노후 전력망 교체 + AI 데이터센터 전력 수요 급증으로 초고압 변압기·전선 수주 장기화",
        "stocks": {
            "267260": ("초고압 변압기·차단기 북미 수출 선도 기업", "초고압 전력기기", 98),
            "298040": ("초고압 변압기·스태콤(STATCOM) 글로벌 수주 확대", "초고압 전력기기", 96),
            "010120": ("배전반·전력기기·초고압 변압기 북미 데이터센터 공급", "배전/전력기기", 96),
            "006260": ("자회사 LS전선·LS일렉트릭 통해 전선·전력망 수직계열화", "전력/전선 지주", 90),
            "001440": ("초고압 케이블 및 해저케이블 제조", "전력 케이블", 92),
            "103590": ("초고압·배전 변압기 북미 수출 비중 높음", "변압기 전문", 91),
            "007810": ("배전 변압기 및 전력기기 생산", "배전기기", 84),
        },
    },
    "데이터센터": {
        "industry_stage": "성장 중",
        "outlook": "AI 학습·추론 트래픽 급증으로 하이퍼스케일 데이터센터 증설 및 액침냉각·전력관리 수요 급증",
        "stocks": {
            "267260": ("데이터센터용 대용량 변압기·전력 설비 공급", "전력 인프라", 90),
            "010120": ("데이터센터 배전 시스템·UPS 전력 솔루션 공급", "배전 솔루션", 92),
            "018260": ("국내외 데이터센터(IDC) 운영 및 클라우드 인프라 사업", "IDC 운영", 90),
            "030200": ("국내 주요 IDC(KT클라우드) 인프라 보유", "IDC 인프라", 85),
            "017670": ("AI 데이터센터 투자 및 글로벌 액침냉각 협력", "AI DC 사업자", 86),
            "108320": ("서버·데이터센터용 반도체 및 관련 부품 연계", "부품", 78),
        },
    },
    "로봇": {
        "industry_stage": "성장 초기~확장",
        "outlook": "인구 고령화·인건비 상승 및 피지컬 AI 발전으로 협동로봇·휴머노이드·감속기 상용화 가속",
        "stocks": {
            "277810": ("휴머노이드·협동로봇 자체 개발 및 삼성전자 지분 투자", "휴머노이드/협동로봇", 97),
            "454910": ("글로벌 협동로봇 라인업 및 북미·유럽 판매망 보유", "협동로봇", 96),
            "090710": ("산업용 로봇 및 2차전지·반도체 물류 자동화 로봇", "산업용 로봇", 90),
            "056080": ("로봇 핵심 부품인 정밀 감속기·모션제어 국산화", "핵심 부품(감속기)", 92),
            "108490": ("로봇용 액추에이터(다이나믹셀) 글로벌 공급", "핵심 부품(액추에이터)", 93),
            "232140": ("AMR 자율주행 물류로봇 및 스마트팩토리", "물류로봇", 86),
        },
    },
    "자율주행": {
        "industry_stage": "성장 초기",
        "outlook": "SDV(소프트웨어 중심 차량) 전환 및 ADAS 고도화로 차량용 카메라·레이더·지도 소프트웨어 확대",
        "stocks": {
            "307950": ("현대차그룹 차량용 SW·내비게이션·자율주행 플랫폼 핵심", "자율주행 SW", 96),
            "012330": ("ADAS 센서·제동·조향 등 자율주행 전장 핵심 모듈", "전장 모듈", 93),
            "204320": ("자율주행 핵심 제동·조향(SbW) 및 ADAS 시스템", "샤시/ADAS", 92),
            "365270": ("자율주행용 차량용 통신(V2X)·반도체", "통신/반도체", 84),
            "069510": ("자율주행·전장 SW 검증 및 솔루션", "SW 솔루션", 85),
        },
    },
    "방산": {
        "industry_stage": "성장 중 (수출 구조적 확대)",
        "outlook": "유럽·중동·아시아 재무장 기조 속에 K-방산의 빠른 납기와 가성비로 수주잔고 역대급 유지",
        "stocks": {
            "012450": ("K9 자주포·천무 다연장로켓·항공엔진 K-방산 대표주", "지상/항공 방산", 99),
            "064350": ("K2 전차 폴란드 및 글로벌 수출 주력", "지상 방산(전차)", 97),
            "079550": ("천궁-II 지대공 유도무기·정밀유도무기 전문", "유도무기/방공", 97),
            "047810": ("KF-21·FA-50 전투기 및 우주항공 체계 종합", "항공 방산", 96),
            "272210": ("방산 레이더(AESA)·전술통신·위성 시스템", "방산 전자/레이더", 94),
            "103140": ("탄약·포탄 방산 부문 실적 기여", "탄약/소재", 88),
        },
    },
    "조선": {
        "industry_stage": "성장 중 (친환경 교체·MRO 사이클)",
        "outlook": "친환경 선박 교체 수요, 선가 상승에 따른 실적 턴어라운드 및 미국 해군 함정 MRO 협력 확대",
        "stocks": {
            "329180": ("글로벌 1위 조선사, LNG선 및 특수선(함정) 경쟁력", "대형 조선사", 98),
            "042660": ("특수선(잠수함·함정) 및 미 해군 MRO 사업 선도", "특수선/조선", 97),
            "010140": ("FLNG 및 친환경 LNG 운반선 수주 강점", "대형 조선사", 95),
            "009540": ("HD현대 조선 중간지주 및 선박엔진 사업", "조선 지주", 94),
            "082740": ("선박용 저속엔진 제조, 선박 발주 증가 직접 수혜", "선박 엔진", 93),
            "017960": ("LNG선 화물창 초저온 보냉재 핵심 공급사", "조선 기자재", 92),
        },
    },
    "원전": {
        "industry_stage": "재성장 (SMR·해외 원전 수주)",
        "outlook": "탄소중립 및 AI 전력 확보를 위한 글로벌 대형 원전 건설 재개와 소형모듈원전(SMR) 상용화",
        "stocks": {
            "034020": ("원전 주기기(원자로·증기발생기) 및 글로벌 SMR 핵심 제작사", "원전 주기기/SMR", 98),
            "052690": ("원자력 발전소 종합 설계 독점적 지위", "원전 설계", 96),
            "051600": ("원전 경상정비 및 해체·유지보수 전문", "원전 정비", 94),
            "000720": ("대형 원전 시공 및 미국 홀텍 SMR 협력", "원전 시공", 92),
            "094820": ("원전 계측제어시스템(MMIS) 및 감시 장비 공급", "원전 계측제어", 90),
            "033130": ("원전용 밸브 및 배관 기자재 공급", "원전 기자재", 84),
        },
    },
    "바이오": {
        "industry_stage": "성장 중 (기술수출·CDMO)",
        "outlook": "ADC·비만치료제·SC제형 변경 플랫폼 기술수출 및 글로벌 바이오의약품 CDMO 수요 확대",
        "stocks": {
            "207940": ("글로벌 1위 규모 바이오의약품 CDMO 기업", "바이오 CDMO", 98),
            "068270": ("바이오시밀러·신약(짐펜트라) 글로벌 상업화", "바이오시밀러/신약", 96),
            "196170": ("피하주사(SC) 제형 변경 플랫폼 글로벌 기술수출", "플랫폼 신약", 96),
            "141080": ("ADC 항체약물접합체 플랫폼 글로벌 기술이전", "ADC 신약", 95),
            "000100": ("렉라자 FDA 승인 등 글로벌 항암 신약 상업화", "전통제약/신약", 92),
            "087010": ("장기지속형 약물전달(비만치료제 등) 플랫폼", "약물전달 플랫폼", 90),
        },
    },
    "의료기기": {
        "industry_stage": "성장 중 (미용·진단·임플란트 수출)",
        "outlook": "글로벌 미용의료기기·치과용 스캐너·체외진단·의료AI 수출 확대 및 소모품 반복 매출 구조",
        "stocks": {
            "214150": ("슈링크·볼뉴머 등 피부미용 의료기기 및 소모품 글로벌 수출", "미용 의료기기", 97),
            "214450": ("리쥬란 등 재생의학·에스테틱 의료기기 고성장", "에스테틱 의료기기", 95),
            "328130": ("암 진단·치료용 의료 AI 소프트웨어 글로벌 상용화", "의료 AI", 93),
            "145720": ("치과용 임플란트·디지털 덴티스트리 수출", "치과 의료기기", 91),
            "099190": ("혈당측정기 및 연속혈당측정기(CGM) 개발·제조", "체외진단/CGM", 92),
            "096530": ("분자진단 시약 및 진단 플랫폼 글로벌 공급", "체외진단", 88),
        },
    },
    "화장품": {
        "industry_stage": "재성장 (북미·글로벌 인디 K-뷰티)",
        "outlook": "북미·유럽·일본 중심 K-뷰티 수출 호조로 대형 ODM 및 인디 브랜드 실적 동반 성장",
        "stocks": {
            "278470": ("메디큐브·뷰티 디바이스 북미 중심 글로벌 고성장", "뷰티 브랜드/디바이스", 96),
            "192820": ("글로벌 1위 화장품 ODM 제조사", "화장품 ODM", 96),
            "161890": ("선케어·스킨케어 중심 대형 화장품 ODM", "화장품 ODM", 95),
            "090430": ("글로벌 브랜드 포트폴리오 및 북미(코스알엑스) 확장", "대형 브랜드", 93),
            "257720": ("K-뷰티 글로벌 B2B 유통 플랫폼 핵심", "화장품 유통", 94),
            "241710": ("화장품 용기·패키징 ODM 공급", "화장품 부자재", 87),
        },
    },
    "2차전지": {
        "industry_stage": "조정 후 재도약 모색",
        "outlook": "전기차 캐즘 단기 조정 이후 저가형 배터리·전고체·북미 ESS 수요로 중장기 반등 모색",
        "stocks": {
            "373220": ("글로벌 셀 메이커, 북미 전기차·ESS 생산 거점 보유", "배터리 셀", 98),
            "006400": ("각형 배터리 및 전고체 배터리 선도 개발", "배터리 셀", 96),
            "247540": ("하이니켈 양극재 글로벌 선도 공급사", "양극재 소재", 95),
            "003670": ("양극재·음극재 동시 생산하는 핵심 소재 기업", "양극/음극재", 94),
            "066970": ("테슬라향 하이니켈 양극재 공급", "양극재 소재", 91),
            "348370": ("북미 현지 전해액 생산 거점 보유", "전해액 소재", 90),
        },
    },
    "전기차": {
        "industry_stage": "성장 중 (전동화 전환기)",
        "outlook": "하이브리드 병행 및 보급형 전기차 출시 확대로 완성차·전동화 부품 경쟁 재편",
        "stocks": {
            "005380": ("글로벌 전기차(아이오닉) 및 하이브리드 선도 완성차", "완성차", 96),
            "000270": ("EV 시리즈 글로벌 판매 확대 및 높은 수익성", "완성차", 96),
            "012330": ("전기차 구동모터·PE시스템·배터리시스템(BSA) 공급", "전동화 부품", 94),
            "018880": ("전기차 열관리(히트펌프) 시스템 글로벌 공급", "열관리 부품", 92),
            "373220": ("전기차용 리튬이온 배터리 셀 주력 공급", "배터리 셀", 93),
        },
    },
    "ESS": {
        "industry_stage": "성장 중",
        "outlook": "신재생에너지 확대와 AI 데이터센터 전력 안정화 수요로 북미 유틸리티용 LFP ESS 급성장",
        "stocks": {
            "373220": ("북미 ESS 전용 라인 확대 및 대규모 수주", "ESS 배터리 셀", 96),
            "006400": ("전력용 ESS(SBB) 글로벌 수주 확대", "ESS 시스템/셀", 95),
            "010120": ("ESS 전력변환장치(PCS) 및 에너지관리시스템(EMS)", "ESS 전력제어", 92),
            "267260": ("ESS 연계 변전·배전 전력 솔루션", "ESS 인프라", 85),
            "348370": ("ESS용 배터리 전해액 소재 연계", "ESS 소재", 82),
        },
    },
    "우주항공": {
        "industry_stage": "성장 초기",
        "outlook": "저궤도 위성통신·우주발사체·우주항공청 출범 등 민간 뉴스페이스 생태계 확장",
        "stocks": {
            "012450": ("누리호 체계종합 및 항공기 엔진 제작 핵심", "발사체/엔진", 97),
            "047810": ("항공기·위성 본체 제작 및 우주 체계 종합", "항공기/위성", 96),
            "272210": ("저궤도 통신위성·SAR 위성 탑재체 기술 보유", "위성 탑재체", 95),
            "099320": ("초소형 지구관측 위성 제조 및 영상 서비스", "위성 제조", 94),
            "189300": ("저궤도 위성통신용 안테나 글로벌 시장 점유율 1위", "위성 안테나", 94),
            "424870": ("우주발사체 부품 및 위성 관련 기술", "우주 부품", 85),
        },
    },
    "양자컴퓨터": {
        "industry_stage": "도입기 (연구·초기 상용화)",
        "outlook": "양자암호통신(QKD)·양자내성암호(PQC) 보안 분야부터 단계적 상용화 진행 중 (단기 변동성 큼)",
        "stocks": {
            "017670": ("양자암호통신(IDQ) 자회사 및 글로벌 양자 보안 생태계 투자", "양자통신/보안", 90),
            "121800": ("양자암호통신용 광소자·광트랜시버 기술", "양자 광부품", 86),
            "307750": ("양자내성암호(PQC) 보안 칩·솔루션", "양자 보안", 85),
            "263770": ("양자암호 보안 관련 솔루션 연계", "보안 솔루션", 80),
        },
    },
    "사이버보안": {
        "industry_stage": "성장 중",
        "outlook": "AI 기반 사이버 공격 증가, 제로트러스트 보안 의무화 및 클라우드 전환으로 기업 보안 지출 확대",
        "stocks": {
            "053800": ("국내 대표 엔드포인트·네트워크 통합 사이버보안 기업", "종합 보안", 97),
            "263860": ("네트워크 접근제어(NAC)·EDR 제로트러스트 보안 주력", "네트워크/EDR 보안", 95),
            "052400": ("보안관제·방화벽·클라우드 보안 서비스", "보안관제/솔루션", 92),
            "217270": ("웹방화벽(WAF)·클라우드 보안(SECaaS) 전문", "클라우드 보안", 92),
            "041440": ("DB·웹 보안 및 인증 솔루션", "인증/보안", 88),
        },
    },
}


# ==============================================================================
# 2. SQLite 로컬 DB 관리 (세션 중 이력·관심목록·리포트 저장)
# ==============================================================================
class DBManager:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def _connect(self):
        return sqlite3.connect(self.db_path)

    def init_db(self):
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS theme_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    base_date TEXT NOT NULL,
                    saved_at TEXT NOT NULL,
                    theme_name TEXT NOT NULL,
                    score REAL,
                    stage TEXT,
                    val_chg_1d_pct REAL,
                    val_ratio_5d REAL,
                    total_val_uk REAL,
                    frgn_inst_net_uk REAL,
                    up_ratio_pct REAL,
                    leader_name TEXT,
                    leader_ticker TEXT,
                    UNIQUE(base_date, theme_name)
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS watchlist (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_type TEXT NOT NULL,
                    name TEXT NOT NULL,
                    code TEXT,
                    memo TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(item_type, name, code)
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS saved_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    stock_name TEXT NOT NULL,
                    base_date TEXT NOT NULL,
                    verdict TEXT,
                    total_score REAL,
                    html_content TEXT NOT NULL,
                    metadata_json TEXT,
                    created_at TEXT NOT NULL
                )
            """)
            conn.commit()

    def save_theme_snapshot(self, base_date: str, df_themes: pd.DataFrame):
        if df_themes is None or df_themes.empty:
            return
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            cur = conn.cursor()
            for _, row in df_themes.iterrows():
                cur.execute("""
                    INSERT OR REPLACE INTO theme_snapshots (
                        base_date, saved_at, theme_name, score, stage,
                        val_chg_1d_pct, val_ratio_5d, total_val_uk,
                        frgn_inst_net_uk, up_ratio_pct, leader_name, leader_ticker
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    base_date, now, str(row.get("테마", "")),
                    float(row.get("수급 점수", 0)), str(row.get("단계", "")),
                    float(row.get("전일대비 거래대금(%)", 0)),
                    float(row.get("5일평균대비 거래대금(배)", 0)),
                    float(row.get("테마 거래대금(억)", 0)),
                    float(row.get("외인+기관 5일순매수(억)", 0)),
                    float(row.get("상승 종목 비율(%)", 0)),
                    str(row.get("대장주", "")), str(row.get("대장주코드", "")),
                ))
            conn.commit()

    def get_theme_history(self, limit: int = 200) -> pd.DataFrame:
        with self._connect() as conn:
            return pd.read_sql_query(
                "SELECT * FROM theme_snapshots ORDER BY base_date DESC, score DESC LIMIT ?",
                conn, params=(limit,)
            )

    def save_watchlist(self, item_type: str, name: str, code: str = "", memo: str = ""):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO watchlist (item_type, name, code, memo, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, (item_type, name, code, memo, now))
            conn.commit()

    def get_watchlist(self) -> pd.DataFrame:
        with self._connect() as conn:
            return pd.read_sql_query("SELECT * FROM watchlist ORDER BY created_at DESC", conn)

    def delete_watchlist(self, item_id: int):
        with self._connect() as conn:
            conn.execute("DELETE FROM watchlist WHERE id = ?", (item_id,))
            conn.commit()

    def save_report(self, ticker: str, stock_name: str, base_date: str,
                    verdict: str, total_score: Optional[float], html_content: str, metadata: dict) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO saved_reports (
                    ticker, stock_name, base_date, verdict, total_score,
                    html_content, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ticker, stock_name, base_date, verdict,
                float(total_score) if total_score is not None else None,
                html_content, json.dumps(metadata, ensure_ascii=False), now
            ))
            conn.commit()
            return cur.lastrowid

    def get_saved_reports(self, limit: int = 50) -> pd.DataFrame:
        with self._connect() as conn:
            return pd.read_sql_query(
                """SELECT id, ticker, stock_name, base_date, verdict, total_score, created_at
                   FROM saved_reports ORDER BY created_at DESC LIMIT ?""",
                conn, params=(limit,)
            )

    def get_report_by_id(self, report_id: int) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM saved_reports WHERE id = ?", (report_id,)).fetchone()
            if not row:
                return {}
            cols = ["id", "ticker", "stock_name", "base_date", "verdict",
                    "total_score", "html_content", "metadata_json", "created_at"]
            return dict(zip(cols, row))


# ==============================================================================
# 3. 데이터 수집 엔진 (KRX · OpenDART · 뉴스 · KIS 선택 연동)
# ==============================================================================
def _retry(fn: Callable, retries: int = 3, delay: float = 0.6):
    last_err = None
    for i in range(retries):
        try:
            return fn()
        except Exception as e:
            last_err = e
            time.sleep(delay * (i + 1))
    raise last_err


class MarketDataProvider:
    def __init__(self):
        self.kis_app_key = get_secret("KIS_APP_KEY")
        self.kis_app_secret = get_secret("KIS_APP_SECRET")
        self.kis_base_url = get_secret("KIS_BASE_URL", "https://openapi.koreainvestment.com:9443")
        self._kis_token = None
        self._kis_token_exp = 0.0

    def get_latest_trading_date(self, ref_date: Optional[str] = None) -> str:
        dt = datetime.strptime(ref_date, "%Y%m%d") if ref_date else datetime.now()
        for offset in range(12):
            cand = (dt - timedelta(days=offset)).strftime("%Y%m%d")
            try:
                df = krx_stock.get_market_ohlcv_by_ticker(cand, market="KOSPI")
                if df is not None and not df.empty and df["거래대금"].sum() > 0:
                    return cand
            except Exception:
                continue
        raise RuntimeError("KRX 최근 영업일 시세 조회 실패 (일시적 KRX 접속 지연일 수 있습니다).")

    def get_recent_trading_dates(self, base_date: str, n: int = 65) -> List[str]:
        end_dt = datetime.strptime(base_date, "%Y%m%d")
        start_dt = end_dt - timedelta(days=int(n * 1.8) + 25)
        df_idx = _retry(lambda: krx_stock.get_index_ohlcv_by_date(
            start_dt.strftime("%Y%m%d"), base_date, "1001"
        ))
        if df_idx is None or df_idx.empty:
            raise RuntimeError("KOSPI 영업일 캘린더 조회 실패")
        dates = [d.strftime("%Y%m%d") for d in df_idx.index if d.strftime("%Y%m%d") <= base_date]
        return dates[-n:]

    def _get_ohlcv_all(self, date_str: str) -> pd.DataFrame:
        try:
            df = _retry(lambda: krx_stock.get_market_ohlcv_by_ticker(date_str, market="ALL"))
            if df is not None and not df.empty:
                return df
        except Exception:
            pass
        df_kp = _retry(lambda: krx_stock.get_market_ohlcv_by_ticker(date_str, market="KOSPI"))
        df_kq = _retry(lambda: krx_stock.get_market_ohlcv_by_ticker(date_str, market="KOSDAQ"))
        return pd.concat([df_kp, df_kq])

    def _get_investor_net_all(self, start_date: str, end_date: str, investor: str) -> pd.DataFrame:
        dfs = []
        for mkt in ("KOSPI", "KOSDAQ"):
            try:
                part = _retry(lambda m=mkt: krx_stock.get_market_net_purchases_of_equities_by_ticker(
                    start_date, end_date, market=m, investor=investor
                ))
                if part is not None and not part.empty:
                    dfs.append(part)
            except Exception:
                continue
        return pd.concat(dfs) if dfs else pd.DataFrame()

    def get_market_overview(self, base_date: str) -> Dict:
        dates = self.get_recent_trading_dates(base_date, n=6)
        prev_date = dates[-2] if len(dates) >= 2 else base_date
        start_5d = dates[0]

        kp = _retry(lambda: krx_stock.get_index_ohlcv_by_date(start_5d, base_date, "1001"))
        kq = _retry(lambda: krx_stock.get_index_ohlcv_by_date(start_5d, base_date, "2001"))
        df_today = self._get_ohlcv_all(base_date)
        df_prev = self._get_ohlcv_all(prev_date)

        total_val_today = float(df_today["거래대금"].sum()) / 1e8
        total_val_prev = float(df_prev["거래대금"].sum()) / 1e8 if not df_prev.empty else np.nan
        val_chg_pct = ((total_val_today - total_val_prev) / total_val_prev * 100) if total_val_prev else 0.0

        def _idx_sum(df_i):
            if df_i is None or df_i.empty:
                return {"close": np.nan, "chg_1d": 0.0, "chg_5d": 0.0}
            last = float(df_i["종가"].iloc[-1])
            prev = float(df_i["종가"].iloc[-2]) if len(df_i) >= 2 else last
            first = float(df_i["종가"].iloc[0])
            return {
                "close": round(last, 2),
                "chg_1d": round((last / prev - 1) * 100, 2) if prev else 0.0,
                "chg_5d": round((last / first - 1) * 100, 2) if first else 0.0,
            }

        return {
            "base_date": base_date,
            "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "data_source": "KRX (pykrx 일봉 기준)",
            "kospi": _idx_sum(kp),
            "kosdaq": _idx_sum(kq),
            "total_val_uk": round(total_val_today, 1),
            "val_chg_1d_pct": round(val_chg_pct, 2),
            "up_cnt": int((df_today["등락률"] > 0).sum()),
            "down_cnt": int((df_today["등락률"] < 0).sum()),
            "flat_cnt": int((df_today["등락률"] == 0).sum()),
        }

    def get_universe_snapshot(
        self,
        base_date: str,
        max_stocks: int = 2000,
        progress_cb: Optional[Callable[[float, str], None]] = None,
    ) -> Tuple[pd.DataFrame, Dict]:
        def _prog(p, msg):
            if progress_cb:
                progress_cb(min(max(p, 0.0), 1.0), msg)

        _prog(0.05, "영업일 캘린더 및 상장 종목 목록 조회 중...")
        dates = self.get_recent_trading_dates(base_date, n=62)
        d0, d_prev = dates[-1], dates[-2]
        d3 = dates[-4] if len(dates) >= 4 else dates[0]
        d5 = dates[-6] if len(dates) >= 6 else dates[0]
        d20 = dates[-21] if len(dates) >= 21 else dates[0]
        d60 = dates[0]
        last_20_dates = dates[-20:]
        last_5_dates = dates[-5:]

        kp_tickers = set(_retry(lambda: krx_stock.get_market_ticker_list(d0, market="KOSPI")))
        kq_tickers = set(_retry(lambda: krx_stock.get_market_ticker_list(d0, market="KOSDAQ")))

        _prog(0.12, "시가총액·거래대금 기준 데이터 수집 중...")
        df_cap = _retry(lambda: krx_stock.get_market_cap_by_ticker(d0, market="ALL"))
        df_today = self._get_ohlcv_all(d0)
        df_base = df_today.copy()
        df_base["시가총액"] = df_cap["시가총액"].reindex(df_base.index)
        df_base["상장주식수"] = df_cap["상장주식수"].reindex(df_base.index)
        df_base["시장"] = [
            "KOSPI" if t in kp_tickers else ("KOSDAQ" if t in kq_tickers else "기타")
            for t in df_base.index
        ]
        df_base = df_base[df_base["시장"].isin(["KOSPI", "KOSDAQ"])].copy()
        df_base["종목명"] = [krx_stock.get_market_ticker_name(t) for t in df_base.index]

        df_base = df_base.sort_values("거래대금", ascending=False).head(max_stocks).copy()
        universe_idx = df_base.index
        total_mkt_val = max(float(df_today["거래대금"].sum()), 1.0)

        val_matrix, vol_matrix, chg_matrix, close_ref = {}, {}, {}, {}
        for i, dt_str in enumerate(last_20_dates):
            _prog(0.15 + 0.45 * (i + 1) / len(last_20_dates), f"KRX 일별 시세 수집 ({i+1}/{len(last_20_dates)}): {dt_str}")
            df_d = self._get_ohlcv_all(dt_str).reindex(universe_idx)
            val_matrix[dt_str] = df_d["거래대금"].fillna(0.0)
            vol_matrix[dt_str] = df_d["거래량"].fillna(0.0)
            chg_matrix[dt_str] = df_d["등락률"].fillna(0.0)
            if dt_str in (d_prev, d3, d5, d20):
                close_ref[dt_str] = df_d["종가"]

        _prog(0.62, "60일 기준 종가 및 지수 수익률 계산 중...")
        close_ref[d60] = self._get_ohlcv_all(d60).reindex(universe_idx)["종가"]
        if d20 not in close_ref:
            close_ref[d20] = self._get_ohlcv_all(d20).reindex(universe_idx)["종가"]

        val_df = pd.DataFrame(val_matrix, index=universe_idx)
        vol_df = pd.DataFrame(vol_matrix, index=universe_idx)
        chg_df = pd.DataFrame(chg_matrix, index=universe_idx)

        prev5_cols = last_5_dates[:-1] if len(last_5_dates) > 1 else last_5_dates
        prev20_cols = last_20_dates[:-1] if len(last_20_dates) > 1 else last_20_dates

        df_base["5일평균거래대금"] = val_df[prev5_cols].mean(axis=1)
        df_base["20일평균거래대금"] = val_df[prev20_cols].mean(axis=1)
        df_base["전일거래대금"] = val_df[d_prev] if d_prev in val_df.columns else val_df.iloc[:, -2]
        df_base["5일평균거래량"] = vol_df[prev5_cols].mean(axis=1)

        df_base["전일대비거래대금증가율"] = np.where(
            df_base["전일거래대금"] > 0, (df_base["거래대금"] / df_base["전일거래대금"] - 1.0) * 100.0, 0.0
        )
        df_base["5일대비거래대금배수"] = np.where(
            df_base["5일평균거래대금"] > 0, df_base["거래대금"] / df_base["5일평균거래대금"], 0.0
        )
        df_base["거래량배수"] = np.where(
            df_base["5일평균거래량"] > 0, df_base["거래량"] / df_base["5일평균거래량"], 0.0
        )
        df_base["거래회전율"] = np.where(
            df_base["상장주식수"] > 0, (df_base["거래량"] / df_base["상장주식수"]) * 100.0, 0.0
        )
        df_base["시장거래대금비중"] = (df_base["거래대금"] / total_mkt_val) * 100.0
        df_base["최근5일상승일수"] = (chg_df[last_5_dates] > 0).sum(axis=1)

        def _cum_ret(ref_key):
            ref = close_ref.get(ref_key)
            if ref is None:
                return pd.Series(np.nan, index=universe_idx)
            return np.where((ref > 0) & ref.notna(), (df_base["종가"] / ref - 1.0) * 100.0, np.nan)

        df_base["3일등락률"] = _cum_ret(d3)
        df_base["5일등락률"] = _cum_ret(d5)
        df_base["20일등락률"] = _cum_ret(d20)
        df_base["60일등락률"] = _cum_ret(d60)

        kp_idx = _retry(lambda: krx_stock.get_index_ohlcv_by_date(d5, d0, "1001"))
        kq_idx = _retry(lambda: krx_stock.get_index_ohlcv_by_date(d5, d0, "2001"))
        kp_ret5 = ((kp_idx["종가"].iloc[-1] / kp_idx["종가"].iloc[0]) - 1) * 100 if len(kp_idx) >= 2 else 0.0
        kq_ret5 = ((kq_idx["종가"].iloc[-1] / kq_idx["종가"].iloc[0]) - 1) * 100 if len(kq_idx) >= 2 else 0.0
        bench_5d = np.where(df_base["시장"] == "KOSPI", kp_ret5, kq_ret5)
        df_base["시장대비상대강도5일"] = df_base["5일등락률"] - bench_5d

        flow_specs = [
            ("외국인", d0, d0, "외국인순매수1일"),
            ("외국인", last_5_dates[0], d0, "외국인순매수5일"),
            ("외국인", last_20_dates[0], d0, "외국인순매수20일"),
            ("기관합계", d0, d0, "기관순매수1일"),
            ("기관합계", last_5_dates[0], d0, "기관순매수5일"),
            ("기관합계", last_20_dates[0], d0, "기관순매수20일"),
            ("개인", d0, d0, "개인순매수1일"),
        ]
        flow_available = True
        for idx_f, (inv, s_dt, e_dt, col_val) in enumerate(flow_specs):
            _prog(0.68 + 0.28 * (idx_f + 1) / len(flow_specs), f"투자자별 수급 수집: {inv} ({s_dt}~{e_dt})")
            df_inv = self._get_investor_net_all(s_dt, e_dt, inv)
            if df_inv.empty or "순매수거래대금" not in df_inv.columns:
                df_base[col_val] = 0.0
                flow_available = False
            else:
                df_base[col_val] = df_inv["순매수거래대금"].reindex(universe_idx).fillna(0.0)

        df_base["시가총액(억)"] = df_base["시가총액"] / 1e8
        df_base["거래대금(억)"] = df_base["거래대금"] / 1e8
        df_base["5일평균거래대금(억)"] = df_base["5일평균거래대금"] / 1e8
        df_base.index.name = "종목코드"

        meta = {
            "base_date": d0,
            "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "data_source": "KRX (pykrx 일봉·순매수거래대금 기준)",
            "flow_unit": "순매수 거래대금(억 원)",
            "flow_available": flow_available,
            "kospi_ret5": round(float(kp_ret5), 2),
            "kosdaq_ret5": round(float(kq_ret5), 2),
            "last_5_dates": last_5_dates,
            "daily_val_5d": val_df[last_5_dates] / 1e8,
        }
        _prog(1.0, "전체 시장 데이터 수집 완료")
        return df_base, meta

    def get_stock_ohlcv_history(self, ticker: str, base_date: str, days: int = 365) -> pd.DataFrame:
        end_dt = datetime.strptime(base_date, "%Y%m%d")
        start_str = (end_dt - timedelta(days=int(days * 1.4))).strftime("%Y%m%d")
        df_ohlcv = _retry(lambda: krx_stock.get_market_ohlcv_by_date(start_str, base_date, ticker))
        if df_ohlcv is None or df_ohlcv.empty:
            return pd.DataFrame()
        df_ohlcv = df_ohlcv.copy()
        if "등락률" not in df_ohlcv.columns:
            df_ohlcv["등락률"] = df_ohlcv["종가"].pct_change().fillna(0.0) * 100.0
        try:
            df_cap = _retry(lambda: krx_stock.get_market_cap_by_date(start_str, base_date, ticker))
            if df_cap is not None and not df_cap.empty:
                df_ohlcv["시가총액"] = df_cap["시가총액"].reindex(df_ohlcv.index)
                df_ohlcv["거래대금"] = df_cap["거래대금"].reindex(df_ohlcv.index)
        except Exception:
            df_ohlcv["거래대금"] = df_ohlcv["종가"] * df_ohlcv["거래량"]
            df_ohlcv["시가총액"] = np.nan
        return df_ohlcv

    def get_index_history(self, market: str, base_date: str, days: int = 365) -> pd.DataFrame:
        end_dt = datetime.strptime(base_date, "%Y%m%d")
        start_str = (end_dt - timedelta(days=int(days * 1.4))).strftime("%Y%m%d")
        idx_code = "1001" if market == "KOSPI" else "2001"
        return _retry(lambda: krx_stock.get_index_ohlcv_by_date(start_str, base_date, idx_code))

    def get_stock_investor_history(self, ticker: str, base_date: str, days: int = 110):
        end_dt = datetime.strptime(base_date, "%Y%m%d")
        start_str = (end_dt - timedelta(days=days)).strftime("%Y%m%d")
        try:
            df_val = _retry(lambda: krx_stock.get_market_trading_value_by_date(start_str, base_date, ticker))
        except Exception:
            df_val = pd.DataFrame()
        try:
            df_vol = _retry(lambda: krx_stock.get_market_trading_volume_by_date(start_str, base_date, ticker))
        except Exception:
            df_vol = pd.DataFrame()
        try:
            df_frgn = _retry(lambda: krx_stock.get_exhaustion_rates_of_foreign_investment_by_date(start_str, base_date, ticker))
        except Exception:
            df_frgn = pd.DataFrame()
        return df_val, df_vol, df_frgn

    def get_stock_fundamentals_krx(self, ticker: str, base_date: str) -> Dict:
        try:
            end_dt = datetime.strptime(base_date, "%Y%m%d")
            start_str = (end_dt - timedelta(days=15)).strftime("%Y%m%d")
            df = _retry(lambda: krx_stock.get_market_fundamental_by_date(start_str, base_date, ticker))
            if df is not None and not df.empty:
                row = df.iloc[-1]
                return {
                    "available": True,
                    "base_date": df.index[-1].strftime("%Y-%m-%d"),
                    "PER": float(row.get("PER", np.nan)),
                    "PBR": float(row.get("PBR", np.nan)),
                    "EPS": float(row.get("EPS", np.nan)),
                    "DIV": float(row.get("DIV", np.nan)),
                    "source": "KRX (pykrx)",
                }
        except Exception as e:
            return {"available": False, "error": str(e)}
        return {"available": False, "error": "데이터 없음"}

    def get_kis_realtime_price(self, ticker: str) -> Dict:
        if not (self.kis_app_key and self.kis_app_secret):
            return {"available": False, "reason": "KIS API 키 미설정 (KRX 일봉 데이터 기준)"}
        try:
            if not self._kis_token or time.time() > self._kis_token_exp:
                res = requests.post(
                    f"{self.kis_base_url}/oauth2/tokenP",
                    json={"grant_type": "client_credentials", "appkey": self.kis_app_key, "appsecret": self.kis_app_secret},
                    timeout=10,
                )
                res.raise_for_status()
                self._kis_token = res.json()["access_token"]
                self._kis_token_exp = time.time() + 3600 * 12

            headers = {
                "authorization": f"Bearer {self._kis_token}",
                "appkey": self.kis_app_key,
                "appsecret": self.kis_app_secret,
                "tr_id": "FHKST01010100",
            }
            resp = requests.get(
                f"{self.kis_base_url}/uapi/domestic-stock/v1/quotations/inquire-price",
                headers=headers,
                params={"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": ticker},
                timeout=10,
            )
            resp.raise_for_status()
            out = resp.json().get("output", {})
            return {
                "available": True,
                "price": int(out.get("stck_prpr", 0)),
                "chg_rate": float(out.get("prdy_ctrt", 0.0)),
                "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "source": "한국투자증권 Open API (실시간)",
            }
        except Exception as e:
            return {"available": False, "reason": f"KIS 호출 오류: {e}"}


class DartProvider:
    BASE_URL = "https://opendart.fss.or.kr/api"

    def __init__(self):
        self.api_key = get_secret("DART_API_KEY")
        self._corp_map = None

    def is_available(self) -> bool:
        return bool(self.api_key)

    def _load_corp_map(self) -> Dict[str, str]:
        if self._corp_map is not None:
            return self._corp_map
        if DART_CORP_CACHE.exists():
            with open(DART_CORP_CACHE, "r", encoding="utf-8") as f:
                self._corp_map = json.load(f)
                return self._corp_map
        if not self.api_key:
            return {}
        resp = requests.get(f"{self.BASE_URL}/corpCode.xml", params={"crtfc_key": self.api_key}, timeout=30)
        resp.raise_for_status()
        mapping = {}
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            xml_bytes = zf.read(zf.namelist()[0])
        root = ET.fromstring(xml_bytes)
        for item in root.findall("list"):
            sc = (item.findtext("stock_code") or "").strip()
            cc = (item.findtext("corp_code") or "").strip()
            if sc and cc:
                mapping[sc] = cc
        with open(DART_CORP_CACHE, "w", encoding="utf-8") as f:
            json.dump(mapping, f, ensure_ascii=False)
        self._corp_map = mapping
        return mapping

    def get_company_info(self, ticker: str) -> Dict:
        if not self.api_key:
            return {"available": False, "reason": "DART_API_KEY 미설정"}
        try:
            cc = self._load_corp_map().get(ticker, "")
            if not cc:
                return {"available": False, "reason": "DART 고유번호 매핑 없음"}
            data = requests.get(f"{self.BASE_URL}/company.json", params={"crtfc_key": self.api_key, "corp_code": cc}, timeout=15).json()
            if data.get("status") != "000":
                return {"available": False, "reason": data.get("message", "DART 오류")}
            return {
                "available": True,
                "corp_name": data.get("corp_name", ""),
                "ceo_nm": data.get("ceo_nm", ""),
                "est_dt": data.get("est_dt", ""),
                "hm_url": data.get("hm_url", ""),
                "adres": data.get("adres", ""),
                "source": "금융감독원 OpenDART",
            }
        except Exception as e:
            return {"available": False, "reason": f"DART 오류: {e}"}

    def get_recent_disclosures(self, ticker: str, days: int = 90) -> Tuple[List[Dict], Dict]:
        if not self.api_key:
            return [], {"available": False, "reason": "DART_API_KEY 미설정"}
        try:
            cc = self._load_corp_map().get(ticker, "")
            if not cc:
                return [], {"available": False, "reason": "DART 고유번호 없음"}
            end_dt = datetime.now()
            start_dt = end_dt - timedelta(days=days)
            data = requests.get(
                f"{self.BASE_URL}/list.json",
                params={"crtfc_key": self.api_key, "corp_code": cc, "bgn_de": start_dt.strftime("%Y%m%d"), "end_de": end_dt.strftime("%Y%m%d"), "page_count": 30},
                timeout=15,
            ).json()
            if data.get("status") == "013":
                return [], {"available": True, "count": 0, "source": "금융감독원 OpenDART"}
            if data.get("status") != "000":
                return [], {"available": False, "reason": data.get("message", "공시 조회 오류")}
            items = [
                {
                    "title": r.get("report_nm", ""),
                    "date": r.get("rcept_dt", ""),
                    "submitter": r.get("flr_nm", ""),
                    "link": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r.get('rcept_no', '')}",
                }
                for r in data.get("list", [])
            ]
            return items, {"available": True, "count": len(items), "source": "금융감독원 OpenDART"}
        except Exception as e:
            return [], {"available": False, "reason": f"공시 오류: {e}"}

    def _parse_amt(self, val: str) -> float:
        try:
            return float(str(val).replace(",", "").strip()) / 1e8
        except Exception:
            return float("nan")

    def get_financial_summary(self, ticker: str, years: int = 4) -> Tuple[pd.DataFrame, Dict]:
        if not self.api_key:
            return pd.DataFrame(), {"available": False, "reason": "DART_API_KEY 미설정"}
        cc = self._load_corp_map().get(ticker, "")
        if not cc:
            return pd.DataFrame(), {"available": False, "reason": "DART 고유번호 없음"}

        curr_year = datetime.now().year
        records = []
        for yr in range(curr_year - years, curr_year):
            for fs_div in ("CFS", "OFS"):
                try:
                    data = requests.get(
                        f"{self.BASE_URL}/fnlttSinglAcntAll.json",
                        params={"crtfc_key": self.api_key, "corp_code": cc, "bsns_year": str(yr), "reprt_code": "11011", "fs_div": fs_div},
                        timeout=15,
                    ).json()
                    if data.get("status") != "000":
                        continue
                    rows = data.get("list", [])

                    def _find(names):
                        for r in rows:
                            acc = r.get("account_nm", "").replace(" ", "")
                            if any(n in acc for n in names):
                                return self._parse_amt(r.get("thstrm_amount"))
                        return float("nan")

                    rev = _find(["매출액", "영업수익", "수익(매출액)"])
                    op = _find(["영업이익", "영업이익(손실)"])
                    ni = _find(["당기순이익", "당기순이익(손실)"])
                    debt = _find(["부채총계"])
                    equity = _find(["자본총계"])
                    ca = _find(["유동자산"])
                    cl = _find(["유동부채"])
                    ocf = _find(["영업활동현금흐름", "영업활동으로인한현금흐름"])
                    capex = _find(["유형자산의취득"])

                    opm = (op / rev * 100) if (pd.notna(op) and pd.notna(rev) and rev != 0) else float("nan")
                    dr = (debt / equity * 100) if (pd.notna(debt) and pd.notna(equity) and equity > 0) else float("nan")
                    cr = (ca / cl * 100) if (pd.notna(ca) and pd.notna(cl) and cl > 0) else float("nan")
                    roe = (ni / equity * 100) if (pd.notna(ni) and pd.notna(equity) and equity > 0) else float("nan")
                    fcf = (ocf - abs(capex)) if (pd.notna(ocf) and pd.notna(capex)) else float("nan")

                    records.append({
                        "연도": str(yr), "기준": "연결" if fs_div == "CFS" else "별도",
                        "매출액(억)": round(rev, 1) if pd.notna(rev) else None,
                        "영업이익(억)": round(op, 1) if pd.notna(op) else None,
                        "당기순이익(억)": round(ni, 1) if pd.notna(ni) else None,
                        "영업이익률(%)": round(opm, 2) if pd.notna(opm) else None,
                        "부채비율(%)": round(dr, 1) if pd.notna(dr) else None,
                        "유동비율(%)": round(cr, 1) if pd.notna(cr) else None,
                        "영업현금흐름(억)": round(ocf, 1) if pd.notna(ocf) else None,
                        "잉여현금흐름(억)": round(fcf, 1) if pd.notna(fcf) else None,
                        "ROE(%)": round(roe, 2) if pd.notna(roe) else None,
                    })
                    break
                except Exception:
                    continue
        if not records:
            return pd.DataFrame(), {"available": False, "reason": "사업보고서 재무제표 없음"}
        return pd.DataFrame(records), {"available": True, "source": "금융감독원 OpenDART"}


ISSUE_RULES = [
    ("악재 및 잠재적 위험", ["유상증자", "전환사채", "CB", "BW", "계약해지", "소송", "횡령", "배임", "적자", "어닝쇼크", "관리종목", "리콜"]),
    ("실제 매출·이익 영향", ["공급계약", "수주", "실적", "영업이익", "최대실적", "흑자전환", "어닝서프라이즈", "납품", "매출", "배당"]),
    ("중장기 성장 가능성", ["시설투자", "증설", "신사업", "제휴", "MOU", "특허", "FDA", "품목허가", "임상", "승인", "해외진출", "기술이전", "수출"]),
    ("단기 주가 재료", ["상한가", "급등", "강세", "테마", "관련주", "수혜주", "부각", "기대감"]),
]


class NewsProvider:
    def __init__(self):
        self.client_id = get_secret("NAVER_CLIENT_ID")
        self.client_secret = get_secret("NAVER_CLIENT_SECRET")

    @staticmethod
    def _clean(t: str) -> str:
        return html.unescape(re.sub(r"<[^>]+>", "", t or "")).strip()

    @staticmethod
    def _classify(title: str, desc: str = "") -> str:
        text = f"{title} {desc}"
        for label, kws in ISSUE_RULES:
            if any(k in text for k in kws):
                return label
        return "일반 정보 / 기대감 확인 필요"

    def fetch_news(self, query: str, display: int = 12) -> Tuple[List[Dict], str]:
        if self.client_id and self.client_secret:
            try:
                resp = requests.get(
                    "https://openapi.naver.com/v1/search/news.json",
                    headers={"X-Naver-Client-Id": self.client_id, "X-Naver-Client-Secret": self.client_secret},
                    params={"query": query, "display": display, "sort": "date"},
                    timeout=10,
                )
                resp.raise_for_status()
                items = []
                for it in resp.json().get("items", []):
                    t = self._clean(it.get("title", ""))
                    d = self._clean(it.get("description", ""))
                    items.append({
                        "title": t, "date": it.get("pubDate", ""), "source": "네이버 뉴스",
                        "link": it.get("originallink") or it.get("link", ""), "category": self._classify(t, d),
                    })
                return items, "네이버 뉴스 Open API"
            except Exception:
                pass
        try:
            q = urllib.parse.quote(f"{query} 주식")
            url = f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
            resp = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            items = []
            for item in root.findall(".//item")[:display]:
                t = self._clean(item.findtext("title") or "")
                src_el = item.find("source")
                items.append({
                    "title": t,
                    "date": item.findtext("pubDate") or "",
                    "source": src_el.text if src_el is not None and src_el.text else "Google News",
                    "link": item.findtext("link") or "",
                    "category": self._classify(t),
                })
            return items, "Google News RSS"
        except Exception as e:
            return [], f"뉴스 수집 오류: {e}"


# ==============================================================================
# 4. 기술적 분석 · 초기 상승 패턴 · 스윙 시나리오
# ==============================================================================
def compute_technical_indicators(df_ohlcv: pd.DataFrame, df_index: Optional[pd.DataFrame] = None):
    if df_ohlcv is None or len(df_ohlcv) < 25:
        return pd.DataFrame(), {"available": False, "reason": "일봉 25거래일 미만"}

    df = df_ohlcv.copy().sort_index()
    close = df["종가"].astype(float)
    high = df["고가"].astype(float)
    low = df["저가"].astype(float)
    vol = df["거래량"].astype(float)
    val = df["거래대금"].astype(float) if "거래대금" in df.columns else close * vol

    df["MA20"] = close.rolling(20).mean()
    df["MA50"] = close.rolling(50).mean()
    df["MA200"] = close.rolling(200).mean()

    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    df["RSI14"] = 100 - (100 / (1 + gain / loss.replace(0, np.nan)))

    df["MACD"] = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    df["MACD_SIGNAL"] = df["MACD"].ewm(span=9, adjust=False).mean()
    df["MACD_HIST"] = df["MACD"] - df["MACD_SIGNAL"]

    std20 = close.rolling(20).std()
    df["BB_UPPER"] = df["MA20"] + 2 * std20
    df["BB_LOWER"] = df["MA20"] - 2 * std20

    tr = pd.concat([high - low, (high - close.shift(1)).abs(), (low - close.shift(1)).abs()], axis=1).max(axis=1)
    df["ATR14"] = tr.rolling(14).mean()
    df["VOL_RATIO20"] = vol / vol.rolling(20).mean().replace(0, np.nan)
    df["VAL_RATIO20"] = val / val.rolling(20).mean().replace(0, np.nan)

    rs_20d, rs_60d = np.nan, np.nan
    if df_index is not None and not df_index.empty:
        al = pd.DataFrame({"s": close, "m": df_index["종가"].astype(float)}).dropna()
        if len(al) >= 21:
            rs_20d = ((al["s"].iloc[-1] / al["s"].iloc[-21]) - (al["m"].iloc[-1] / al["m"].iloc[-21])) * 100
        if len(al) >= 61:
            rs_60d = ((al["s"].iloc[-1] / al["s"].iloc[-61]) - (al["m"].iloc[-1] / al["m"].iloc[-61])) * 100

    last, prev = df.iloc[-1], df.iloc[-2]
    ma20 = float(last["MA20"]) if pd.notna(last["MA20"]) else np.nan
    ma50 = float(last["MA50"]) if pd.notna(last["MA50"]) else np.nan
    ma200 = float(last["MA200"]) if pd.notna(last["MA200"]) else np.nan

    if pd.notna(ma200) and pd.notna(ma50) and pd.notna(ma20):
        if ma20 > ma50 > ma200:
            ma_align = "완전 정배열 (20 > 50 > 200)"
        elif ma20 < ma50 < ma200:
            ma_align = "완전 역배열 (20 < 50 < 200)"
        elif ma20 > ma50 and ma50 <= ma200:
            ma_align = "단기 반등·수렴 전환 구간"
        else:
            ma_align = "혼조 배열"
    else:
        ma_align = "200일선 데이터 부족"

    gc_status = "해당 없음"
    if pd.notna(ma50) and pd.notna(ma20):
        r5 = df.tail(5)
        up = ((r5["MA20"].shift(1) <= r5["MA50"].shift(1)) & (r5["MA20"] > r5["MA50"])).any()
        dn = ((r5["MA20"].shift(1) >= r5["MA50"].shift(1)) & (r5["MA20"] < r5["MA50"])).any()
        gap = (ma20 / ma50 - 1) * 100
        if up:
            gc_status = "20/50일 골든크로스 발생"
        elif dn:
            gc_status = "20/50일 데드크로스 발생"
        elif -3.0 <= gap < 0 and last["MA20"] > prev["MA20"]:
            gc_status = f"20/50일 골든크로스 임박 ({gap:.1f}%)"

    w60, w120, w40 = df.tail(60), df.tail(min(len(df), 120)), df.tail(min(len(df), 40))
    box_pct = ((w40["종가"].max() - w40["종가"].min()) / w40["종가"].min() * 100) if w40["종가"].min() > 0 else np.nan
    gap200 = abs(ma20 - ma200) / ma200 * 100 if (pd.notna(ma20) and pd.notna(ma200) and ma200 > 0) else np.nan

    return df, {
        "available": True,
        "base_date": df.index[-1].strftime("%Y-%m-%d"),
        "close": float(last["종가"]),
        "ma20": round(ma20, 0) if pd.notna(ma20) else None,
        "ma50": round(ma50, 0) if pd.notna(ma50) else None,
        "ma200": round(ma200, 0) if pd.notna(ma200) else None,
        "ma_align": ma_align,
        "gc_status": gc_status,
        "gap_to_200_pct": round(gap200, 2) if pd.notna(gap200) else None,
        "rsi14": round(float(last["RSI14"]), 1) if pd.notna(last["RSI14"]) else None,
        "macd": round(float(last["MACD"]), 1) if pd.notna(last["MACD"]) else None,
        "atr14": round(float(last["ATR14"]), 0) if pd.notna(last["ATR14"]) else None,
        "vol_ratio20": round(float(last["VOL_RATIO20"]), 2) if pd.notna(last["VOL_RATIO20"]) else None,
        "val_ratio20": round(float(last["VAL_RATIO20"]), 2) if pd.notna(last["VAL_RATIO20"]) else None,
        "box_range_40d_pct": round(float(box_pct), 1) if pd.notna(box_pct) else None,
        "is_box_consolidation": bool(pd.notna(box_pct) and box_pct <= 18.0),
        "support_1": round(float(w60["저가"].quantile(0.15)), 0),
        "support_2": round(float(w120["저가"].min()), 0),
        "resist_1": round(float(w60["고가"].max()), 0),
        "resist_2": round(float(w120["고가"].max()), 0),
        "rs_20d": round(float(rs_20d), 2) if pd.notna(rs_20d) else None,
        "rs_60d": round(float(rs_60d), 2) if pd.notna(rs_60d) else None,
    }


def evaluate_early_uptrend_pattern(df_ta: pd.DataFrame, ta_sum: Dict) -> Dict:
    if df_ta is None or df_ta.empty or not ta_sum.get("available"):
        return {"available": False, "matched_count": 0, "stage_label": "데이터 부족", "checks": []}
    close = df_ta["종가"].astype(float)
    curr = float(close.iloc[-1])
    ret_20d = (curr / float(close.iloc[-21]) - 1) * 100 if len(close) >= 21 else 0.0
    ret_5d = (curr / float(close.iloc[-6]) - 1) * 100 if len(close) >= 6 else 0.0

    w240 = df_ta.tail(min(len(df_ta), 240))
    peak, trough = float(w240["고가"].max()), float(w240["저가"].min())
    dd_1y = (trough / peak - 1) * 100 if peak > 0 else 0.0

    gap200 = ta_sum.get("gap_to_200_pct")
    checks = [
        ("1년 내 장기 하락/조정(-25% 이상) 이력", dd_1y <= -25.0 and curr <= peak * 0.85, f"1년 최대 낙폭 {dd_1y:.1f}%"),
        ("최근 40일 박스권 바닥 횡보", bool(ta_sum.get("is_box_consolidation")), f"40일 변동폭 {ta_sum.get('box_range_40d_pct')}%"),
        ("200일선-20일선 간격 축소(10% 이내)", bool(gap200 is not None and gap200 <= 10.0), f"이격 {gap200}%" if gap200 is not None else "200일선 부족"),
        ("거래량/거래대금 유입(20일 평균 1.5배 이상)", bool((ta_sum.get("vol_ratio20") or 0) >= 1.5 or (ta_sum.get("val_ratio20") or 0) >= 1.5), f"거래량 {ta_sum.get('vol_ratio20')}배"),
        ("20/50일 골든크로스 발생 또는 임박", "골든크로스" in ta_sum.get("gc_status", ""), ta_sum.get("gc_status", "")),
    ]
    matched = sum(1 for _, ok, _ in checks if ok)
    if ret_20d >= 30.0 or ret_5d >= 18.0 or (ta_sum.get("rsi14") or 0) >= 75:
        stage_label = "이미 급등 (단기 추격 주의)"
    elif matched >= 3 and ret_20d <= 20.0:
        stage_label = "초기 상승 패턴 관찰"
    elif "정배열" in ta_sum.get("ma_align", "") and ret_20d > 5.0:
        stage_label = "상승 추세 진행"
    else:
        stage_label = "바닥 탐색 / 중립"

    return {
        "available": True, "matched_count": matched, "stage_label": stage_label, "checks": checks,
        "note": "초기 상승 가능성을 탐색하는 보조 지표이며 단독 매수 신호가 아닙니다.",
    }


def build_swing_scenarios(ta_sum: Dict) -> List[Dict]:
    if not ta_sum.get("available"):
        return []
    curr, sup1, sup2, res1, res2 = ta_sum["close"], ta_sum["support_1"], ta_sum["support_2"], ta_sum["resist_1"], ta_sum["resist_2"]
    ma20 = ta_sum.get("ma20") or sup1
    atr = ta_sum.get("atr14") or (curr * 0.03)
    target_bull = max(res2, round(curr + 3.0 * atr, -1))
    stop_bear = min(sup1, round(ma20 - 1.5 * atr, -1))
    return [
        {"type": "긍정적 시나리오 (추세 돌파)", "trigger": f"60일 저항선({res1:,.0f}원) 거래량 동반 돌파 안착",
         "range": f"1차 {res1:,.0f}원 → 2차 {target_bull:,.0f}원", "basis": f"60·120일 고점 및 14일 ATR({atr:,.0f}원) 3배 투영"},
        {"type": "중립적 시나리오 (박스권 소화)", "trigger": f"20일선({ma20:,.0f}원) ~ 60일 저항선({res1:,.0f}원) 내 매물 소화",
         "range": f"횡보 밴드 {sup1:,.0f}원 ~ {res1:,.0f}원", "basis": "최근 60일 하위 15% 지지 구간 및 60일 고점"},
        {"type": "부정적 시나리오 (추세 이탈)", "trigger": f"1차 지지({sup1:,.0f}원) 및 이탈선({stop_bear:,.0f}원) 종가 이탈 + 수급 악화",
         "range": f"하방 위험 {sup2:,.0f}원 (120일 저점)", "basis": f"20일선 하단 1.5 ATR({stop_bear:,.0f}원) 및 120일 최저가"},
    ]


# ==============================================================================
# 5. 테마 엔진 (점수 · 5단계 분류 · 백테스트) & STEP 2/3 분석 엔진
# ==============================================================================
def _winsorized_minmax(series: pd.Series) -> pd.Series:
    s = series.astype(float).replace([np.inf, -np.inf], np.nan)
    if s.dropna().empty or s.nunique(dropna=True) <= 1:
        return pd.Series(0.5, index=series.index)
    lo, hi = s.quantile(0.05), s.quantile(0.95)
    denom = hi - lo
    if denom == 0 or pd.isna(denom):
        return pd.Series(0.5, index=series.index)
    return ((s.clip(lower=lo, upper=hi) - lo) / denom).fillna(0.0)


class ThemeEngine:
    def build_theme_membership(self, df_u: pd.DataFrame, extra_kw: Optional[Dict[str, List[str]]] = None):
        membership = {}
        u_tickers = set(df_u.index)
        for t_name, info in THEME_SEED_DB.items():
            members = []
            for code, (rat, role_h, rel) in info["stocks"].items():
                if code in u_tickers:
                    members.append({
                        "종목코드": code, "종목명": df_u.loc[code, "종목명"],
                        "테마연관근거": rat, "공급망역할": role_h, "연관신뢰도": rel,
                    })
            if members:
                membership[t_name] = members

        if extra_kw:
            for new_t, kws in extra_kw.items():
                if new_t in membership:
                    continue
                dyn = []
                for code, row in df_u.iterrows():
                    if any(k in str(row.get("종목명", "")) for k in kws):
                        dyn.append({
                            "종목코드": code, "종목명": row["종목명"],
                            "테마연관근거": f"신규 키워드({', '.join(kws)}) 매칭 후보 (사업보고서 확인 권장)",
                            "공급망역할": "신규 테마 후보", "연관신뢰도": 60,
                        })
                if len(dyn) >= 2:
                    membership[f"[신규] {new_t}"] = dyn
        return membership

    def classify_stage(self, r: pd.Series) -> Tuple[str, str]:
        vr, ret5, ret20 = float(r["5일평균대비 거래대금(배)"]), float(r["평균 5일 등락률(%)"]), float(r["평균 20일 등락률(%)"])
        up_r, conc, fi5, vcnt = float(r["상승 종목 비율(%)"]), float(r["상위1종목 거래대금 비중(%)"]), float(r["외인+기관 5일순매수(억)"]), int(r["거래량2배이상 종목수"])

        if vr < 0.85 and up_r < 40.0 and fi5 < 0:
            return "5단계: 자금 이탈", f"거래대금 {vr:.2f}배 축소, 상승비율 {up_r:.0f}%, 외인·기관 순매도({fi5:+,.0f}억)"
        if ret5 >= 15.0 or (vr >= 2.5 and up_r >= 75.0 and ret20 >= 25.0):
            return "4단계: 과열 및 집중", f"단기 급등(5일 {ret5:+.1f}%), 거래대금 {vr:.2f}배 급증, 차익실현 위험 증가"
        if vr >= 1.45 and up_r >= 60.0 and conc < 55.0 and ret5 >= 4.0:
            return "3단계: 테마 확산", f"상승비율 {up_r:.0f}% 확산, 1종목 집중도 {conc:.0f}%(고른 분산), 거래대금 {vr:.2f}배"
        if vr >= 1.25 and (fi5 > 0 or up_r >= 50.0) and vcnt >= 2:
            return "2단계: 수급 유입 확대", f"거래대금 {vr:.2f}배 확대, 거래량 급증 {vcnt}종목, 외인·기관 {fi5:+,.0f}억"
        if (vr >= 1.10 or vcnt >= 1) and ret5 <= 10.0 and up_r >= 25.0:
            return "1단계: 자금 유입 초기", f"5일 {ret5:+.1f}%(미급등), 거래대금 {vr:.2f}배 유입 시작, 거래량 급증 {vcnt}종목"
        return "관망/중립", f"뚜렷한 자금 유입·이탈 미약 (거래대금 {vr:.2f}배, 상승비율 {up_r:.0f}%)"

    def analyze_themes(self, df_u: pd.DataFrame, meta: Dict, extra_kw=None):
        membership = self.build_theme_membership(df_u, extra_kw)
        mkt_ret5_avg = (meta.get("kospi_ret5", 0.0) + meta.get("kosdaq_ret5", 0.0)) / 2.0
        rows = []
        for t_name, members in membership.items():
            sub = df_u.loc[[m["종목코드"] for m in members]].copy()
            if sub.empty:
                continue
            tot_val = float(sub["거래대금(억)"].sum())
            prev_val = float(sub["전일거래대금"].sum()) / 1e8
            avg5_val = float(sub["5일평균거래대금(억)"].sum())
            val_chg_1d = ((tot_val / prev_val) - 1) * 100 if prev_val > 0 else 0.0
            val_ratio_5d = (tot_val / avg5_val) if avg5_val > 0 else 0.0
            up_cnt = int((sub["등락률"] > 0).sum())
            up_ratio = up_cnt / len(sub) * 100.0
            top1_conc = (float(sub["거래대금(억)"].max()) / tot_val * 100.0) if tot_val > 0 else 100.0

            f5 = float(sub["외국인순매수5일"].sum()) / 1e8
            i5 = float(sub["기관순매수5일"].sum()) / 1e8
            fi5 = f5 + i5
            flow_lbl = "동반 순매수" if (f5 > 0 and i5 > 0) else ("외국인 순매수" if f5 > 0 else ("기관 순매수" if i5 > 0 else ("동반 순매도" if (f5 < 0 and i5 < 0) else "혼조")))
            leader = sub.sort_values(["거래대금(억)", "등락률"], ascending=False).iloc[0]

            rows.append({
                "테마": t_name, "종목수": len(sub),
                "테마 거래대금(억)": round(tot_val, 1), "5일평균 거래대금(억)": round(avg5_val, 1),
                "전일대비 거래대금(%)": round(val_chg_1d, 1), "5일평균대비 거래대금(배)": round(val_ratio_5d, 2),
                "거래량배수(중앙값)": round(float(sub["거래량배수"].median()), 2),
                "평균 당일 등락률(%)": round(float(sub["등락률"].mean()), 2),
                "평균 5일 등락률(%)": round(float(sub["5일등락률"].mean()), 2),
                "평균 20일 등락률(%)": round(float(sub["20일등락률"].mean()), 2),
                "상승 종목 비율(%)": round(up_ratio, 1),
                "상위1종목 거래대금 비중(%)": round(top1_conc, 1),
                "확산 진단": "1종목 쏠림 주의" if top1_conc >= 60 else ("복수 종목 확산" if top1_conc < 45 else "보통 확산"),
                "외국인 5일순매수(억)": round(f5, 1), "기관 5일순매수(억)": round(i5, 1),
                "외인+기관 5일순매수(억)": round(fi5, 1), "외국인·기관 수급": flow_lbl,
                "시장대비 상대강도(%)": round(float(sub["5일등락률"].mean()) - mkt_ret5_avg, 2),
                "평균 5일상승일수": round(float(sub["최근5일상승일수"].mean()), 2),
                "거래량2배이상 종목수": int((sub["거래량배수"] >= 2.0).sum()),
                "최대시가총액(억)": round(float(sub["시가총액(억)"].max()), 0),
                "평균시가총액(억)": round(float(sub["시가총액(억)"].mean()), 0),
                "대장주": leader["종목명"], "대장주코드": leader.name,
                "시장구성": "/".join(sorted(sub["시장"].unique().tolist())),
            })

        df_t = pd.DataFrame(rows)
        if df_t.empty:
            return df_t, membership

        s_val = _winsorized_minmax(df_t["5일평균대비 거래대금(배)"])
        s_flow = _winsorized_minmax(df_t["외인+기관 5일순매수(억)"] / df_t["5일평균 거래대금(억)"].clip(lower=10.0))
        conc_pen = 1.0 - 0.5 * ((df_t["상위1종목 거래대금 비중(%)"] - 50.0).clip(lower=0.0) / 50.0)
        s_breadth = _winsorized_minmax((df_t["상승 종목 비율(%)"] / 100.0) * conc_pen)
        s_vol = _winsorized_minmax(df_t["거래량배수(중앙값)"])
        s_rs = _winsorized_minmax(df_t["시장대비 상대강도(%)"])
        s_trend = 0.5 * (df_t["평균 5일상승일수"] / 5.0).clip(0, 1) + 0.5 * _winsorized_minmax(df_t["평균 20일 등락률(%)"])

        raw = (
            s_val * THEME_SCORE_WEIGHTS["거래대금 증가율"]
            + s_flow * THEME_SCORE_WEIGHTS["외국인·기관 순매수"]
            + s_breadth * THEME_SCORE_WEIGHTS["테마 내 상승 종목 확산"]
            + s_vol * THEME_SCORE_WEIGHTS["거래량 증가"]
            + s_rs * THEME_SCORE_WEIGHTS["시장 대비 상대강도"]
            + s_trend * THEME_SCORE_WEIGHTS["상승 지속성 및 추세"]
        )
        liq_damp = (np.log10(df_t["테마 거래대금(억)"].clip(lower=10.0)) / np.log10(2000.0)).clip(lower=0.55, upper=1.0)
        df_t["수급 점수"] = (raw * liq_damp).round(1)

        stages, reasons = zip(*[self.classify_stage(r) for _, r in df_t.iterrows()])
        df_t["단계"], df_t["단계 분류 근거"] = list(stages), list(reasons)
        df_t = df_t.sort_values("수급 점수", ascending=False).reset_index(drop=True)
        df_t.insert(0, "순위", range(1, len(df_t) + 1))
        return df_t, membership

    def run_backtest(self, mp: MarketDataProvider, eval_date: str, target_stages: Tuple[str, ...], progress_cb=None):
        df_u_past, meta_past = mp.get_universe_snapshot(eval_date, max_stocks=1500, progress_cb=progress_cb)
        df_t_past, membership = self.analyze_themes(df_u_past, meta_past)
        picked = df_t_past[df_t_past["단계"].isin(target_stages)].copy()
        if picked.empty:
            return pd.DataFrame(), pd.DataFrame()

        latest = mp.get_latest_trading_date()
        all_dates = mp.get_recent_trading_dates(latest, n=120)
        if eval_date not in all_dates:
            return pd.DataFrame(), pd.DataFrame()
        eval_idx = all_dates.index(eval_date)
        kp_fwd = krx_stock.get_index_ohlcv_by_date(eval_date, latest, "1001")["종가"]

        hold_days = (5, 10, 20)
        fut_map = {}
        for h in hold_days:
            if eval_idx + h < len(all_dates):
                fd = all_dates[eval_idx + h]
                fut_map[h] = (fd, mp._get_ohlcv_all(fd)["종가"])

        detail_rows = []
        for _, row in picked.iterrows():
            codes = [m["종목코드"] for m in membership.get(row["테마"], [])]
            entry = df_u_past.loc[codes, "종가"]
            rec = {"평가기준일": eval_date, "테마": row["테마"], "당시 수급점수": row["수급 점수"], "당시 분류단계": row["단계"]}
            for h in hold_days:
                if h not in fut_map:
                    continue
                fd, f_closes = fut_map[h]
                t_ret = float(((f_closes.reindex(codes) / entry) - 1.0).mean() * 100.0)
                kp_end = kp_fwd.loc[kp_fwd.index.strftime("%Y%m%d") == fd]
                kp_ret = ((float(kp_end.iloc[0]) / float(kp_fwd.iloc[0])) - 1.0) * 100.0 if not kp_end.empty else 0.0
                rec[f"{h}일 수익률(%)"] = round(t_ret, 2)
                rec[f"{h}일 KOSPI(%)"] = round(kp_ret, 2)
                rec[f"{h}일 초과수익(%)"] = round(t_ret - kp_ret, 2)
            detail_rows.append(rec)

        df_det = pd.DataFrame(detail_rows)
        sum_rows = []
        for h in hold_days:
            cr, ca = f"{h}일 수익률(%)", f"{h}일 초과수익(%)"
            if cr in df_det.columns and df_det[cr].notna().any():
                sum_rows.append({
                    "보유기간": f"{h}영업일",
                    "검증 테마 수": int(df_det[cr].notna().sum()),
                    "평균 수익률(%)": round(float(df_det[cr].mean()), 2),
                    "KOSPI 대비 초과수익(%)": round(float(df_det[ca].mean()), 2),
                    "시장 초과 승률(%)": round(float((df_det[ca] > 0).mean() * 100), 1),
                })
        return df_det, pd.DataFrame(sum_rows)


def classify_theme_stocks(members: List[Dict], df_u: pd.DataFrame, mp: MarketDataProvider, base_date: str) -> pd.DataFrame:
    codes = [m["종목코드"] for m in members if m["종목코드"] in df_u.index]
    if not codes:
        return pd.DataFrame()
    sub = df_u.loc[codes].copy()
    m_map = {m["종목코드"]: m for m in members}
    sub["거래대금순위"] = sub["거래대금(억)"].rank(ascending=False, method="min").astype(int)
    sub["테마상대강도"] = (sub["5일등락률"] - float(sub["5일등락률"].mean())).round(2)
    val_q70, cap_q60 = float(sub["거래대금(억)"].quantile(0.70)), float(sub["시가총액(억)"].quantile(0.60))

    df_kp = mp.get_index_history("KOSPI", base_date, days=300)
    df_kq = mp.get_index_history("KOSDAQ", base_date, days=300)

    records = []
    for code, row in sub.iterrows():
        mi = m_map[code]
        rel, rat, s_role = int(mi["연관신뢰도"]), mi["테마연관근거"], mi["공급망역할"]
        df_h = mp.get_stock_ohlcv_history(code, base_date, days=300)
        df_ta, ta_sum = compute_technical_indicators(df_h, df_kp if row["시장"] == "KOSPI" else df_kq)
        early = evaluate_early_uptrend_pattern(df_ta, ta_sum)

        roles, reasons = [], []
        if (row["거래대금순위"] <= 2 and row["거래대금(억)"] >= val_q70) and (row["시가총액(억)"] >= cap_q60 or row["테마상대강도"] >= 0):
            roles.append("대장주")
            reasons.append(f"테마 내 거래대금 {row['거래대금순위']}위({row['거래대금(억)']:,.0f}억), 시총 {row['시가총액(억)']:,.0f}억 주도력")

        fi5 = (float(row["외국인순매수5일"]) + float(row["기관순매수5일"])) / 1e8
        if rel >= 90 and (row["거래대금(억)"] >= 50 or fi5 > 0):
            roles.append("핵심 테마주")
            reasons.append(f"사업 연관성 {rel}점({s_role}), 5일 외인·기관 {fi5:+,.1f}억")

        if row["테마상대강도"] < 0 and row["5일등락률"] <= 8.0 and (row["거래량배수"] >= 1.3 or row["5일대비거래대금배수"] >= 1.2) and row["시가총액(억)"] >= 1000:
            roles.append("후발 테마주")
            reasons.append(f"5일 {row['5일등락률']:+.1f}% 미상승 + 거래량 {row['거래량배수']:.2f}배 유입")

        if any(k in s_role for k in ["장비", "소재", "부품", "기판", "엔진", "기자재", "케이블", "변압기", "ODM", "설계", "CDMO", "플랫폼"]) or rel >= 82:
            roles.append("수혜주")
            reasons.append(f"공급망({s_role}) 직접 연결: {rat}")

        if not roles:
            roles.append("관련 관찰주")
            reasons.append(rat)

        records.append({
            "종목코드": code, "종목명": row["종목명"], "시장": row["시장"],
            "역할 분류": ", ".join(roles), "대표역할": roles[0],
            "현재가": int(row["종가"]), "시가총액(억)": round(float(row["시가총액(억)"]), 0),
            "당일(%)": round(float(row["등락률"]), 2), "5일(%)": round(float(row["5일등락률"]), 2), "20일(%)": round(float(row["20일등락률"]), 2),
            "거래대금(억)": round(float(row["거래대금(억)"]), 1), "거래량배수": round(float(row["거래량배수"]), 2),
            "외국인5일(억)": round(float(row["외국인순매수5일"]) / 1e8, 1), "기관5일(억)": round(float(row["기관순매수5일"]) / 1e8, 1),
            "테마상대강도(%)": float(row["테마상대강도"]), "테마연관도": rel,
            "스윙구간": early.get("stage_label", "-"), "초기패턴": f"{early.get('matched_count', 0)}/5",
            "이평선상태": ta_sum.get("ma_align", "-"), "분류 근거": " | ".join(reasons),
        })

    order = {"대장주": 1, "핵심 테마주": 2, "후발 테마주": 3, "수혜주": 4, "관련 관찰주": 5}
    df_res = pd.DataFrame(records)
    df_res["_s"] = df_res["대표역할"].map(order).fillna(9)
    return df_res.sort_values(["_s", "거래대금(억)"], ascending=[True, False]).drop(columns=["_s"]).reset_index(drop=True)


def analyze_investor_flow(df_val: pd.DataFrame, df_vol: pd.DataFrame, df_frgn: pd.DataFrame, df_ohlcv: pd.DataFrame) -> Dict:
    if df_val is None or df_val.empty or df_ohlcv is None or df_ohlcv.empty:
        return {"available": False, "reason": "투자자별 수급 데이터가 부족합니다."}
    dv, dp = df_val.sort_index(), df_ohlcv.sort_index()
    dq = df_vol.sort_index() if (df_vol is not None and not df_vol.empty) else pd.DataFrame()
    fc = "외국인합계" if "외국인합계" in dv.columns else "외국인"
    ic = "기관합계" if "기관합계" in dv.columns else "기관"
    pc = "개인"

    rows = []
    for lbl, n in [("최근 1일", 1), ("최근 5일", 5), ("최근 20일", 20), ("최근 60일", 60)]:
        sv, sp = dv.tail(min(len(dv), n)), dp.tail(min(len(dp), n))
        tot_v = float(sp["거래대금"].sum()) if "거래대금" in sp.columns else float((sp["종가"] * sp["거래량"]).sum())
        fa = float(sv[fc].sum()) / 1e8 if fc in sv.columns else 0.0
        ia = float(sv[ic].sum()) / 1e8 if ic in sv.columns else 0.0
        pa = float(sv[pc].sum()) / 1e8 if pc in sv.columns else 0.0
        fq = int(dq.tail(min(len(dq), n))[fc].sum()) if (not dq.empty and fc in dq.columns) else None
        iq = int(dq.tail(min(len(dq), n))[ic].sum()) if (not dq.empty and ic in dq.columns) else None
        pret = ((float(sp["종가"].iloc[-1]) / float(sp["종가"].iloc[0]) - 1) * 100) if len(sp) >= 2 else float(sp["등락률"].iloc[-1])
        rows.append({
            "기간": lbl, "주가변동(%)": round(pret, 2),
            "외국인(억)": round(fa, 1), "외국인(주)": fq,
            "기관(억)": round(ia, 1), "기관(주)": iq,
            "개인(억)": round(pa, 1),
            "거래대금대비 외인+기관(%)": round(((fa + ia) * 1e8 / tot_v * 100) if tot_v > 0 else 0.0, 2),
        })

    frgn_info = "데이터 없음"
    if df_frgn is not None and not df_frgn.empty and "지분율" in df_frgn.columns:
        sr = df_frgn["지분율"].dropna()
        if len(sr) >= 2:
            frgn_info = f"현재 {sr.iloc[-1]:.2f}% (20일 변화 {sr.iloc[-1] - sr.iloc[max(0, len(sr)-20)]:+.2f}%p)"

    r20 = rows[2]
    ret20, f20, i20, p20 = r20["주가변동(%)"], r20["외국인(억)"], r20["기관(억)"], r20["개인(억)"]
    fi20 = f20 + i20
    sideway_accum = False
    if ret20 >= 3.0:
        if f20 > 0 and i20 > 0:
            pat, mean = "A. 주가 상승 + 외국인·기관 동반 순매수", "추세와 메이저 수급이 동행하는 건강한 상승 패턴"
        elif f20 < 0 and i20 < 0:
            pat, mean = "D. 주가 상승 + 외국인·기관 순매도", "상승 중 외인·기관 차익실현 출회, 지속성 점검 필요"
        elif p20 > 0 and fi20 <= 0:
            pat, mean = "C. 주가 상승 + 개인 중심 순매수", "개인 수급 주도 상승으로 단기 변동성 유의"
        else:
            pat, mean = "A-보조. 주가 상승 + 외국인 또는 기관 단독 순매수", "메이저 한 축의 수급이 주가 지지"
    elif -4.0 <= ret20 < 3.0 and fi20 > 0:
        pat, mean, sideway_accum = "B. 주가 횡보 + 외국인·기관 순매수", "주가 횡보 중 외인·기관 순매수가 관찰되는 구간", True
    elif ret20 < -3.0:
        pat, mean = ("E. 주가 하락 + 외국인·기관 순매수", "조정 중 저가 매수 유입, 반전 확인 필요") if fi20 > 0 else ("F. 주가 하락 + 외국인·기관 동반 순매도", "가격 하락과 메이저 이탈 동행 약세 국면")
    else:
        pat, mean = "중립 / 방향성 탐색", "뚜렷한 수급 쏠림 미관찰"

    return {
        "available": True, "period_table": pd.DataFrame(rows), "foreign_ratio_info": frgn_info,
        "pattern": pat, "pattern_meaning": mean, "sideway_accumulation_flag": sideway_accum,
        "disclaimer": "수급 데이터는 관측된 집계이며 단독으로 세력의 매집 의도를 확정할 수 없습니다.",
    }


def evaluate_stock_comprehensive(theme_row, member_info, df_fin, flow_res, ta_sum, early_pat, disclosures, news_list) -> Dict:
    scores, reasons, risks = {}, {}, []

    if theme_row:
        ts, rel = float(theme_row.get("수급 점수", 50)), float((member_info or {}).get("연관신뢰도", 75))
        scores["테마 및 산업 성장성"] = round((0.6 * ts / 100 + 0.4 * rel / 100) * 20.0, 1)
        reasons["테마 및 산업 성장성"] = f"테마 수급점수 {ts:.1f}점({theme_row.get('단계')}), 사업연관 {rel:.0f}점"
    else:
        scores["테마 및 산업 성장성"], reasons["테마 및 산업 성장성"] = None, "테마 스캔 미연결 (미산출)"

    if member_info and member_info.get("테마연관근거"):
        rel = float(member_info.get("연관신뢰도", 75))
        scores["기업 경쟁력 및 사업성"] = round(rel / 100.0 * 15.0, 1)
        reasons["기업 경쟁력 및 사업성"] = f"{member_info.get('공급망역할')}: {member_info.get('테마연관근거')}"
    else:
        scores["기업 경쟁력 및 사업성"], reasons["기업 경쟁력 및 사업성"] = None, "사업 근거 데이터 부족 (미산출)"

    if df_fin is not None and not df_fin.empty:
        lf = df_fin.iloc[-1]
        pts, notes = 0.0, []
        if len(df_fin) >= 2 and pd.notna(df_fin["매출액(억)"].iloc[-1]) and pd.notna(df_fin["매출액(억)"].iloc[-2]) and df_fin["매출액(억)"].iloc[-2] > 0:
            rg = (df_fin["매출액(억)"].iloc[-1] / df_fin["매출액(억)"].iloc[-2] - 1) * 100
            pts += 4.0 if rg >= 10 else (2.5 if rg > 0 else 1.0)
            notes.append(f"매출성장 {rg:+.1f}%")
        else:
            pts += 2.0
        opm = lf.get("영업이익률(%)")
        if pd.notna(opm):
            pts += 4.0 if opm >= 10 else (2.5 if opm > 0 else 0.0)
            notes.append(f"영업이익률 {opm:.1f}%")
            if opm < 0:
                risks.append(f"최근 사업연도 영업적자({opm:.1f}%)")
        dr = lf.get("부채비율(%)")
        if pd.notna(dr):
            pts += 3.5 if dr <= 100 else (2.0 if dr <= 200 else 0.5)
            notes.append(f"부채비율 {dr:.1f}%")
            if dr > 200:
                risks.append(f"높은 부채비율({dr:.1f}%)")
        ocf = lf.get("영업현금흐름(억)")
        if pd.notna(ocf):
            pts += 3.5 if ocf > 0 else 0.5
            notes.append(f"영업현금흐름 {ocf:+,.0f}억")
        scores["재무 건전성"] = round(min(pts, 15.0), 1)
        reasons["재무 건전성"] = f"DART({lf['연도']}): " + ", ".join(notes)
    else:
        scores["재무 건전성"], reasons["재무 건전성"] = None, "DART 재무제표 미연동 (억지 점수 미산출)"

    if flow_res.get("available"):
        pt = flow_res["period_table"]
        f5, i5 = float(pt.loc[pt["기간"] == "최근 5일", "외국인(억)"].iloc[0]), float(pt.loc[pt["기간"] == "최근 5일", "기관(억)"].iloc[0])
        f20, i20 = float(pt.loc[pt["기간"] == "최근 20일", "외국인(억)"].iloc[0]), float(pt.loc[pt["기간"] == "최근 20일", "기관(억)"].iloc[0])
        s4 = 6.0 + (3.5 if f5 > 0 else 0) + (3.5 if i5 > 0 else 0) + (3.5 if f20 > 0 else 0) + (3.5 if i20 > 0 else 0)
        if f5 < 0 and i5 < 0 and f20 < 0 and i20 < 0:
            s4 = 3.0
            risks.append("5일·20일 외국인·기관 동반 순매도 지속")
        scores["외국인·기관 수급"] = round(min(s4, 20.0), 1)
        reasons["외국인·기관 수급"] = f"{flow_res['pattern']} (5일 외인 {f5:+,.1f}억 / 기관 {i5:+,.1f}억)"
    else:
        scores["외국인·기관 수급"], reasons["외국인·기관 수급"] = None, "수급 데이터 없음 (미산출)"

    if ta_sum.get("available"):
        s5 = 6.0
        s5 += 4.5 if "정배열" in ta_sum.get("ma_align", "") else (3.5 if "수렴" in ta_sum.get("ma_align", "") else 0)
        s5 += 3.5 if "골든크로스" in ta_sum.get("gc_status", "") else 0
        s5 += 3.0 if (ta_sum.get("rs_20d") or 0) > 0 else 0
        s5 += 3.0 if early_pat.get("matched_count", 0) >= 3 else 0
        rsi = ta_sum.get("rsi14") or 50
        if rsi >= 75:
            s5 -= 4.0
            risks.append(f"RSI {rsi:.1f} 단기 기술적 과열")
        scores["기술적 분석"] = round(max(0.0, min(s5, 20.0)), 1)
        reasons["기술적 분석"] = f"{ta_sum['ma_align']}, {ta_sum['gc_status']}, RSI {rsi:.1f}"
    else:
        scores["기술적 분석"], reasons["기술적 분석"] = None, "일봉 부족 (미산출)"

    if news_list or disclosures:
        pos = sum(1 for n in news_list if n.get("category") in ("실제 매출·이익 영향", "중장기 성장 가능성"))
        neg = sum(1 for n in news_list if n.get("category") == "악재 및 잠재적 위험")
        scores["최근 이슈 및 촉매"] = round(min(10.0, max(1.0, 5.0 + pos * 1.2 - neg * 2.5)), 1)
        reasons["최근 이슈 및 촉매"] = f"뉴스·공시 {len(news_list)+len(disclosures)}건 (호재 {pos}건, 리스크 {neg}건)"
        if neg > 0:
            risks.append(f"뉴스·공시에 악재/희석 관련 키워드 {neg}건 탐지")
    else:
        scores["최근 이슈 및 촉매"], reasons["최근 이슈 및 촉매"] = None, "최근 뉴스·공시 없음 (미산출)"

    avail_w = sum(STOCK_SCORE_WEIGHTS[k] for k, v in scores.items() if v is not None)
    earned = sum(v for v in scores.values() if v is not None)
    norm_100 = round(earned / avail_w * 100.0, 1) if avail_w > 0 else None

    st_lbl, f_pat = early_pat.get("stage_label", ""), flow_res.get("pattern", "")
    if norm_100 is None:
        verdict = "데이터 부족 (평가 보류)"
    elif "급등" in st_lbl or (ta_sum.get("rsi14") or 0) >= 75:
        verdict = "단기 과열 주의"
    elif f_pat.startswith("F.") or f_pat.startswith("D."):
        verdict = "수급 이탈 주의"
    elif "초기 상승" in st_lbl and norm_100 >= 65:
        verdict = "초기 상승 관찰"
    elif norm_100 >= 75 and "정배열" in ta_sum.get("ma_align", ""):
        verdict = "상승 추세 진행"
    elif norm_100 >= 60:
        verdict = "관심 대상"
    else:
        verdict = "투자 매력 낮음"

    if not risks:
        risks.append("정량 악재 미탐지 (단, 시장 변동성 및 분기 실적 공시 상시 확인 필요)")

    return {
        "scores": scores, "reasons": reasons, "completeness_pct": round(avail_w, 1),
        "normalized_score_100": norm_100, "verdict": verdict, "risks": risks,
        "notice": "본 평가와 분류는 데이터 기반 분석 결과이며 매수·매도 추천이 아닙니다.",
    }


def generate_commentary_and_html(bundle: Dict) -> Tuple[str, str, str]:
    gemini_key = get_secret("GEMINI_API_KEY")
    ai_text, ai_src = "", "정량 규칙 기반 요약 (AI API 키 미설정)"

    if gemini_key:
        try:
            from google import genai
            client = genai.Client(api_key=gemini_key)
            prompt = (
                f"국내 주식 퀀트 애널리스트로서 제공된 데이터만 근거로 '{bundle['stock_name']}({bundle['ticker']})' "
                f"2주~3개월 스윙 분석을 6문장으로 요약하세요(허구 수치 금지, 매수추천 금지).\n"
                f"테마:{bundle['theme_name']}({bundle['theme_stage']}), 근거:{bundle['biz_rationale']}, "
                f"수급:{bundle['flow'].get('pattern')}, 차트:{bundle['ta'].get('ma_align')}/{bundle['early'].get('stage_label')}, "
                f"점수:{bundle['eval']['normalized_score_100']}점({bundle['eval']['verdict']}), 리스크:{bundle['eval']['risks']}"
            )
            resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            if resp.text:
                ai_text, ai_src = resp.text.strip(), "Gemini API (gemini-2.5-flash)"
        except Exception:
            pass

    if not ai_text:
        ai_text = (
            f"{bundle['stock_name']}({bundle['ticker']})는 '{bundle['theme_name']}' 테마(현재 {bundle['theme_stage']})에 속하며 "
            f"사업 연관 근거는 \"{bundle['biz_rationale']}\"입니다. 20일 기준 수급은 '{bundle['flow'].get('pattern', '미확인')}'이며, "
            f"차트는 {bundle['ta'].get('ma_align', '-')} 및 '{bundle['early'].get('stage_label', '-')}' 구간입니다. "
            f"가용 데이터({bundle['eval']['completeness_pct']}%) 기준 환산 점수는 {bundle['eval']['normalized_score_100']}점, "
            f"최종 분류는 '{bundle['eval']['verdict']}'입니다."
        )

    def _tbl(df):
        return df.to_html(index=False, border=0, classes="tbl") if (df is not None and not df.empty) else "<p class='muted'>수집된 표 데이터가 없습니다.</p>"

    ev, ta, fl, comp, krx_f = bundle["eval"], bundle["ta"], bundle["flow"], bundle["company"], bundle["krx_fund"]
    df_sc = pd.DataFrame([
        {"평가 항목": k, "배점": f"{STOCK_SCORE_WEIGHTS[k]:.0f}점",
         "획득 점수": f"{ev['scores'][k]:.1f}점" if ev["scores"][k] is not None else "미산출(데이터 부족)",
         "근거": ev["reasons"][k]}
        for k in STOCK_SCORE_WEIGHTS
    ])
    news_li = "".join(f"<li><b>[{n['category']}]</b> <a href='{n['link']}' target='_blank'>{n['title']}</a> <small>({n['source']} | {n['date']})</small></li>" for n in bundle["news"][:12]) or "<li>수집된 뉴스 없음</li>"
    disc_li = "".join(f"<li><a href='{d['link']}' target='_blank'>{d['title']}</a> <small>({d['date']} | {d['submitter']})</small></li>" for d in bundle["disclosures"][:12]) or "<li>DART 미연동 또는 공시 없음</li>"
    scen_html = "".join(f"<div class='card'><b>{s['type']}</b><br/>조건: {s['trigger']}<br/>구간: <b>{s['range']}</b><br/><small class='muted'>{s['basis']}</small></div>" for s in bundle["scenarios"])
    risk_li = "".join(f"<li>{r}</li>" for r in ev["risks"])

    html_doc = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"/>
<title>{bundle['stock_name']}({bundle['ticker']}) 심층 분석 리포트</title>
<style>
body{{font-family:'Malgun Gothic','Apple SD Gothic Neo',sans-serif;max-width:940px;margin:24px auto;padding:0 18px;color:#1e293b;line-height:1.6}}
h1{{border-bottom:3px solid #0f172a;padding-bottom:8px}} h2{{border-left:4px solid #2563eb;padding-left:10px;margin-top:26px}}
.meta,.box{{background:#f8fafc;border:1px solid #cbd5e1;padding:12px 16px;border-radius:8px;font-size:13px}}
.box{{background:#eff6ff;border-color:#93c5fd}} .warn{{background:#fef2f2;border:1px solid #fecaca;padding:12px 16px;border-radius:8px}}
.tbl{{width:100%;border-collapse:collapse;font-size:13px;margin:8px 0}} .tbl th,.tbl td{{border:1px solid #cbd5e1;padding:6px 9px;text-align:left}} .tbl th{{background:#f1f5f9}}
.card{{border:1px solid #cbd5e1;border-radius:6px;padding:10px;margin-bottom:8px}} .muted{{color:#64748b}}
@media print{{.no-print{{display:none}}}}
</style></head><body>
<div class="no-print" style="text-align:right"><button onclick="window.print()" style="padding:8px 14px;background:#2563eb;color:#fff;border:none;border-radius:6px;cursor:pointer">PDF로 인쇄 / 저장</button></div>
<h1>{bundle['stock_name']} ({bundle['ticker']}) 심층 분석 리포트</h1>
<div class="meta"><b>기준일:</b> {bundle['base_date']} (KRX 일봉) | <b>생성:</b> {datetime.now().strftime('%Y-%m-%d %H:%M')} | <b>최종분류:</b> {ev['verdict']} ({ev['normalized_score_100']}점 / 충족률 {ev['completeness_pct']}%) | <b>요약:</b> {ai_src}</div>
<h2>1. 기업 기본 정보</h2>
<table class="tbl"><tr><th>회사명/코드</th><td>{bundle['stock_name']} ({bundle['ticker']})</td><th>시장/시총</th><td>{bundle['market']} / {bundle['mkt_cap_uk']:,.0f}억</td></tr>
<tr><th>현재가</th><td>{bundle['price']:,.0f}원</td><th>설립일/대표(DART)</th><td>{comp.get('est_dt','-')} / {comp.get('ceo_nm','-')}</td></tr></table>
<h2>2. 기업의 핵심 사업 및 매출 구조</h2><p><b>공급망 역할:</b> {bundle['supply_role']}<br/><b>사업 근거:</b> {bundle['biz_rationale']}</p>
<h2>3. 최근 주요 공시 및 뉴스</h2><h4>DART 공시</h4><ul>{disc_li}</ul><h4>최신 뉴스</h4><ul>{news_li}</ul>
<h2>4. 최근 실적 및 재무 건전성</h2>
<p><b>KRX 밸류에이션:</b> PER {krx_f.get('PER','-')} / PBR {krx_f.get('PBR','-')} / EPS {krx_f.get('EPS','-')}원 / 배당 {krx_f.get('DIV','-')}%</p>{_tbl(bundle['df_fin'])}
<h2>5. 테마 연관성과 산업 성장 전망</h2><p><b>테마:</b> {bundle['theme_name']} ({bundle['theme_stage']})<br/><b>산업 단계:</b> {bundle['industry_stage']}<br/><b>전망:</b> {bundle['industry_outlook']}</p>
<h2>6. 외국인 및 기관 수급 현황</h2><p><b>패턴:</b> {fl.get('pattern','-')} — {fl.get('pattern_meaning','')}<br/><b>외국인 지분율:</b> {fl.get('foreign_ratio_info','-')}</p>{_tbl(fl.get('period_table'))}
<h2>7. 기술적 분석 및 차트 상태</h2><p>이평선: {ta.get('ma_align','-')} | 크로스: {ta.get('gc_status','-')} | RSI(14): {ta.get('rsi14')} | 스윙구간: {bundle['early'].get('stage_label')} ({bundle['early'].get('matched_count')}/5)</p>
<h2>8. 주요 지지선과 저항선</h2><p>지지선: 1차 {ta.get('support_1',0):,.0f}원 / 2차 {ta.get('support_2',0):,.0f}원 | 저항선: 1차 {ta.get('resist_1',0):,.0f}원 / 2차 {ta.get('resist_2',0):,.0f}원</p>
<h2>9. 상승 및 하락 시나리오</h2>{scen_html}
<h2>10. 주요 위험 요소</h2><div class="warn"><ul>{risk_li}</ul></div>
<h2>11. 종합 평가 점수</h2>{_tbl(df_sc)}
<h2>12. 최종 의견 및 판단 근거</h2><div class="box"><b>{ev['verdict']}</b><br/><br/>{ai_text}</div>
<p class="muted" style="font-size:12px">※ {ev['notice']}</p></body></html>"""
    return ai_text, ai_src, html_doc


# ==============================================================================
# 6. Streamlit UI 메인 앱
# ==============================================================================
db = DBManager()
mp = MarketDataProvider()
dart = DartProvider()
news_p = NewsProvider()
engine = ThemeEngine()

for k, v in {
    "page": "STEP 1. 수급 테마 검색", "base_date": None, "df_universe": None,
    "market_meta": None, "df_themes": None, "theme_members": None,
    "selected_theme": None, "df_theme_stocks": None, "selected_ticker": None, "selected_stock_name": None,
}.items():
    if k not in st.session_state:
        st.session_state[k] = v


@st.cache_data(ttl=1800, show_spinner=False)
def cached_overview(base_date: str):
    return mp.get_market_overview(base_date)


@st.cache_data(ttl=1800, show_spinner=False)
def cached_scan(base_date: str, max_stocks: int):
    return mp.get_universe_snapshot(base_date, max_stocks=max_stocks)


with st.sidebar:
    st.title("KR 자금흐름 추적기")
    st.caption("2주~3개월 스윙 | KOSPI·KOSDAQ 전종목")
    pages = [
        "STEP 1. 수급 테마 검색",
        "STEP 2. 테마별 종목 분석",
        "STEP 3. 개별 종목 심층 분석",
        "백테스트 검증 (Look-ahead 방지)",
        "저장된 기록 & 관심목록",
    ]
    st.session_state["page"] = st.radio("메뉴 이동", pages, index=pages.index(st.session_state["page"]))
    st.divider()
    st.subheader("데이터 연동 상태")
    st.markdown("- **KRX 시세·수급 (`pykrx`)**: 연결됨 (일봉)")
    st.markdown(f"- **OpenDART (공시·재무)**: {'연결됨' if dart.is_available() else '키 미설정 (선택)'}")
    st.markdown(f"- **뉴스 수집**: {'네이버 API' if news_p.client_id else 'Google News RSS'}")
    st.markdown(f"- **한투 실시간 시세**: {'연결됨' if mp.kis_app_key else '키 미설정 (일봉)'}")
    if st.session_state["selected_theme"]:
        st.info(f"선택 테마: **{st.session_state['selected_theme']}**")
    if st.session_state["selected_ticker"]:
        st.success(f"선택 종목: **{st.session_state['selected_stock_name']} ({st.session_state['selected_ticker']})**")


# -------------------- STEP 1 --------------------
if st.session_state["page"] == "STEP 1. 수급 테마 검색":
    st.header("STEP 1. 국내 주식시장 대시보드 & 수급 테마 검색")
    if not st.session_state["base_date"]:
        with st.spinner("KRX 최근 영업일 조회 중..."):
            st.session_state["base_date"] = mp.get_latest_trading_date()
    base_date = st.session_state["base_date"]

    try:
        ov = cached_overview(base_date)
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("KOSPI", f"{ov['kospi']['close']:,.2f}", f"{ov['kospi']['chg_1d']:+.2f}%")
        c2.metric("KOSDAQ", f"{ov['kosdaq']['close']:,.2f}", f"{ov['kosdaq']['chg_1d']:+.2f}%")
        c3.metric("시장 거래대금", f"{ov['total_val_uk']:,.0f}억", f"전일비 {ov['val_chg_1d_pct']:+.1f}%")
        c4.metric("상승 / 하락", f"{ov['up_cnt']:,} / {ov['down_cnt']:,}", f"보합 {ov['flat_cnt']:,}")
        c5.metric("데이터 기준일", f"{base_date[:4]}-{base_date[4:6]}-{base_date[6:]}", "KRX 일봉")
    except Exception as e:
        st.error(f"시장 개요 로딩 오류: {e}")

    st.divider()
    with st.expander("테마 검색 조건 및 필터 설정", expanded=True):
        r1 = st.columns(5)
        max_5d_ret = r1[0].slider("5일 누적 상승률 상한 (%)", -10.0, 50.0, float(DEFAULT_FILTERS["max_5d_return"]), 1.0)
        min_vol_ratio = r1[1].slider("거래량 배수 하한 (배)", 0.5, 5.0, float(DEFAULT_FILTERS["min_vol_ratio"]), 0.1)
        min_up_days = r1[2].slider("최근 5일 상승일 수 하한", 0, 5, int(DEFAULT_FILTERS["min_up_days_5d"]), 1)
        min_mkt_cap = r1[3].number_input("시가총액 하한 (억 원)", 0, 50000, int(DEFAULT_FILTERS["min_mkt_cap_uk"]), 500)
        max_stocks = r1[4].slider("분석 종목 수 (최대)", 500, 2500, int(DEFAULT_FILTERS["max_stocks"]), 100)

        r2 = st.columns(4)
        mkt_choice = r2[0].multiselect("상장시장", ["KOSPI", "KOSDAQ"], default=["KOSPI", "KOSDAQ"])
        cap_band = r2[1].selectbox("시가총액 구간", ["전체", "대형주 (1조 이상)", "중형주 (3,000억~1조)", "소형주 (3,000억 미만)"])
        custom_theme = r2[2].text_input("신규 이슈 테마 탐지 (예: 유리기판:유리,글라스)", "")
        force_refresh = r2[3].checkbox("캐시 무시 및 강제 재검색", False)

        f = st.columns(4)
        only_early = f[0].checkbox("초기 자금 유입 테마만")
        only_val_surge = f[1].checkbox("거래대금 급증(1.5배 이상)만")
        only_frgn = f[2].checkbox("외국인 순매수 테마만")
        only_inst = f[3].checkbox("기관 순매수 테마만")
        f2 = st.columns(4)
        only_both = f2[0].checkbox("외국인·기관 동반 순매수만")
        only_not_surged = f2[1].checkbox("아직 급등하지 않은 테마만")
        only_strong_rs = f2[2].checkbox("시장 대비 강세 테마만")
        exclude_outflow = f2[3].checkbox("자금 이탈 테마 제외", True)

        run_scan = st.button("전체 시장 자금 흐름 스캔 실행", type="primary", use_container_width=True)

    if run_scan:
        if force_refresh:
            cached_scan.clear()
            cached_overview.clear()
        pbar = st.progress(0.0, text="KRX 전종목 데이터 수집 시작...")
        try:
            if force_refresh:
                df_u, meta = mp.get_universe_snapshot(base_date, max_stocks, lambda p, m: pbar.progress(p, text=m))
            else:
                pbar.progress(0.3, text="KRX 20거래일 시세·수급 수집 중 (최초 1회 약 20~35초 소요)...")
                df_u, meta = cached_scan(base_date, max_stocks)
            extra_kw = {}
            if custom_theme.strip() and ":" in custom_theme:
                tk, kws = custom_theme.split(":", 1)
                extra_kw[tk.strip()] = [x.strip() for x in kws.split(",") if x.strip()]
            df_t, members = engine.analyze_themes(df_u, meta, extra_kw or None)
            db.save_theme_snapshot(base_date, df_t)
            st.session_state["df_universe"], st.session_state["market_meta"] = df_u, meta
            st.session_state["df_themes"], st.session_state["theme_members"] = df_t, members
            pbar.progress(1.0, text="스캔 완료!")
        except Exception as e:
            st.error(f"스캔 오류: {e}")

    if st.session_state["df_themes"] is not None and not st.session_state["df_themes"].empty:
        df_t = st.session_state["df_themes"].copy()
        meta = st.session_state["market_meta"]
        st.caption(f"기준일: {meta['base_date']} | 수집시각: {meta['fetched_at']} | 출처: {meta['data_source']} | ※ 테마 자금 유입은 구성 종목 거래대금·수급 합계 추정치입니다.")

        h1, h2, h3 = st.columns(3)
        el = df_t[df_t["단계"].isin(["1단계: 자금 유입 초기", "2단계: 수급 유입 확대"])]["테마"].head(4).tolist()
        ol = df_t[df_t["단계"] == "5단계: 자금 이탈"]["테마"].head(4).tolist()
        h1.success(f"**신규·확대 유입:** {', '.join(el) if el else '해당 없음'}")
        h2.info(f"**수급 점수 상위:** {', '.join(df_t['테마'].head(4).tolist())}")
        h3.warning(f"**자금 이탈 감지:** {', '.join(ol) if ol else '해당 없음'}")

        flt = df_t.copy()
        if mkt_choice and len(mkt_choice) == 1:
            flt = flt[flt["시장구성"].str.contains(mkt_choice[0])]
        if min_mkt_cap > 0:
            flt = flt[flt["최대시가총액(억)"] >= min_mkt_cap]
        if cap_band == "대형주 (1조 이상)":
            flt = flt[flt["평균시가총액(억)"] >= 10000]
        elif cap_band == "중형주 (3,000억~1조)":
            flt = flt[(flt["평균시가총액(억)"] >= 3000) & (flt["평균시가총액(억)"] < 10000)]
        elif cap_band == "소형주 (3,000억 미만)":
            flt = flt[flt["평균시가총액(억)"] < 3000]
        if only_early:
            flt = flt[flt["단계"].isin(["1단계: 자금 유입 초기", "2단계: 수급 유입 확대"])]
        if only_val_surge:
            flt = flt[flt["5일평균대비 거래대금(배)"] >= 1.5]
        if only_frgn:
            flt = flt[flt["외국인 5일순매수(억)"] > 0]
        if only_inst:
            flt = flt[flt["기관 5일순매수(억)"] > 0]
        if only_both:
            flt = flt[(flt["외국인 5일순매수(억)"] > 0) & (flt["기관 5일순매수(억)"] > 0)]
        if only_not_surged:
            flt = flt[(flt["평균 5일 등락률(%)"] <= max_5d_ret) & (flt["거래량배수(중앙값)"] >= min(min_vol_ratio, 1.0)) & (flt["평균 5일상승일수"] >= min(min_up_days, 2))]
        if only_strong_rs:
            flt = flt[flt["시장대비 상대강도(%)"] > 0]
        if exclude_outflow:
            flt = flt[flt["단계"] != "5단계: 자금 이탈"]

        cols = ["순위", "테마", "수급 점수", "단계", "전일대비 거래대금(%)", "5일평균대비 거래대금(배)", "테마 거래대금(억)",
                "외국인·기관 수급", "외인+기관 5일순매수(억)", "상승 종목 비율(%)", "확산 진단", "평균 5일 등락률(%)", "대장주", "단계 분류 근거"]
        st.subheader(f"테마 수급 순위 ({len(flt)}개)")
        st.dataframe(flt[cols], use_container_width=True, hide_index=True)
        st.download_button("테마 스캔 결과 CSV 저장", flt[cols].to_csv(index=False).encode("utf-8-sig"), f"theme_scan_{base_date}.csv", "text/csv")

        if not flt.empty:
            st.divider()
            s1, s2, s3 = st.columns([3, 1, 1])
            chosen = s1.selectbox("심층 분석할 테마 선택", flt["테마"].tolist())
            if s2.button("STEP 2 종목 분석 이동", type="primary", use_container_width=True):
                st.session_state["selected_theme"] = chosen
                st.session_state["df_theme_stocks"] = None
                st.session_state["page"] = "STEP 2. 테마별 종목 분석"
                st.rerun()
            if s3.button("관심 테마 저장", use_container_width=True):
                db.save_watchlist("theme", chosen, memo=f"{base_date} 스캔")
                st.toast(f"'{chosen}' 저장 완료")

            g1, g2 = st.columns(2)
            with g1:
                dv5 = meta.get("daily_val_5d")
                tc = [m["종목코드"] for m in st.session_state["theme_members"].get(chosen, [])]
                if dv5 is not None and tc:
                    s5 = dv5.reindex(tc).sum(axis=0)
                    st.plotly_chart(px.bar(x=s5.index, y=s5.values, labels={"x": "거래일", "y": "거래대금(억)"}, title=f"[{chosen}] 최근 5일 거래대금 추이"), use_container_width=True)
            with g2:
                st.plotly_chart(px.scatter(flt, x="평균 5일 등락률(%)", y="5일평균대비 거래대금(배)", size="테마 거래대금(억)",
                                           color="단계", color_discrete_map=STAGE_COLORS, hover_name="테마",
                                           title="테마별 자금 유입 vs 5일 주가 위치 (좌상단=초기 유입)"), use_container_width=True)

            with st.expander(f"[{chosen}] 최신 테마 뉴스 보기"):
                t_news, n_src = news_p.fetch_news(chosen, display=6)
                st.caption(f"출처: {n_src}")
                for n in t_news:
                    st.markdown(f"- `[{n['category']}]` [{n['title']}]({n['link']}) ({n['source']} | {n['date']})")
    else:
        st.info("상단의 **[전체 시장 자금 흐름 스캔 실행]** 버튼을 눌러 분석을 시작하세요.")


# -------------------- STEP 2 --------------------
elif st.session_state["page"] == "STEP 2. 테마별 종목 분석":
    st.header("STEP 2. 테마별 종목 분석 (대장주·핵심·후발·수혜주)")
    if st.session_state["df_universe"] is None:
        st.warning("먼저 STEP 1에서 전체 시장 스캔을 실행해 주세요.")
        if st.button("STEP 1으로 이동"):
            st.session_state["page"] = "STEP 1. 수급 테마 검색"
            st.rerun()
        st.stop()

    all_t = list(st.session_state["theme_members"].keys())
    idx_t = all_t.index(st.session_state["selected_theme"]) if st.session_state["selected_theme"] in all_t else 0
    sel_t = st.selectbox("분석 대상 테마", all_t, index=idx_t)
    if sel_t != st.session_state["selected_theme"]:
        st.session_state["selected_theme"], st.session_state["df_theme_stocks"] = sel_t, None

    if st.session_state["df_theme_stocks"] is None:
        with st.spinner(f"'{sel_t}' 구성 종목 역할 분류 및 스윙 패턴 분석 중..."):
            st.session_state["df_theme_stocks"] = classify_theme_stocks(
                st.session_state["theme_members"][sel_t], st.session_state["df_universe"], mp, st.session_state["base_date"]
            )

    df_ts = st.session_state["df_theme_stocks"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("대장주", int(df_ts["역할 분류"].str.contains("대장주").sum()))
    m2.metric("핵심 테마주", int(df_ts["역할 분류"].str.contains("핵심 테마주").sum()))
    m3.metric("후발 테마주", int(df_ts["역할 분류"].str.contains("후발 테마주").sum()))
    m4.metric("초기 상승 패턴 관찰", int((df_ts["스윙구간"] == "초기 상승 패턴 관찰").sum()))

    fc1, fc2 = st.columns(2)
    r_flt = fc1.multiselect("역할 필터", ["대장주", "핵심 테마주", "후발 테마주", "수혜주", "관련 관찰주"], default=["대장주", "핵심 테마주", "후발 테마주", "수혜주", "관련 관찰주"])
    s_flt = fc2.multiselect("스윙 구간 필터", df_ts["스윙구간"].unique().tolist(), default=df_ts["스윙구간"].unique().tolist())
    view = df_ts[df_ts["역할 분류"].apply(lambda x: any(r in x for r in r_flt)) & df_ts["스윙구간"].isin(s_flt)]

    st.dataframe(view.drop(columns=["대표역할"]), use_container_width=True, hide_index=True)

    st.divider()
    opts = [f"{r['종목명']} ({r['종목코드']}) - {r['대표역할']}" for _, r in view.iterrows()]
    if opts:
        sc1, sc2, sc3 = st.columns([3, 1, 1])
        picked = view.iloc[opts.index(sc1.selectbox("STEP 3 심층 분석할 종목 선택", opts))]
        if sc2.button("STEP 3 심층 리포트", type="primary", use_container_width=True):
            st.session_state["selected_ticker"], st.session_state["selected_stock_name"] = picked["종목코드"], picked["종목명"]
            st.session_state["page"] = "STEP 3. 개별 종목 심층 분석"
            st.rerun()
        if sc3.button("관심 종목 저장", use_container_width=True):
            db.save_watchlist("stock", picked["종목명"], picked["종목코드"], memo=sel_t)
            st.toast(f"'{picked['종목명']}' 저장 완료")


# -------------------- STEP 3 --------------------
elif st.session_state["page"] == "STEP 3. 개별 종목 심층 분석":
    st.header("STEP 3. 개별 종목 심층 분석 및 12단계 리포트")
    if not st.session_state["base_date"]:
        st.session_state["base_date"] = mp.get_latest_trading_date()
    base_date = st.session_state["base_date"]

    ic1, ic2 = st.columns([2, 1])
    ticker = ic1.text_input("종목코드 (6자리)", value=st.session_state["selected_ticker"] or "000660").strip()
    if ic2.button("종목 분석 실행", type="primary", use_container_width=True):
        st.session_state["selected_ticker"] = ticker
        st.rerun()

    if len(ticker) != 6:
        st.stop()

    stock_name = krx_stock.get_market_ticker_name(ticker) or ticker
    st.session_state["selected_stock_name"] = stock_name

    theme_name = st.session_state["selected_theme"] or "개별 조회"
    member_info, theme_row = None, None
    for tn, info in THEME_SEED_DB.items():
        if ticker in info["stocks"]:
            rat, role_h, rel = info["stocks"][ticker]
            member_info = {"테마연관근거": rat, "공급망역할": role_h, "연관신뢰도": rel}
            if theme_name == "개별 조회":
                theme_name = tn
            break
    if st.session_state["df_themes"] is not None and theme_name in st.session_state["df_themes"]["테마"].values:
        theme_row = st.session_state["df_themes"][st.session_state["df_themes"]["테마"] == theme_name].iloc[0].to_dict()

    with st.spinner(f"{stock_name}({ticker}) 종합 데이터 분석 중..."):
        df_ohlcv = mp.get_stock_ohlcv_history(ticker, base_date, days=380)
        if df_ohlcv.empty:
            st.error("KRX 일봉 데이터를 찾을 수 없습니다.")
            st.stop()
        mkt_type = st.session_state["df_universe"].loc[ticker, "시장"] if (st.session_state["df_universe"] is not None and ticker in st.session_state["df_universe"].index) else "KOSPI"
        df_idx = mp.get_index_history(mkt_type, base_date, days=380)
        df_ta, ta_sum = compute_technical_indicators(df_ohlcv, df_idx)
        early_pat = evaluate_early_uptrend_pattern(df_ta, ta_sum)
        scenarios = build_swing_scenarios(ta_sum)

        dv, dq, df_fr = mp.get_stock_investor_history(ticker, base_date)
        flow_res = analyze_investor_flow(dv, dq, df_fr, df_ohlcv)
        krx_fund = mp.get_stock_fundamentals_krx(ticker, base_date)
        kis_rt = mp.get_kis_realtime_price(ticker)
        comp_info = dart.get_company_info(ticker)
        disclosures, disc_st = dart.get_recent_disclosures(ticker)
        df_fin, fin_st = dart.get_financial_summary(ticker)
        news_list, news_src = news_p.fetch_news(stock_name, display=12)

        ev = evaluate_stock_comprehensive(theme_row, member_info, df_fin, flow_res, ta_sum, early_pat, disclosures, news_list)

    price = float(df_ohlcv["종가"].iloc[-1])
    mkt_cap_uk = float(df_ohlcv["시가총액"].iloc[-1]) / 1e8 if pd.notna(df_ohlcv["시가총액"].iloc[-1]) else 0.0

    st.subheader(f"{stock_name} ({ticker}) | {mkt_type}")
    k = st.columns(5)
    k[0].metric("기준일 종가", f"{price:,.0f}원", ta_sum.get("base_date"))
    k[1].metric("시가총액", f"{mkt_cap_uk:,.0f}억")
    k[2].metric("종합 환산 점수", f"{ev['normalized_score_100']}점" if ev["normalized_score_100"] else "미산출", f"충족률 {ev['completeness_pct']}%")
    k[3].metric("최종 분류", ev["verdict"])
    k[4].metric("스윙 구간", early_pat.get("stage_label", "-"))

    if kis_rt.get("available"):
        st.success(f"실시간 체결가 ({kis_rt['fetched_at']}): **{kis_rt['price']:,}원 ({kis_rt['chg_rate']:+.2f}%)**")
    else:
        st.caption(f"시세 안내: {kis_rt.get('reason')} | 일봉 기준일: {ta_sum.get('base_date')}")

    tabs = st.tabs(["1. 기업 정보", "2. 뉴스·공시", "3. 재무 분석", "4. 테마·산업", "5. 수급 분석", "6. 차트·시나리오", "7. 종합 리포트"])

    with tabs[0]:
        if comp_info.get("available"):
            st.write(f"- **법인명:** {comp_info['corp_name']} | **대표자:** {comp_info['ceo_nm']} | **설립일:** {comp_info['est_dt']}")
            st.write(f"- **홈페이지:** {comp_info['hm_url']} | **주소:** {comp_info['adres']}")
        else:
            st.warning(f"DART 기업 개황 미연동 ({comp_info.get('reason')}). Streamlit Cloud Secrets에 `DART_API_KEY`를 추가하면 자동 표시됩니다.")
        if member_info:
            st.info(f"**공급망 역할:** {member_info['공급망역할']}  \n**사업 근거:** {member_info['테마연관근거']}")

    with tabs[1]:
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("#### 최근 3개월 공시 (DART)")
            if disc_st.get("available"):
                for d in disclosures:
                    st.markdown(f"- [{d['title']}]({d['link']}) ({d['date']})")
                if not disclosures:
                    st.info("최근 3개월 공시 없음")
            else:
                st.warning(disc_st.get("reason"))
        with c2:
            st.markdown(f"#### 최신 뉴스 ({news_src})")
            for n in news_list:
                st.markdown(f"- `[{n['category']}]` [{n['title']}]({n['link']}) ({n['source']} | {n['date']})")

    with tabs[2]:
        if krx_fund.get("available"):
            fcols = st.columns(4)
            fcols[0].metric("PER", f"{krx_fund['PER']:.2f}")
            fcols[1].metric("PBR", f"{krx_fund['PBR']:.2f}")
            fcols[2].metric("EPS", f"{krx_fund['EPS']:,.0f}원")
            fcols[3].metric("배당수익률", f"{krx_fund['DIV']:.2f}%")
        if fin_st.get("available") and not df_fin.empty:
            st.dataframe(df_fin, use_container_width=True, hide_index=True)
            fig_f = go.Figure()
            fig_f.add_bar(x=df_fin["연도"], y=df_fin["매출액(억)"], name="매출액(억)")
            fig_f.add_bar(x=df_fin["연도"], y=df_fin["영업이익(억)"], name="영업이익(억)")
            fig_f.update_layout(barmode="group", title="연도별 실적 추이 (DART)")
            st.plotly_chart(fig_f, use_container_width=True)
        else:
            st.warning(f"연도별 재무제표 미표시: {fin_st.get('reason')}")

    with tabs[3]:
        s_info = THEME_SEED_DB.get(theme_name, {})
        st.write(f"- **소속 테마:** {theme_name}")
        st.write(f"- **산업 단계:** {s_info.get('industry_stage', '확인 필요')}")
        st.write(f"- **3~5년 전망:** {s_info.get('outlook', '확인 필요')}")
        if member_info:
            st.write(f"- **사업 직접 연관성:** {member_info['테마연관근거']} (신뢰도 {member_info['연관신뢰도']}점)")

    with tabs[4]:
        if flow_res.get("available"):
            if flow_res["sideway_accumulation_flag"]:
                st.success("**횡보 중 외국인·기관 순매수 관찰됨** (단독으로 세력 매집 확정 불가)")
            st.info(f"**20일 패턴:** {flow_res['pattern']} — {flow_res['pattern_meaning']}  \n**외국인 지분율:** {flow_res['foreign_ratio_info']}")
            st.dataframe(flow_res["period_table"], use_container_width=True, hide_index=True)
            sub20 = dv.tail(20) / 1e8
            fc = "외국인합계" if "외국인합계" in sub20.columns else "외국인"
            ic = "기관합계" if "기관합계" in sub20.columns else "기관"
            fig_fl = go.Figure()
            if fc in sub20.columns:
                fig_fl.add_bar(x=sub20.index, y=sub20[fc], name="외국인(억)")
            if ic in sub20.columns:
                fig_fl.add_bar(x=sub20.index, y=sub20[ic], name="기관(억)")
            fig_fl.update_layout(barmode="group", title="최근 20일 외국인·기관 일별 순매수(억)")
            st.plotly_chart(fig_fl, use_container_width=True)
        else:
            st.warning(flow_res.get("reason"))

    with tabs[5]:
        pdf = df_ta.tail(150)
        fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.05, row_heights=[0.55, 0.2, 0.25])
        fig.add_trace(go.Candlestick(x=pdf.index, open=pdf["시가"], high=pdf["고가"], low=pdf["저가"], close=pdf["종가"], name="주가"), row=1, col=1)
        for mc, hx in [("MA20", "#f59e0b"), ("MA50", "#10b981"), ("MA200", "#ef4444")]:
            fig.add_trace(go.Scatter(x=pdf.index, y=pdf[mc], name=mc, line=dict(width=1.5, color=hx)), row=1, col=1)
        fig.add_hline(y=ta_sum["support_1"], line_dash="dot", line_color="blue", annotation_text="1차 지지", row=1, col=1)
        fig.add_hline(y=ta_sum["resist_1"], line_dash="dot", line_color="red", annotation_text="1차 저항", row=1, col=1)
        fig.add_trace(go.Bar(x=pdf.index, y=pdf["거래량"], name="거래량", marker_color="#64748b"), row=2, col=1)
        fig.add_trace(go.Scatter(x=pdf.index, y=pdf["RSI14"], name="RSI(14)", line=dict(color="#8b5cf6")), row=3, col=1)
        fig.add_hline(y=70, line_dash="dash", line_color="red", row=3, col=1)
        fig.add_hline(y=30, line_dash="dash", line_color="green", row=3, col=1)
        fig.update_layout(height=660, xaxis_rangeslider_visible=False)
        st.plotly_chart(fig, use_container_width=True)

        st.markdown("#### 초기 상승 패턴 체크 (보조 지표)")
        for lbl, ok, det in early_pat.get("checks", []):
            st.write(f"{'✅' if ok else '⬜'} **{lbl}** — {det}")
        st.markdown("#### 2주~3개월 스윙 시나리오")
        for s in scenarios:
            st.markdown(f"- **{s['type']}**: {s['trigger']} → **{s['range']}** *(근거: {s['basis']})*")

    with tabs[6]:
        df_sc = pd.DataFrame([
            {"평가 항목": k, "배점": f"{STOCK_SCORE_WEIGHTS[k]:.0f}점",
             "획득 점수": f"{ev['scores'][k]:.1f}점" if ev["scores"][k] is not None else "미산출(데이터 부족)",
             "근거": ev["reasons"][k]}
            for k in STOCK_SCORE_WEIGHTS
        ])
        st.dataframe(df_sc, use_container_width=True, hide_index=True)

        s_info = THEME_SEED_DB.get(theme_name, {})
        bundle = {
            "ticker": ticker, "stock_name": stock_name, "market": mkt_type, "base_date": ta_sum.get("base_date", base_date),
            "price": price, "mkt_cap_uk": mkt_cap_uk, "theme_name": theme_name,
            "theme_stage": (theme_row or {}).get("단계", "개별 조회"),
            "industry_stage": s_info.get("industry_stage", "확인 필요"), "industry_outlook": s_info.get("outlook", "확인 필요"),
            "supply_role": (member_info or {}).get("공급망역할", "확인 필요"), "biz_rationale": (member_info or {}).get("테마연관근거", "사업보고서 확인 필요"),
            "company": comp_info, "disclosures": disclosures, "news": news_list, "df_fin": df_fin, "krx_fund": krx_fund,
            "flow": flow_res, "ta": ta_sum, "early": early_pat, "scenarios": scenarios, "eval": ev,
        }
        ai_text, ai_src, html_doc = generate_commentary_and_html(bundle)
        st.info(f"**종합 요약 ({ai_src})**\n\n{ai_text}")
        rc1, rc2 = st.columns(2)
        rc1.download_button("12단계 HTML 리포트 다운로드 (PDF 인쇄 지원)", html_doc.encode("utf-8"), f"report_{ticker}_{stock_name}_{base_date}.html", "text/html", type="primary", use_container_width=True)
        if rc2.button("세션 보관함에 리포트 저장", use_container_width=True):
            db.save_report(ticker, stock_name, base_date, ev["verdict"], ev["normalized_score_100"], html_doc, {"theme": theme_name})
            st.success("저장 완료! '저장된 기록' 메뉴에서 다시 열 수 있습니다.")


# -------------------- 백테스트 --------------------
elif st.session_state["page"] == "백테스트 검증 (Look-ahead 방지)":
    st.header("초기 자금 유입 테마 사후 성과 백테스트")
    st.caption("과거 기준일 T 이하의 데이터만 사용하여 테마를 분류하고, 이후 5·10·20영업일 KOSPI 대비 초과수익을 검증합니다.")
    latest = st.session_state["base_date"] or mp.get_latest_trading_date()
    avail = mp.get_recent_trading_dates(latest, n=70)
    cands = avail[:-22] if len(avail) > 25 else avail[:1]

    b1, b2 = st.columns(2)
    ev_dt = b1.selectbox("과거 평가 기준일 (T)", list(reversed(cands)))
    t_stages = b2.multiselect("검증 대상 단계", ["1단계: 자금 유입 초기", "2단계: 수급 유입 확대", "3단계: 테마 확산"], default=["1단계: 자금 유입 초기", "2단계: 수급 유입 확대"])

    if st.button("백테스트 실행", type="primary"):
        pbar = st.progress(0.0, text="과거 시점 데이터 재구성 중...")
        df_det, df_sum = engine.run_backtest(mp, ev_dt, tuple(t_stages), lambda p, m: pbar.progress(p, text=m))
        pbar.progress(1.0, text="완료")
        if df_det.empty:
            st.warning("선택한 기준일에 해당 단계 테마가 없습니다. 다른 날짜를 선택해 보세요.")
        else:
            st.subheader("기간별 KOSPI 대비 성과 요약")
            st.dataframe(df_sum, use_container_width=True, hide_index=True)
            st.subheader("테마별 상세 사후 수익률")
            st.dataframe(df_det, use_container_width=True, hide_index=True)


# -------------------- 기록 & 보관함 --------------------
elif st.session_state["page"] == "저장된 기록 & 관심목록":
    st.header("저장된 기록 & 관심목록")
    st.caption("※ Streamlit Community Cloud 무료 서버는 일정 시간 미사용 시 재시작되며 로컬 DB가 초기화됩니다. 영구 보관이 필요한 결과는 CSV 또는 HTML 다운로드 버튼을 이용해 주세요.")
    t1, t2, t3 = st.tabs(["날짜별 테마 스냅샷", "관심 테마·종목", "저장된 리포트"])
    with t1:
        df_h = db.get_theme_history()
        if df_h.empty:
            st.info("STEP 1 스캔을 실행하면 자동으로 기록됩니다.")
        else:
            st.dataframe(df_h, use_container_width=True, hide_index=True)
    with t2:
        df_w = db.get_watchlist()
        if df_w.empty:
            st.info("저장된 관심 항목이 없습니다.")
        else:
            st.dataframe(df_w, use_container_width=True, hide_index=True)
            did = st.number_input("삭제할 ID", min_value=1, step=1)
            if st.button("삭제"):
                db.delete_watchlist(int(did))
                st.rerun()
    with t3:
        df_r = db.get_saved_reports()
        if df_r.empty:
            st.info("STEP 3에서 리포트를 저장해 보세요.")
        else:
            st.dataframe(df_r, use_container_width=True, hide_index=True)
            rid = st.selectbox("열어볼 리포트 ID", df_r["id"].tolist())
            rep = db.get_report_by_id(int(rid))
            if rep:
                st.download_button("HTML 다시 다운로드", rep["html_content"].encode("utf-8"), f"saved_{rep['ticker']}.html", "text/html")
                st.components.v1.html(rep["html_content"], height=700, scrolling=True)
