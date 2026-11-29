import concurrent.futures
import html
import io
import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
from bs4 import BeautifulSoup
from plotly.subplots import make_subplots

# ==============================================================================
# 1. 페이지 설정 및 럭셔리 다크-네이비/골드 + 리포트 CSS (이미지 2·3 스타일)
# ==============================================================================
st.set_page_config(
    page_title="종목 검색기 | THEME SCANNER · ANALYST",
    layout="wide",
    initial_sidebar_state="collapsed",
)

CUSTOM_CSS = """
<style>
  .block-container { padding-top: 1.1rem; padding-bottom: 2.5rem; max-width: 1180px; }
  /* 상단 다크 네이비 헤더 */
  .top-banner {
    background: linear-gradient(135deg, #0b132b 0%, #16213e 100%);
    color: #ffffff;
    padding: 18px 22px 16px 22px;
    border-radius: 10px 10px 0 0;
    border-bottom: 2px solid #d4af37;
    margin-bottom: 12px;
  }
  .top-title-row { display: flex; align-items: baseline; flex-wrap: wrap; gap: 10px; }
  .top-title { font-size: 24px; font-weight: 800; letter-spacing: -0.5px; color: #ffffff; }
  .top-sub { font-size: 13px; font-weight: 700; color: #e2b857; letter-spacing: 1px; }
  .tier-badge { font-size: 10px; padding: 2px 7px; border-radius: 3px; border: 1px solid #475569; color: #94a3b8; margin-left: 3px; }
  .tier-badge.active { background: #d4af37; color: #0b132b; border-color: #d4af37; font-weight: 800; }
  .status-row { margin-top: 10px; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 11px; }
  .status-lbl { color: #94a3b8; font-weight: 700; margin-right: 4px; letter-spacing: 0.5px; }
  .pill-gold { background: #e2b857; color: #0b132b; padding: 2px 8px; border-radius: 4px; font-weight: 700; }
  .pill-dim { background: #1e293b; color: #94a3b8; border: 1px solid #334155; padding: 2px 8px; border-radius: 4px; font-weight: 600; }

  /* STEP 1 딥그린 타이틀 바 */
  .green-bar {
    background: #146c43;
    color: #ffffff;
    font-size: 18px;
    font-weight: 800;
    padding: 12px 18px;
    border-radius: 6px;
    margin-bottom: 14px;
  }
  .navy-bar {
    background: #0f172a;
    color: #e2b857;
    font-size: 18px;
    font-weight: 800;
    padding: 12px 18px;
    border-radius: 6px;
    border-left: 5px solid #d4af37;
    margin-bottom: 14px;
  }

  /* 이미지 3 스타일 애널리스트 리포트 카드 */
  .report-paper {
    background: #ffffff;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 26px 30px;
    line-height: 1.75;
    box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
    margin-bottom: 18px;
  }
  .report-date { font-size: 13px; color: #475569; margin-bottom: 14px; font-weight: 600; }
  .report-h2 {
    font-size: 17px;
    font-weight: 800;
    color: #0f172a;
    border-bottom: 2px solid #cbd5e1;
    padding-bottom: 6px;
    margin-top: 22px;
    margin-bottom: 12px;
  }
  .report-paper ul { margin: 0 0 10px 0; padding-left: 20px; }
  .report-paper li { margin-bottom: 5px; font-size: 14.5px; }
  .one-line { background: #f8fafc; border-left: 3px solid #146c43; padding: 8px 12px; margin-top: 6px; border-radius: 0 4px 4px 0; font-size: 14px; }
  .warn-box { background: #fef2f2; border-left: 3px solid #dc2626; padding: 8px 12px; margin-top: 6px; border-radius: 0 4px 4px 0; font-size: 14px; }

  /* 버튼 스타일 */
  div.stButton > button[kind="primary"] {
    background-color: #0f172a !important;
    color: #ffffff !important;
    border: 1px solid #d4af37 !important;
    font-weight: 700 !important;
    padding: 0.55rem 1rem !important;
  }
  div.stButton > button[kind="primary"]:hover {
    background-color: #1e293b !important;
    border-color: #facc15 !important;
  }
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://finance.naver.com/",
}


def get_secret(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    val = os.getenv(key)
    return val.strip() if val else default


def _to_num(val) -> float:
    if val is None:
        return np.nan
    s = re.sub(r"[,%+\s원주억배]", "", str(val)).strip()
    if not s or s in ("-", "N/A", "nan", "None"):
        return np.nan
    try:
        return float(s)
    except ValueError:
        return np.nan


# ==============================================================================
# 2. 시드 테마 DB (사업 근거 · 공급망 역할 · 신뢰도 포함)
# ==============================================================================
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
        "outlook": "글로벌 AI 데이터센터 투자 확대로 AI 가속기·패키징·기판·검사 장비 수요 중장기 성장",
        "stocks": {
            "000660": ("글로벌 HBM 및 AI 서버용 DRAM 선도 공급사", "핵심 메모리", 98),
            "005930": ("파운드리·HBM·AI 서버 메모리 종합 반도체 기업", "종합 반도체", 95),
            "042700": ("HBM 제조 핵심 공정 TC본더 글로벌 1위 장비사", "핵심 후공정 장비", 95),
            "007660": ("AI 가속기용 초다층 MLB 기판 글로벌 주요 공급사", "핵심 PCB 기판", 92),
            "058470": ("AI 칩 테스트 소켓·핀 공급사", "테스트 부품", 88),
            "403870": ("AI·차량용 고성능 SoC 설계 전문 디자인하우스", "반도체 디자인", 85),
            "399720": ("CXL·AI 반도체 팹리스 IP/설계 기업", "반도체 설계", 82),
        },
    },
    "HBM": {
        "industry_stage": "성장 중",
        "outlook": "HBM3E→HBM4 세대 전환과 적층 단수 증가로 본딩·검사 장비 및 소재 수요 확대",
        "stocks": {
            "000660": ("엔비디아향 HBM 주력 공급 및 시장 점유율 선도", "HBM 제조 대장", 99),
            "005930": ("HBM3E/HBM4 양산 및 공급망 확대 추진", "HBM 제조사", 93),
            "042700": ("HBM 적층용 TC본더 핵심 장비 공급", "본딩 장비", 96),
            "039030": ("HBM 레이저 어닐링·다이싱 장비 공급", "레이저 장비", 90),
            "084370": ("HBM 리플로우·본딩 장비 개발 및 공급", "후공정 장비", 86),
            "319660": ("HBM 웨이퍼 검사·계측 장비 공급", "검사 장비", 88),
            "095340": ("HBM 테스트 소켓 공급", "테스트 부품", 85),
        },
    },
    "반도체 장비": {
        "industry_stage": "재성장 (선단공정·어드밴스드 패키징)",
        "outlook": "선단 공정 미세화 및 후공정 투자 사이클에 연동",
        "stocks": {
            "042700": ("후공정 본딩 및 패키지 장비 주력", "후공정 장비", 95),
            "039030": ("레이저 마커·어닐링·그루빙 장비", "전/후공정 장비", 92),
            "240810": ("ALD/CVD 전공정 증착 장비 주력", "전공정 증착", 94),
            "036930": ("반도체 증착(ALD) 장비 글로벌 기술력 보유", "전공정 장비", 90),
            "089030": ("메모리·비메모리 번인 테스터 장비", "테스트 장비", 88),
            "131970": ("반도체 패키징·테스트 OSAT 및 관련 연계", "후공정 테스트", 84),
        },
    },
    "반도체 소재": {
        "industry_stage": "성장 중 (국산화·고순도화)",
        "outlook": "공정 미세화와 단수 증가로 식각액·전구체·포토레지스트 소모량 구조적 증가",
        "stocks": {
            "357780": ("반도체 식각액·전구체 등 핵심 케미칼 공급", "핵심 공정 소재", 95),
            "005290": ("포토레지스트(PR)·신너 등 노광 공정 핵심 소재", "노광 소재", 95),
            "064760": ("식각 공정용 실리콘 카바이드(SiC) 링 주력", "식각 파츠", 93),
            "036830": ("특수가스 및 전구체 소재 공급", "공정 가스/소재", 88),
            "092040": ("EUV/반도체 블랭크마스크 소재", "노광 마스크 소재", 90),
        },
    },
    "전력 인프라": {
        "industry_stage": "성장 중 (슈퍼사이클)",
        "outlook": "북미 노후 전력망 교체 및 AI 데이터센터 전력 수요 급증으로 변압기·전선 수주 장기화",
        "stocks": {
            "267260": ("초고압 변압기·차단기 북미 수출 선도 기업", "초고압 전력기기", 98),
            "298040": ("초고압 변압기·스태콤(STATCOM) 글로벌 수주 확대", "초고압 전력기기", 96),
            "010120": ("배전반·전력기기·초고압 변압기 북미 데이터센터 공급", "배전/전력기기", 96),
            "006260": ("LS전선·LS일렉트릭 통해 전선·전력망 수직계열화", "전력/전선 지주", 90),
            "001440": ("초고압 케이블 및 해저케이블 제조", "전력 케이블", 92),
            "103590": ("초고압·배전 변압기 북미 수출 비중 높음", "변압기 전문", 91),
        },
    },
    "데이터센터": {
        "industry_stage": "성장 중",
        "outlook": "AI 학습·추론 트래픽 급증으로 하이퍼스케일 데이터센터 증설 및 전력·냉각 수요 확대",
        "stocks": {
            "267260": ("데이터센터용 대용량 변압기·전력 설비 공급", "전력 인프라", 90),
            "010120": ("데이터센터 배전 시스템·UPS 전력 솔루션 공급", "배전 솔루션", 92),
            "018260": ("국내외 데이터센터(IDC) 운영 및 클라우드 인프라", "IDC 운영", 90),
            "030200": ("국내 주요 IDC(KT클라우드) 인프라 보유", "IDC 인프라", 85),
            "017670": ("AI 데이터센터 투자 및 액침냉각 협력", "AI DC 사업자", 86),
        },
    },
    "로봇": {
        "industry_stage": "성장 초기~확장",
        "outlook": "피지컬 AI 발전과 인건비 상승으로 협동로봇·휴머노이드·감속기 상용화 가속",
        "stocks": {
            "277810": ("휴머노이드·협동로봇 자체 개발 및 삼성전자 지분 투자", "휴머노이드/협동로봇", 97),
            "454910": ("글로벌 협동로봇 라인업 및 북미·유럽 판매망 보유", "협동로봇", 96),
            "090710": ("산업용 로봇 및 물류 자동화 로봇", "산업용 로봇", 90),
            "056080": ("로봇 핵심 부품 정밀 감속기·모션제어 국산화", "핵심 부품(감속기)", 92),
            "108490": ("로봇용 액추에이터(다이나믹셀) 글로벌 공급", "핵심 부품(액추에이터)", 93),
            "232140": ("AMR 자율주행 물류로봇 및 스마트팩토리", "물류로봇", 86),
        },
    },
    "자율주행": {
        "industry_stage": "성장 초기",
        "outlook": "SDV(소프트웨어 중심 차량) 전환 및 ADAS 고도화로 전장 SW·센서 확대",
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
        "outlook": "글로벌 재무장 기조 속 K-방산의 납기·가성비 경쟁력으로 역대급 수주잔고 유지",
        "stocks": {
            "012450": ("K9 자주포·천무·항공엔진 K-방산 대표주", "지상/항공 방산", 99),
            "064350": ("K2 전차 폴란드 및 글로벌 수출 주력", "지상 방산(전차)", 97),
            "079550": ("천궁-II 지대공 유도무기·정밀유도무기 전문", "유도무기/방공", 97),
            "047810": ("KF-21·FA-50 전투기 및 우주항공 체계 종합", "항공 방산", 96),
            "272210": ("방산 레이더(AESA)·전술통신·위성 시스템", "방산 전자/레이더", 94),
            "103140": ("탄약·포탄 방산 부문 실적 기여", "탄약/소재", 88),
        },
    },
    "조선": {
        "industry_stage": "성장 중 (친환경 교체·MRO)",
        "outlook": "친환경 선박 교체, 선가 상승 실적 개선 및 미 해군 함정 MRO 협력 확대",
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
        "outlook": "AI 전력 확보 및 탄소중립을 위한 글로벌 원전 건설 재개와 SMR 상용화",
        "stocks": {
            "034020": ("원전 주기기 및 글로벌 SMR 핵심 제작사", "원전 주기기/SMR", 98),
            "052690": ("원자력 발전소 종합 설계 독점적 지위", "원전 설계", 96),
            "051600": ("원전 경상정비 및 해체·유지보수 전문", "원전 정비", 94),
            "000720": ("대형 원전 시공 및 미국 홀텍 SMR 협력", "원전 시공", 92),
            "094820": ("원전 계측제어시스템(MMIS) 공급", "원전 계측제어", 90),
        },
    },
    "바이오": {
        "industry_stage": "성장 중 (기술수출·CDMO)",
        "outlook": "ADC·비만치료제·SC제형 플랫폼 기술수출 및 글로벌 바이오 CDMO 수요 확대",
        "stocks": {
            "207940": ("글로벌 1위 규모 바이오의약품 CDMO 기업", "바이오 CDMO", 98),
            "068270": ("바이오시밀러·신약 글로벌 상업화", "바이오시밀러/신약", 96),
            "196170": ("피하주사(SC) 제형 변경 플랫폼 글로벌 기술수출", "플랫폼 신약", 96),
            "141080": ("ADC 항체약물접합체 플랫폼 글로벌 기술이전", "ADC 신약", 95),
            "000100": ("렉라자 FDA 승인 등 글로벌 항암 신약 상업화", "전통제약/신약", 92),
            "087010": ("장기지속형 약물전달(비만치료제 등) 플랫폼", "약물전달 플랫폼", 90),
        },
    },
    "의료기기": {
        "industry_stage": "성장 중 (미용·진단·임플란트 수출)",
        "outlook": "글로벌 미용의료·체외진단·X-ray 디텍터·의료AI 수출 확대 및 소모품 반복 매출",
        "stocks": {
            "214150": ("슈링크·볼뉴머 등 피부미용 의료기기 및 소모품 수출", "미용 의료기기", 97),
            "214450": ("리쥬란 등 재생의학·에스테틱 의료기기 고성장", "에스테틱 의료기기", 95),
            "328130": ("암 진단·치료용 의료 AI 소프트웨어 글로벌 상용화", "의료 AI", 93),
            "145720": ("치과용 임플란트·디지털 덴티스트리 수출", "치과 의료기기", 91),
            "099190": ("혈당측정기 및 연속혈당측정기(CGM) 개발·제조", "체외진단/CGM", 92),
            "228850": ("디지털 X-ray 디텍터·산업용 AXI 반도체 검사장비 공급", "의료/반도체 디텍터", 90),
            "096530": ("분자진단 시약 및 진단 플랫폼 글로벌 공급", "체외진단", 88),
        },
    },
    "화장품": {
        "industry_stage": "재성장 (북미·글로벌 K-뷰티)",
        "outlook": "북미·유럽·일본 중심 K-뷰티 수출 호조로 ODM 및 인디 브랜드 동반 성장",
        "stocks": {
            "278470": ("메디큐브·뷰티 디바이스 북미 중심 고성장", "뷰티 브랜드/디바이스", 96),
            "192820": ("글로벌 1위 화장품 ODM 제조사", "화장품 ODM", 96),
            "161890": ("선케어·스킨케어 중심 대형 화장품 ODM", "화장품 ODM", 95),
            "090430": ("글로벌 브랜드 포트폴리오 및 북미 확장", "대형 브랜드", 93),
            "257720": ("K-뷰티 글로벌 B2B 유통 플랫폼 핵심", "화장품 유통", 94),
        },
    },
    "2차전지": {
        "industry_stage": "조정 후 재도약 모색",
        "outlook": "전기차 캐즘 조정 이후 저가형 배터리·전고체·북미 ESS 수요로 반등 모색",
        "stocks": {
            "373220": ("글로벌 셀 메이커, 북미 전기차·ESS 생산 거점", "배터리 셀", 98),
            "006400": ("각형 배터리 및 전고체 배터리 선도 개발", "배터리 셀", 96),
            "247540": ("하이니켈 양극재 글로벌 선도 공급사", "양극재 소재", 95),
            "003670": ("양극재·음극재 동시 생산 핵심 소재 기업", "양극/음극재", 94),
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
            "012330": ("전기차 구동모터·PE시스템·배터리시스템 공급", "전동화 부품", 94),
            "018880": ("전기차 열관리(히트펌프) 시스템 글로벌 공급", "열관리 부품", 92),
            "373220": ("전기차용 리튬이온 배터리 셀 주력 공급", "배터리 셀", 93),
        },
    },
    "ESS": {
        "industry_stage": "성장 중",
        "outlook": "신재생에너지 및 AI 데이터센터 전력 안정화용 북미 LFP ESS 급성장",
        "stocks": {
            "373220": ("북미 ESS 전용 라인 확대 및 대규모 수주", "ESS 배터리 셀", 96),
            "006400": ("전력용 ESS(SBB) 글로벌 수주 확대", "ESS 시스템/셀", 95),
            "010120": ("ESS 전력변환장치(PCS) 및 에너지관리시스템", "ESS 전력제어", 92),
            "267260": ("ESS 연계 변전·배전 전력 솔루션", "ESS 인프라", 85),
        },
    },
    "우주항공": {
        "industry_stage": "성장 초기",
        "outlook": "저궤도 위성통신·발사체 등 민간 뉴스페이스 생태계 확장",
        "stocks": {
            "012450": ("누리호 체계종합 및 항공기 엔진 제작 핵심", "발사체/엔진", 97),
            "047810": ("항공기·위성 본체 제작 및 우주 체계 종합", "항공기/위성", 96),
            "272210": ("저궤도 통신위성·SAR 위성 탑재체 기술 보유", "위성 탑재체", 95),
            "099320": ("초소형 지구관측 위성 제조 및 영상 서비스", "위성 제조", 94),
            "189300": ("저궤도 위성통신용 안테나 글로벌 1위", "위성 안테나", 94),
        },
    },
    "양자컴퓨터": {
        "industry_stage": "도입기 (초기 상용화)",
        "outlook": "양자암호통신(QKD)·양자내성암호(PQC) 보안 분야부터 단계적 상용화 (변동성 큼)",
        "stocks": {
            "017670": ("양자암호통신(IDQ) 자회사 및 양자 보안 생태계", "양자통신/보안", 90),
            "121800": ("양자암호통신용 광소자·광트랜시버 기술", "양자 광부품", 86),
            "307750": ("양자내성암호(PQC) 보안 칩·솔루션", "양자 보안", 85),
            "263770": ("양자암호 보안 관련 솔루션 연계", "보안 솔루션", 80),
        },
    },
    "사이버보안": {
        "industry_stage": "성장 중",
        "outlook": "AI 기반 공격 증가 및 제로트러스트 보안 의무화로 기업 보안 투자 확대",
        "stocks": {
            "053800": ("국내 대표 엔드포인트·네트워크 통합 사이버보안 기업", "종합 보안", 97),
            "263860": ("네트워크 접근제어(NAC)·EDR 제로트러스트 주력", "네트워크/EDR", 95),
            "052400": ("보안관제·방화벽·클라우드 보안 서비스", "보안관제/솔루션", 92),
            "217270": ("웹방화벽(WAF)·클라우드 보안(SECaaS) 전문", "클라우드 보안", 92),
            "041440": ("DB·웹 보안 및 인증 솔루션", "인증/보안", 88),
        },
    },
}


# ==============================================================================
# 3. 네이버 금융 기반 클라우드 안정형 데이터 수집기 (KRX IP 차단 완전 회피)
# ==============================================================================
@st.cache_data(ttl=1200, show_spinner=False)
def fetch_fchart_ohlcv(symbol: str, count: int = 270) -> pd.DataFrame:
    """네이버 fchart XML 일봉 수집 (종목코드 6자리 또는 KOSPI / KOSDAQ)"""
    url = f"https://fchart.stock.naver.com/sise.nhn?symbol={symbol}&timeframe=day&count={count}&requestType=0"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        rows = []
        for item in root.findall(".//item"):
            parts = item.attrib.get("data", "").split("|")
            if len(parts) < 6:
                continue
            dt_s, o, h, l, c, v = parts[:6]
            if c in ("null", "", "0"):
                continue
            rows.append((dt_s, float(o), float(h), float(l), float(c), float(v)))
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows, columns=["날짜", "시가", "고가", "저가", "종가", "거래량"])
        df["날짜"] = pd.to_datetime(df["날짜"], format="%Y%m%d")
        df = df.set_index("날짜").sort_index()
        df["등락률"] = df["종가"].pct_change().fillna(0.0) * 100.0
        df["거래대금"] = df["종가"] * df["거래량"]
        return df
    except Exception:
        return pd.DataFrame()


def _parse_market_sum_page(sosok: int, page: int) -> List[Dict]:
    """네이버 금융 시가총액 순위 페이지 1장(50종목) 파싱"""
    url = f"https://finance.naver.com/sise/sise_market_sum.naver?sosok={sosok}&page={page}"
    mkt_name = "KOSPI" if sosok == 0 else "KOSDAQ"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.content.decode("cp949", errors="ignore"), "lxml")
        tbl = soup.select_one("table.type_2")
        if not tbl:
            return []
        rows = []
        for tr in tbl.select("tbody tr"):
            tds = tr.select("td")
            if len(tds) < 12:
                continue
            a = tds[1].select_one("a")
            if not a or "code=" not in a.get("href", ""):
                continue
            m = re.search(r"code=(\d{6})", a["href"])
            if not m:
                continue
            code = m.group(1)
            name = a.get_text(strip=True)
            price = _to_num(tds[2].get_text(strip=True))
            chg_pct = _to_num(tds[4].get_text(strip=True))
            mkt_cap_uk = _to_num(tds[6].get_text(strip=True))
            frgn_pct = _to_num(tds[8].get_text(strip=True))
            vol = _to_num(tds[9].get_text(strip=True))
            per = _to_num(tds[10].get_text(strip=True))
            roe = _to_num(tds[11].get_text(strip=True))
            if pd.isna(price) or price <= 0:
                continue
            rows.append({
                "종목코드": code,
                "종목명": name,
                "시장": mkt_name,
                "현재가": price,
                "당일등락률": 0.0 if pd.isna(chg_pct) else chg_pct,
                "시가총액(억)": 0.0 if pd.isna(mkt_cap_uk) else mkt_cap_uk,
                "외국인비율(%)": frgn_pct,
                "거래량": 0.0 if pd.isna(vol) else vol,
                "추정거래대금(억)": (price * (0.0 if pd.isna(vol) else vol)) / 1e8,
                "PER": per,
                "ROE": roe,
            })
        return rows
    except Exception:
        return []


@st.cache_data(ttl=1200, show_spinner=False)
def fetch_market_universe(max_stocks: int = 2000) -> Tuple[pd.DataFrame, Dict]:
    """KOSPI + KOSDAQ 전종목 스냅샷(최대 max_stocks) 및 지수 정보 수집"""
    df_kp = fetch_fchart_ohlcv("KOSPI", count=65)
    df_kq = fetch_fchart_ohlcv("KOSDAQ", count=65)

    base_date = df_kp.index[-1].strftime("%Y-%m-%d") if not df_kp.empty else datetime.now().strftime("%Y-%m-%d")

    def _idx_info(df_i):
        if df_i is None or len(df_i) < 6:
            return {"close": 0.0, "chg_1d": 0.0, "chg_5d": 0.0}
        return {
            "close": round(float(df_i["종가"].iloc[-1]), 2),
            "chg_1d": round(float(df_i["등락률"].iloc[-1]), 2),
            "chg_5d": round((float(df_i["종가"].iloc[-1]) / float(df_i["종가"].iloc[-6]) - 1) * 100, 2),
        }

    # KOSPI·KOSDAQ 시총순 페이지 병렬 수집 (페이지당 50종목)
    pages_each = max(4, min(22, int(max_stocks / 100) + 2))
    tasks = [(0, p) for p in range(1, pages_each + 1)] + [(1, p) for p in range(1, pages_each + 1)]
    all_rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        for res in ex.map(lambda args: _parse_market_sum_page(*args), tasks):
            all_rows.extend(res)

    df_u = pd.DataFrame(all_rows)
    if df_u.empty:
        return df_u, {"base_date": base_date, "error": "시장 종목 수집 실패"}

    df_u = df_u.drop_duplicates(subset=["종목코드"]).set_index("종목코드")
    df_u = df_u.sort_values("시가총액(억)", ascending=False).head(max_stocks)

    meta = {
        "base_date": base_date,
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "네이버 금융 (시세·fchart 기준)",
        "kospi": _idx_info(df_kp),
        "kosdaq": _idx_info(df_kq),
        "up_cnt": int((df_u["당일등락률"] > 0).sum()),
        "down_cnt": int((df_u["당일등락률"] < 0).sum()),
        "flat_cnt": int((df_u["당일등락률"] == 0).sum()),
        "total_val_uk": round(float(df_u["추정거래대금(억)"].sum()), 1),
    }
    return df_u, meta


@st.cache_data(ttl=1200, show_spinner=False)
def fetch_naver_investor_flow(code: str, pages: int = 3) -> pd.DataFrame:
    """네이버 금융 투자자별 매매동향 (기관·외국인 순매수 주수, 추정 금액, 외국인 보유율)"""
    records = []
    for p in range(1, pages + 1):
        url = f"https://finance.naver.com/item/frgn.naver?code={code}&page={p}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=10)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.content.decode("cp949", errors="ignore"), "lxml")
            target_tbl = None
            for tbl in soup.select("table.type2"):
                if "기관" in tbl.get_text() and "외국인" in tbl.get_text():
                    target_tbl = tbl
                    break
            if not target_tbl:
                continue
            for tr in target_tbl.select("tr"):
                tds = tr.select("td")
                if len(tds) != 9:
                    continue
                dt_txt = tds[0].get_text(strip=True)
                if not re.match(r"\d{4}\.\d{2}\.\d{2}", dt_txt):
                    continue
                close = _to_num(tds[1].get_text(strip=True))
                chg = _to_num(tds[3].get_text(strip=True))
                vol = _to_num(tds[4].get_text(strip=True))
                inst_qty = _to_num(tds[5].get_text(strip=True))
                frgn_qty = _to_num(tds[6].get_text(strip=True))
                frgn_ratio = _to_num(tds[8].get_text(strip=True))
                records.append({
                    "날짜": pd.to_datetime(dt_txt, format="%Y.%m.%d"),
                    "종가": close,
                    "등락률": chg,
                    "거래량": vol,
                    "기관순매수(주)": 0.0 if pd.isna(inst_qty) else inst_qty,
                    "외국인순매수(주)": 0.0 if pd.isna(frgn_qty) else frgn_qty,
                    "기관추정(억)": (0.0 if pd.isna(inst_qty) else inst_qty) * (0.0 if pd.isna(close) else close) / 1e8,
                    "외국인추정(억)": (0.0 if pd.isna(frgn_qty) else frgn_qty) * (0.0 if pd.isna(close) else close) / 1e8,
                    "외국인지분율(%)": frgn_ratio,
                })
        except Exception:
            continue
    if not records:
        return pd.DataFrame()
    return pd.DataFrame(records).drop_duplicates(subset=["날짜"]).set_index("날짜").sort_index()


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_naver_company_profile(code: str) -> Dict:
    """네이버 금융 종목 메인에서 업종, 기업개요, 분기/연간 핵심 재무제표 수집 (API 키 불필요)"""
    url = f"https://finance.naver.com/item/main.naver?code={code}"
    result = {
        "available": False, "stock_name": code, "market": "-", "sector": "확인 불가",
        "summary": "", "latest_quarter": {}, "annual_df": pd.DataFrame(), "quarter_df": pd.DataFrame(),
        "source": "네이버 금융 기업현황",
    }
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.content.decode("cp949", errors="ignore"), "lxml")

        title_el = soup.select_one("div.wrap_company h2 a")
        if title_el:
            result["stock_name"] = title_el.get_text(strip=True)

        desc_el = soup.select_one("div.wrap_company div.description img")
        if desc_el and desc_el.get("alt"):
            result["market"] = desc_el["alt"].upper()

        sec_el = soup.select_one("a[href*='sise_group_detail.naver?type=upjong']")
        if sec_el:
            result["sector"] = sec_el.get_text(strip=True)

        sum_ps = [p.get_text(strip=True) for p in soup.select("#summary_info p")]
        result["summary"] = " ".join(sum_ps)

        # 기업실적분석 테이블 파싱 (연간 4열 + 분기 6열)
        fin_tbl = soup.select_one("div.section.cop_analysis table.tb_type1")
        if fin_tbl:
            thead_trs = fin_tbl.select("thead tr")
            if len(thead_trs) >= 2:
                cols = [th.get_text(strip=True) for th in thead_trs[1].select("th")]
                ann_cols = cols[:4]
                qtr_cols = cols[4:10]
                ann_data = {c: {} for c in ann_cols}
                qtr_data = {c: {} for c in qtr_cols}

                for tr in fin_tbl.select("tbody tr"):
                    th = tr.select_one("th")
                    tds = tr.select("td")
                    if not th or len(tds) < 4:
                        continue
                    metric = th.get_text(strip=True)
                    vals = [_to_num(td.get_text(strip=True)) for td in tds]
                    for i, c in enumerate(ann_cols):
                        if i < len(vals):
                            ann_data[c][metric] = vals[i]
                    for i, c in enumerate(qtr_cols):
                        idx = 4 + i
                        if idx < len(vals):
                            qtr_data[c][metric] = vals[idx]

                df_ann = pd.DataFrame(ann_data).T.dropna(how="all")
                df_qtr = pd.DataFrame(qtr_data).T.dropna(how="all")
                result["annual_df"] = df_ann
                result["quarter_df"] = df_qtr

                # 가장 최근 확정 분기(추정치 (E) 제외 우선) 추출
                actual_q = [idx for idx in df_qtr.index if "(E)" not in str(idx) and pd.notna(df_qtr.loc[idx].get("매출액", np.nan))]
                pick_q = actual_q[-1] if actual_q else (df_qtr.index[-1] if not df_qtr.empty else None)
                if pick_q is not None:
                    row_q = df_qtr.loc[pick_q]
                    # 전년 동기 비교 (4분기 전)
                    yoy = {}
                    q_list = list(df_qtr.index)
                    p_idx = q_list.index(pick_q)
                    prev_row = df_qtr.iloc[p_idx - 4] if p_idx >= 4 else None
                    for m_key in ("매출액", "영업이익", "당기순이익"):
                        cur_v = row_q.get(m_key, np.nan)
                        prv_v = prev_row.get(m_key, np.nan) if prev_row is not None else np.nan
                        if pd.notna(cur_v) and pd.notna(prv_v):
                            yoy[m_key] = "전년 동기 대비 증가" if cur_v > prv_v else ("전년 동기 대비 감소" if cur_v < prv_v else "전년 동기 수준")
                        else:
                            yoy[m_key] = ""

                    # 최근 분기 적자 기록 여부 체크
                    recent_op = df_qtr["영업이익"].dropna().tail(4) if "영업이익" in df_qtr.columns else pd.Series(dtype=float)
                    has_recent_loss = bool((recent_op < 0).any())

                    result["latest_quarter"] = {
                        "period": pick_q,
                        "매출액": row_q.get("매출액", np.nan),
                        "영업이익": row_q.get("영업이익", np.nan),
                        "당기순이익": row_q.get("당기순이익", np.nan),
                        "영업이익률": row_q.get("영업이익률", np.nan),
                        "부채비율": row_q.get("부채비율", np.nan),
                        "ROE": row_q.get("ROE(지배주주)", np.nan),
                        "PER": row_q.get("PER(배)", np.nan),
                        "PBR": row_q.get("PBR(배)", np.nan),
                        "yoy": yoy,
                        "has_recent_loss": has_recent_loss,
                    }
        result["available"] = True
        return result
    except Exception:
        return result


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_disclosures(code: str) -> Tuple[List[Dict], str]:
    """OpenDART 키 있으면 DART API 우선, 없으면 네이버 금융 전자공시 탭 자동 수집"""
    dart_key = get_secret("DART_API_KEY")
    if dart_key:
        try:
            cache_path = "./dart_corp_cache.json"
            if os.path.exists(cache_path):
                with open(cache_path, "r", encoding="utf-8") as f:
                    cmap = json.load(f)
            else:
                r = requests.get("https://opendart.fss.or.kr/api/corpCode.xml", params={"crtfc_key": dart_key}, timeout=20)
                cmap = {}
                with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                    root = ET.fromstring(zf.read(zf.namelist()[0]))
                for it in root.findall("list"):
                    sc, cc = (it.findtext("stock_code") or "").strip(), (it.findtext("corp_code") or "").strip()
                    if sc and cc:
                        cmap[sc] = cc
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(cmap, f)
            cc = cmap.get(code)
            if cc:
                end_dt = datetime.now()
                bgn_dt = end_dt - timedelta(days=90)
                data = requests.get(
                    "https://opendart.fss.or.kr/api/list.json",
                    params={"crtfc_key": dart_key, "corp_code": cc, "bgn_de": bgn_dt.strftime("%Y%m%d"), "end_de": end_dt.strftime("%Y%m%d"), "page_count": 20},
                    timeout=12,
                ).json()
                if data.get("status") == "000":
                    items = [
                        {"title": x["report_nm"], "date": x["rcept_dt"], "source": x.get("flr_nm", "DART"),
                         "link": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={x['rcept_no']}"}
                        for x in data.get("list", [])
                    ]
                    return items, "금융감독원 OpenDART"
        except Exception:
            pass

    # Fallback: 네이버 금융 전자공시 탭 (API 키 불필요)
    try:
        url = f"https://finance.naver.com/item/news_notice.naver?code={code}&page=1"
        resp = requests.get(url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(resp.content.decode("cp949", errors="ignore"), "lxml")
        items = []
        cutoff = datetime.now() - timedelta(days=95)
        for tr in soup.select("table.type6 tr"):
            a = tr.select_one("td.title a")
            dt_td = tr.select_one("td.date")
            info_td = tr.select_one("td.info")
            if not a or not dt_td:
                continue
            dt_s = dt_td.get_text(strip=True)
            try:
                if datetime.strptime(dt_s, "%Y.%m.%d") < cutoff:
                    continue
            except Exception:
                pass
            href = a.get("href", "")
            link = f"https://finance.naver.com{href}" if href.startswith("/") else href
            items.append({
                "title": a.get_text(strip=True),
                "date": dt_s,
                "source": info_td.get_text(strip=True) if info_td else "전자공시",
                "link": link,
            })
        return items[:15], "네이버 금융 전자공시(KRX·DART)"
    except Exception:
        return [], "공시 조회 불가"


ISSUE_RULES = [
    ("악재·위험", ["유상증자", "전환사채", "CB", "BW", "계약해지", "소송", "횡령", "적자", "어닝쇼크", "관리종목"]),
    ("실적·수주", ["공급계약", "수주", "실적", "영업이익", "최대실적", "흑자전환", "납품", "매출", "배당"]),
    ("성장·신사업", ["시설투자", "증설", "신사업", "제휴", "MOU", "특허", "FDA", "임상", "승인", "수출", "검사", "AI"]),
    ("단기 재료", ["상한가", "급등", "강세", "테마", "관련주", "수혜주", "부각"]),
]


def _classify_news(title: str) -> str:
    for lbl, kws in ISSUE_RULES:
        if any(k in title for k in kws):
            return lbl
    return "일반 이슈"


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_news(query: str, display: int = 10) -> Tuple[List[Dict], str]:
    cid, csec = get_secret("NAVER_CLIENT_ID"), get_secret("NAVER_CLIENT_SECRET")
    if cid and csec:
        try:
            r = requests.get(
                "https://openapi.naver.com/v1/search/news.json",
                headers={"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": csec},
                params={"query": query, "display": display, "sort": "date"},
                timeout=10,
            )
            r.raise_for_status()
            items = []
            for it in r.json().get("items", []):
                t = html.unescape(re.sub(r"<[^>]+>", "", it.get("title", ""))).strip()
                items.append({
                    "title": t, "date": it.get("pubDate", "")[:16], "source": "네이버 뉴스",
                    "link": it.get("originallink") or it.get("link", ""), "category": _classify_news(t),
                })
            return items, "네이버 뉴스 Open API"
        except Exception:
            pass
    try:
        q = urllib.parse.quote(f"{query} 주식")
        r = requests.get(f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko", headers=HEADERS, timeout=10)
        root = ET.fromstring(r.content)
        items = []
        for it in root.findall(".//item")[:display]:
            t = html.unescape(it.findtext("title") or "").strip()
            src = it.find("source")
            items.append({
                "title": t, "date": (it.findtext("pubDate") or "")[:16],
                "source": src.text if (src is not None and src.text) else "Google News",
                "link": it.findtext("link") or "", "category": _classify_news(t),
            })
        return items, "Google News RSS"
    except Exception:
        return [], "뉴스 수집 불가"


# ==============================================================================
# 4. 기술적 분석 · 세력 흔적(매집 각인) 탐지 · 테마 수급 점수 엔진
# ==============================================================================
def analyze_stock_technicals(df_ohlcv: pd.DataFrame, df_idx: Optional[pd.DataFrame] = None) -> Tuple[pd.DataFrame, Dict]:
    if df_ohlcv is None or len(df_ohlcv) < 25:
        return pd.DataFrame(), {"available": False}

    df = df_ohlcv.copy().sort_index()
    c, h, l, v = df["종가"], df["고가"], df["저가"], df["거래량"]
    val = df["거래대금"]

    df["MA20"] = c.rolling(20).mean()
    df["MA50"] = c.rolling(50).mean()
    df["MA200"] = c.rolling(200).mean()

    delta = c.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    df["RSI14"] = 100 - (100 / (1 + gain / loss.replace(0, np.nan)))

    df["MACD"] = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    df["MACD_SIG"] = df["MACD"].ewm(span=9, adjust=False).mean()
    tr = pd.concat([h - l, (h - c.shift(1)).abs(), (l - c.shift(1)).abs()], axis=1).max(axis=1)
    df["ATR14"] = tr.rolling(14).mean()
    df["VOL_RATIO20"] = v / v.rolling(20).mean().replace(0, np.nan)
    df["VAL_RATIO5"] = val / val.shift(1).rolling(5).mean().replace(0, np.nan)

    last, prev = df.iloc[-1], df.iloc[-2]
    curr = float(last["종가"])
    ma20 = float(last["MA20"]) if pd.notna(last["MA20"]) else np.nan
    ma50 = float(last["MA50"]) if pd.notna(last["MA50"]) else np.nan
    ma200 = float(last["MA200"]) if pd.notna(last["MA200"]) else np.nan

    if pd.notna(ma200) and pd.notna(ma50) and pd.notna(ma20):
        ma_align = "완전 정배열 (20>50>200)" if ma20 > ma50 > ma200 else ("완전 역배열" if ma20 < ma50 < ma200 else "수렴·전환 구간")
    else:
        ma_align = "장기 이평 데이터 부족"

    gc_status = "해당 없음"
    if pd.notna(ma20) and pd.notna(ma50):
        r5 = df.tail(5)
        if ((r5["MA20"].shift(1) <= r5["MA50"].shift(1)) & (r5["MA20"] > r5["MA50"])).any():
            gc_status = "20/50일 골든크로스 발생"
        elif -3.5 <= (ma20 / ma50 - 1) * 100 < 0 and last["MA20"] > prev["MA20"]:
            gc_status = "20/50일 골든크로스 임박"

    w250 = df.tail(min(len(df), 250))
    w60 = df.tail(min(len(df), 60))
    w40 = df.tail(min(len(df), 40))

    high_52w, low_52w = float(w250["고가"].max()), float(w250["저가"].min())
    box_pct = ((w40["종가"].max() - w40["종가"].min()) / w40["종가"].min() * 100) if w40["종가"].min() > 0 else np.nan
    gap200 = abs(ma20 - ma200) / ma200 * 100 if (pd.notna(ma20) and pd.notna(ma200) and ma200 > 0) else np.nan
    ret_5d = (curr / float(c.iloc[-6]) - 1) * 100 if len(c) >= 6 else 0.0
    ret_20d = (curr / float(c.iloc[-21]) - 1) * 100 if len(c) >= 21 else 0.0
    up_days_5d = int((df["등락률"].tail(5) > 0).sum())

    # 매집봉(세력 흔적) 카운트: 최근 20일 내 거래량 20일평균 2.2배 이상 & 당일 상승(0%~15%)
    r20 = df.tail(20)
    accum_candles = int(((r20["VOL_RATIO20"] >= 2.2) & (r20["등락률"] >= 0) & (r20["등락률"] <= 15)).sum())

    # 시장 대비 상대강도
    rs_20d = np.nan
    if df_idx is not None and not df_idx.empty:
        al = pd.DataFrame({"s": c, "m": df_idx["종가"]}).dropna()
        if len(al) >= 21:
            rs_20d = ((al["s"].iloc[-1] / al["s"].iloc[-21]) - (al["m"].iloc[-1] / al["m"].iloc[-21])) * 100

    # 초기 상승 패턴 체크 (5항목)
    dd_1y = (low_52w / high_52w - 1) * 100 if high_52w > 0 else 0.0
    checks = [
        ("1년 내 장기 조정(-25% 이상) 이력", dd_1y <= -25.0 and curr <= high_52w * 0.85, f"최대 낙폭 {dd_1y:.1f}%"),
        ("최근 40일 박스권 바닥 형성", bool(pd.notna(box_pct) and box_pct <= 20.0), f"40일 변동폭 {box_pct:.1f}%"),
        ("200일선-20일선 간격 수렴(12% 이내)", bool(pd.notna(gap200) and gap200 <= 12.0), f"이격 {gap200:.1f}%" if pd.notna(gap200) else "부족"),
        ("거래량 유입(20일 평균 1.5배 이상)", bool((last["VOL_RATIO20"] or 0) >= 1.5), f"거래량 {last['VOL_RATIO20']:.2f}배"),
        ("20/50일 골든크로스 발생/임박", "골든크로스" in gc_status, gc_status),
    ]
    matched = sum(1 for _, ok, _ in checks if ok)
    if ret_20d >= 30 or ret_5d >= 18 or (last["RSI14"] or 0) >= 75:
        swing_stage = "단기 과열 (추격 주의)"
    elif matched >= 3 and ret_20d <= 20:
        swing_stage = "초기 상승 패턴 관찰"
    elif "정배열" in ma_align and ret_20d > 5:
        swing_stage = "상승 추세 진행"
    else:
        swing_stage = "바닥 탐색 / 중립"

    sup1 = round(float(w60["저가"].quantile(0.15)), 0)
    sup2 = round(float(df.tail(min(len(df), 120))["저가"].min()), 0)
    res1 = round(float(w60["고가"].max()), 0)
    res2 = round(float(df.tail(min(len(df), 120))["고가"].max()), 0)
    atr = float(last["ATR14"]) if pd.notna(last["ATR14"]) else curr * 0.03

    return df, {
        "available": True,
        "base_date": df.index[-1].strftime("%Y-%m-%d"),
        "close": curr,
        "high_52w": high_52w, "low_52w": low_52w,
        "ret_5d": round(ret_5d, 2), "ret_20d": round(ret_20d, 2),
        "up_days_5d": up_days_5d,
        "ma20": round(ma20, 0) if pd.notna(ma20) else None,
        "ma50": round(ma50, 0) if pd.notna(ma50) else None,
        "ma200": round(ma200, 0) if pd.notna(ma200) else None,
        "ma_align": ma_align, "gc_status": gc_status,
        "rsi14": round(float(last["RSI14"]), 1) if pd.notna(last["RSI14"]) else None,
        "vol_ratio20": round(float(last["VOL_RATIO20"]), 2) if pd.notna(last["VOL_RATIO20"]) else 1.0,
        "val_ratio5": round(float(last["VAL_RATIO5"]), 2) if pd.notna(last["VAL_RATIO5"]) else 1.0,
        "box_pct": round(float(box_pct), 1) if pd.notna(box_pct) else None,
        "gap200": round(float(gap200), 1) if pd.notna(gap200) else None,
        "accum_candles_20d": accum_candles,
        "rs_20d": round(float(rs_20d), 2) if pd.notna(rs_20d) else None,
        "matched_early": matched, "early_checks": checks, "swing_stage": swing_stage,
        "support_1": sup1, "support_2": sup2, "resist_1": res1, "resist_2": res2, "atr14": round(atr, 0),
    }


def _winsorized_minmax(s: pd.Series) -> pd.Series:
    s = s.astype(float).replace([np.inf, -np.inf], np.nan)
    if s.dropna().empty or s.nunique(dropna=True) <= 1:
        return pd.Series(0.5, index=s.index)
    lo, hi = s.quantile(0.05), s.quantile(0.95)
    return ((s.clip(lo, hi) - lo) / (hi - lo)).fillna(0.0) if hi != lo else pd.Series(0.5, index=s.index)


@st.cache_data(ttl=1200, show_spinner=False)
def run_theme_scan_engine(df_u: pd.DataFrame, meta: Dict, custom_theme_str: str = "") -> Tuple[pd.DataFrame, Dict, pd.DataFrame]:
    """모든 테마 구성 종목의 65일 일봉·수급을 병렬 수집하여 테마 수급 점수(100점) 및 5단계 분류"""
    theme_map: Dict[str, List[Dict]] = {}
    all_codes = set()

    for t_name, info in THEME_SEED_DB.items():
        members = []
        for code, (rat, role_h, rel) in info["stocks"].items():
            if code in df_u.index:
                members.append({
                    "종목코드": code, "종목명": df_u.loc[code, "종목명"],
                    "테마연관근거": rat, "공급망역할": role_h, "연관신뢰도": rel,
                })
                all_codes.add(code)
        if members:
            theme_map[t_name] = members

    # 사용자 신규 테마 키워드 동적 추가
    if custom_theme_str.strip() and ":" in custom_theme_str:
        tk, kws_raw = custom_theme_str.split(":", 1)
        kws = [x.strip() for x in kws_raw.split(",") if x.strip()]
        dyn = []
        for code, row in df_u.iterrows():
            if any(k in str(row["종목명"]) for k in kws):
                dyn.append({
                    "종목코드": code, "종목명": row["종목명"],
                    "테마연관근거": f"신규 키워드({', '.join(kws)}) 매칭 후보", "공급망역할": "신규 후보", "연관신뢰도": 65,
                })
                all_codes.add(code)
        if dyn:
            theme_map[f"[신규] {tk.strip()}"] = dyn

    # 병렬로 구성 종목 65일 일봉 + 20일 외국인·기관 수급 수집
    def _fetch_one(code: str):
        df_o = fetch_fchart_ohlcv(code, count=65)
        df_f = fetch_naver_investor_flow(code, pages=1)
        if df_o.empty or len(df_o) < 6:
            return code, None
        c = df_o["종가"]
        v = df_o["거래량"]
        val = df_o["거래대금"] / 1e8
        val_5d_avg = float(val.iloc[-6:-1].mean()) if len(val) >= 6 else float(val.mean())
        vol_5d_avg = float(v.iloc[-6:-1].mean()) if len(v) >= 6 else float(v.mean())
        val_today = float(val.iloc[-1])
        val_prev = float(val.iloc[-2]) if len(val) >= 2 else val_today

        f5 = float(df_f["외국인추정(억)"].tail(5).sum()) if not df_f.empty else 0.0
        i5 = float(df_f["기관추정(억)"].tail(5).sum()) if not df_f.empty else 0.0
        f20 = float(df_f["외국인추정(억)"].tail(20).sum()) if not df_f.empty else 0.0
        i20 = float(df_f["기관추정(억)"].tail(20).sum()) if not df_f.empty else 0.0

        return code, {
            "종가": float(c.iloc[-1]),
            "당일등락률": float(df_o["등락률"].iloc[-1]),
            "5일등락률": (float(c.iloc[-1]) / float(c.iloc[-6]) - 1) * 100,
            "20일등락률": (float(c.iloc[-1]) / float(c.iloc[-21]) - 1) * 100 if len(c) >= 21 else 0.0,
            "거래대금(억)": val_today,
            "전일거래대금(억)": val_prev,
            "5일평균거래대금(억)": val_5d_avg,
            "5일거래대금배수": val_today / val_5d_avg if val_5d_avg > 0 else 1.0,
            "거래량배수": float(v.iloc[-1]) / vol_5d_avg if vol_5d_avg > 0 else 1.0,
            "5일상승일수": int((df_o["등락률"].tail(5) > 0).sum()),
            "외국인5일(억)": f5, "기관5일(억)": i5, "외인기관20일(억)": f20 + i20,
            "val_series_5d": val.tail(5),
        }

    stock_stats = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
        for code, res in ex.map(_fetch_one, list(all_codes)):
            if res is not None:
                stock_stats[code] = res

    df_stats = pd.DataFrame({k: {kk: vv for kk, vv in v.items() if kk != "val_series_5d"} for k, v in stock_stats.items()}).T
    if df_stats.empty:
        return pd.DataFrame(), theme_map, pd.DataFrame()
    df_stats.index.name = "종목코드"
    df_stats = df_stats.join(df_u[["종목명", "시장", "시가총액(억)"]], how="left")

    mkt_ret5 = (meta["kospi"]["chg_5d"] + meta["kosdaq"]["chg_5d"]) / 2.0
    rows = []
    daily_5d_by_theme = {}

    for t_name, members in theme_map.items():
        codes = [m["종목코드"] for m in members if m["종목코드"] in df_stats.index]
        if not codes:
            continue
        sub = df_stats.loc[codes]
        tot_val = float(sub["거래대금(억)"].sum())
        prev_val = float(sub["전일거래대금(억)"].sum())
        avg5_val = float(sub["5일평균거래대금(억)"].sum())
        val_chg_1d = ((tot_val / prev_val) - 1) * 100 if prev_val > 0 else 0.0
        val_ratio_5d = tot_val / avg5_val if avg5_val > 0 else 1.0

        up_ratio = float((sub["당일등락률"] > 0).mean() * 100)
        top1_conc = (float(sub["거래대금(억)"].max()) / tot_val * 100) if tot_val > 0 else 100.0
        f5, i5 = float(sub["외국인5일(억)"].sum()), float(sub["기관5일(억)"].sum())
        fi5 = f5 + i5
        flow_lbl = "동반 순매수" if (f5 > 0 and i5 > 0) else ("외국인 순매수" if f5 > 0 else ("기관 순매수" if i5 > 0 else ("동반 순매도" if (f5 < 0 and i5 < 0) else "혼조")))

        avg_ret5 = float(sub["5일등락률"].mean())
        avg_ret20 = float(sub["20일등락률"].mean())
        vol_med = float(sub["거래량배수"].median())
        vcnt = int((sub["거래량배수"] >= 1.8).sum())
        leader = sub.sort_values(["거래대금(억)", "당일등락률"], ascending=False).iloc[0]

        # 5단계 분류 및 근거
        if val_ratio_5d < 0.85 and up_ratio < 40 and fi5 < 0:
            stage, reason = "5단계: 자금 이탈", f"거래대금 {val_ratio_5d:.2f}배 축소, 상승비율 {up_ratio:.0f}%, 외인·기관 순매도({fi5:+,.0f}억)"
        elif avg_ret5 >= 15 or (val_ratio_5d >= 2.4 and up_ratio >= 75 and avg_ret20 >= 25):
            stage, reason = "4단계: 과열 및 집중", f"단기 급등(5일 {avg_ret5:+.1f}%), 거래대금 {val_ratio_5d:.2f}배 급증, 차익실현 위험"
        elif val_ratio_5d >= 1.35 and up_ratio >= 60 and top1_conc < 58 and avg_ret5 >= 3.5:
            stage, reason = "3단계: 테마 확산", f"상승비율 {up_ratio:.0f}% 확산, 1종목 집중도 {top1_conc:.0f}%, 거래대금 {val_ratio_5d:.2f}배"
        elif val_ratio_5d >= 1.15 and (fi5 > 0 or up_ratio >= 50) and vcnt >= 2:
            stage, reason = "2단계: 수급 유입 확대", f"거래대금 {val_ratio_5d:.2f}배 확대, 거래량 급증 {vcnt}종목, 외인·기관 {fi5:+,.0f}억"
        elif (val_ratio_5d >= 1.02 or vcnt >= 1) and avg_ret5 <= 10 and up_ratio >= 25:
            stage, reason = "1단계: 자금 유입 초기", f"5일 {avg_ret5:+.1f}%(미급등), 거래대금 {val_ratio_5d:.2f}배 유입 시작, 거래량 급증 {vcnt}종목"
        else:
            stage, reason = "관망/중립", f"자금 유입·이탈 신호 약함 (거래대금 {val_ratio_5d:.2f}배, 상승비율 {up_ratio:.0f}%)"

        # 5일 일별 거래대금 합산 시계열
        s_list = [stock_stats[c]["val_series_5d"] for c in codes if c in stock_stats]
        if s_list:
            daily_5d_by_theme[t_name] = pd.concat(s_list, axis=1).fillna(0).sum(axis=1)

        rows.append({
            "테마": t_name, "종목수": len(sub), "단계": stage,
            "테마 거래대금(억)": round(tot_val, 1), "5일평균 거래대금(억)": round(avg5_val, 1),
            "전일대비 거래대금(%)": round(val_chg_1d, 1), "5일평균대비 거래대금(배)": round(val_ratio_5d, 2),
            "거래량배수": round(vol_med, 2),
            "평균 5일 등락률(%)": round(avg_ret5, 2), "평균 20일 등락률(%)": round(avg_ret20, 2),
            "상승 종목 비율(%)": round(up_ratio, 1),
            "1종목 집중도(%)": round(top1_conc, 1),
            "확산 진단": "1종목 쏠림 주의" if top1_conc >= 60 else ("복수 종목 확산" if top1_conc < 45 else "보통"),
            "외국인 5일(억)": round(f5, 1), "기관 5일(억)": round(i5, 1),
            "외인+기관 5일(억)": round(fi5, 1), "외국인·기관 수급": flow_lbl,
            "시장대비 상대강도(%)": round(avg_ret5 - mkt_ret5, 2),
            "평균 5일상승일수": round(float(sub["5일상승일수"].mean()), 2),
            "최대시가총액(억)": round(float(sub["시가총액(억)"].max()), 0),
            "대장주": leader["종목명"], "대장주코드": leader.name,
            "시장구성": "/".join(sorted(sub["시장"].dropna().unique().tolist())),
            "단계 분류 근거": reason,
        })

    df_t = pd.DataFrame(rows)
    if df_t.empty:
        return df_t, theme_map, df_stats

    # 100점 정규화 수급 점수 (거래대금25 + 수급20 + 확산15 + 거래량15 + 상대강도15 + 추세10)
    s_val = _winsorized_minmax(df_t["5일평균대비 거래대금(배)"])
    s_flw = _winsorized_minmax(df_t["외인+기관 5일(억)"] / df_t["5일평균 거래대금(억)"].clip(lower=10.0))
    conc_pen = 1.0 - 0.5 * ((df_t["1종목 집중도(%)"] - 50.0).clip(lower=0.0) / 50.0)
    s_brd = _winsorized_minmax((df_t["상승 종목 비율(%)"] / 100.0) * conc_pen)
    s_vol = _winsorized_minmax(df_t["거래량배수"])
    s_rs = _winsorized_minmax(df_t["시장대비 상대강도(%)"])
    s_trd = 0.5 * (df_t["평균 5일상승일수"] / 5.0).clip(0, 1) + 0.5 * _winsorized_minmax(df_t["평균 20일 등락률(%)"])

    raw = s_val * 25 + s_flw * 20 + s_brd * 15 + s_vol * 15 + s_rs * 15 + s_trd * 10
    liq_damp = (np.log10(df_t["테마 거래대금(억)"].clip(lower=10.0)) / np.log10(2000.0)).clip(0.55, 1.0)
    df_t["수급 점수"] = (raw * liq_damp).round(1)
    df_t = df_t.sort_values("수급 점수", ascending=False).reset_index(drop=True)
    df_t.insert(0, "순위", range(1, len(df_t) + 1))

    st.session_state["daily_5d_by_theme"] = daily_5d_by_theme
    return df_t, theme_map, df_stats


@st.cache_data(ttl=1200, show_spinner=False)
def run_accumulation_scanner(df_u: pd.DataFrame, min_cap_uk: float, min_vol_ratio: float, max_5d_ret: float, scan_limit: int = 120) -> pd.DataFrame:
    """
    ◆ 세력 흔적 스캔 · 매집 각인 전용 엔진
    시총 하한 이상 + 거래대금 상위 후보군 중:
      1) 40일 박스권 횡보(바닥 다지기)
      2) 최근 20일 내 매집봉(거래량 2.2배↑ & 급등 전 0~15% 양봉) 포착
      3) 20일·200일 이평선 수렴 및 외인·기관 순매수 동반 종목 스캔
    """
    cand = df_u[(df_u["시가총액(억)"] >= min_cap_uk) & (df_u["추정거래대금(억)"] >= 15)].sort_values("추정거래대금(억)", ascending=False).head(scan_limit)
    codes = cand.index.tolist()

    def _scan_one(code: str):
        df_o = fetch_fchart_ohlcv(code, count=250)
        _, ta = analyze_stock_technicals(df_o)
        if not ta.get("available"):
            return None
        if ta["ret_5d"] > max_5d_ret and ta["vol_ratio20"] < min_vol_ratio:
            return None
        # 횡보 + 매집봉 또는 초기 상승 패턴 충족 종목만 수급 추가 조회
        if ta["accum_candles_20d"] == 0 and ta["matched_early"] < 2:
            return None
        df_f = fetch_naver_investor_flow(code, pages=1)
        f20_qty = int(df_f["외국인순매수(주)"].tail(20).sum()) if not df_f.empty else 0
        i20_qty = int(df_f["기관순매수(주)"].tail(20).sum()) if not df_f.empty else 0
        fi20_uk = float((df_f["외국인추정(억)"] + df_f["기관추정(억)"]).tail(20).sum()) if not df_f.empty else 0.0

        score = 0
        traces = []
        if ta["accum_candles_20d"] >= 1:
            score += min(30, ta["accum_candles_20d"] * 15)
            traces.append(f"매집봉 {ta['accum_candles_20d']}회")
        if ta["box_pct"] is not None and ta["box_pct"] <= 20:
            score += 20
            traces.append(f"40일 박스권({ta['box_pct']}%)")
        if ta["gap200"] is not None and ta["gap200"] <= 12:
            score += 20
            traces.append(f"200일선 수렴({ta['gap200']}%)")
        if fi20_uk > 0:
            score += 20
            traces.append(f"외인·기관 20일 순매수({fi20_uk:+,.0f}억)")
        if "골든크로스" in ta["gc_status"]:
            score += 10
            traces.append(ta["gc_status"])

        if score < 35:
            return None
        row_u = df_u.loc[code]
        return {
            "종목코드": code, "종목명": row_u["종목명"], "시장": row_u["시장"],
            "매집각인 점수": min(100, score),
            "현재가": int(ta["close"]), "시가총액(억)": int(row_u["시가총액(억)"]),
            "5일등락률(%)": ta["ret_5d"], "거래량배수(20일)": ta["vol_ratio20"],
            "매집봉(20일)": ta["accum_candles_20d"], "40일박스폭(%)": ta["box_pct"],
            "외국인20일(주)": f20_qty, "기관20일(주)": i20_qty,
            "스윙구간": ta["swing_stage"], "포착 흔적": " · ".join(traces),
        }

    found = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
        for res in ex.map(_scan_one, codes):
            if res is not None:
                found.append(res)
    if not found:
        return pd.DataFrame()
    return pd.DataFrame(found).sort_values(["매집각인 점수", "거래량배수(20일)"], ascending=False).reset_index(drop=True)


# ==============================================================================
# 5. 세션 상태 & 상단 헤더 렌더링 (이미지 2 디자인 구현)
# ==============================================================================
for k, v in {
    "active_tab": "STEP 1 · 수급 테마 검색",
    "df_u": None, "meta": None, "df_themes": None, "theme_map": None, "df_stats": None,
    "selected_theme": None, "selected_ticker": "228850",
    "df_accum": None,
}.items():
    if k not in st.session_state:
        st.session_state[k] = v

has_gemini = bool(get_secret("GEMINI_API_KEY"))
has_openai = bool(get_secret("OPENAI_API_KEY"))
has_dart = bool(get_secret("DART_API_KEY"))
has_naver_news = bool(get_secret("NAVER_CLIENT_ID"))

header_html = f"""
<div class="top-banner">
  <div class="top-title-row">
    <span class="top-title">종목 검색기</span>
    <span class="top-sub">THEME SCANNER · ANALYST</span>
    <span>
      <span class="tier-badge">CLASSIC</span>
      <span class="tier-badge">LUXE</span>
      <span class="tier-badge active">ROYAL</span>
    </span>
  </div>
  <div class="status-row">
    <span class="status-lbl">ENGINE</span>
    <span class="{'pill-gold' if has_openai else 'pill-dim'}">OpenAI</span>
    <span class="{'pill-gold' if has_gemini else 'pill-dim'}">Gemini</span>
    <span class="pill-gold">Quant Rule</span>
    <span class="status-lbl" style="margin-left:10px;">DATA</span>
    <span class="pill-gold">네이버 금융(KRX)</span>
    <span class="{'pill-gold' if has_naver_news else 'pill-gold'}">{'네이버 뉴스' if has_naver_news else 'Google 뉴스'}</span>
    <span class="pill-gold">{'OpenDART' if has_dart else '전자공시(네이버)'}</span>
  </div>
</div>
"""
st.markdown(header_html, unsafe_allow_html=True)

# 상단 4개 메인 탭 (이미지 2 상단 내비게이션 구조)
nav_cols = st.columns(4)
tab_names = [
    "STEP 1 · 수급 테마 검색",
    "STEP 2 · 종목 분석",
    "STEP 3 · 심층 리포트",
    "◆ 세력 흔적 스캔 · 매집 각인",
]
for i, t_lbl in enumerate(tab_names):
    btn_type = "primary" if st.session_state["active_tab"] == t_lbl else "secondary"
    if nav_cols[i].button(t_lbl, type=btn_type, use_container_width=True, key=f"nav_{i}"):
        st.session_state["active_tab"] = t_lbl
        st.rerun()

st.write("")


# ==============================================================================
# TAB 1: STEP 1 · 수급 테마 검색
# ==============================================================================
if st.session_state["active_tab"] == "STEP 1 · 수급 테마 검색":
    st.markdown('<div class="green-bar">수급 테마 검색</div>', unsafe_allow_html=True)

    # 시장 현황 요약 (초기 로드 실패해도 절대 크래시하지 않음)
    if st.session_state["meta"]:
        m = st.session_state["meta"]
        mc = st.columns(5)
        mc[0].metric("KOSPI", f"{m['kospi']['close']:,.2f}", f"{m['kospi']['chg_1d']:+.2f}%")
        mc[1].metric("KOSDAQ", f"{m['kosdaq']['close']:,.2f}", f"{m['kosdaq']['chg_1d']:+.2f}%")
        mc[2].metric("상승 / 하락", f"{m['up_cnt']:,} / {m['down_cnt']:,}", f"보합 {m['flat_cnt']:,}")
        mc[3].metric("추정 거래대금", f"{m['total_val_uk']:,.0f}억")
        mc[4].metric("데이터 기준일", m["base_date"], "네이버 금융")

    # 이미지 2의 2열 슬라이더 컨트롤 박스
    with st.container(border=True):
        c1, c2 = st.columns(2)
        ret_5d_val = c1.slider("5일 누적 등락률 기준 (%)", -15.0, 40.0, 10.0, 1.0)
        vol_ratio_min = c2.slider("거래량 배수 (x)", 0.5, 5.0, 2.0, 0.1)

        c3, c4 = st.columns(2)
        up_days_min = c3.slider("상승일 하한 (최근 5일)", 0, 5, 3, 1)
        mkt_cap_min = c4.slider("시총 하한 (억 원)", 0, 10000, 1000, 100)

        c5, c6 = st.columns(2)
        max_stocks = c5.slider("분석 종목수", 300, 2000, 1500, 100)
        with c6:
            st.write("")
            force_rescan = st.checkbox("캐시 무시(강제 재스캔)", value=False)
            ret_mode = st.radio(
                "5일 등락률 적용 방식",
                ["전체 보기(점수순)", "상한 이하(미급등 초기 포착)", "하한 이상(강세 돌파)"],
                horizontal=True,
                index=0,
            )

        with st.expander("추가 수급 필터 및 신규 이슈 테마 입력"):
            fc = st.columns(4)
            only_early = fc[0].checkbox("초기·확대 유입만")
            only_fi_buy = fc[1].checkbox("외인·기관 동반 순매수만")
            only_strong_rs = fc[2].checkbox("시장 대비 강세만")
            excl_outflow = fc[3].checkbox("자금 이탈 테마 제외", value=True)
            custom_t = st.text_input("신규 이슈 테마 탐지 (형식: 테마명:키워드1,키워드2 / 예: 유리기판:유리,글라스)", "")

        scan_btn = st.button("수급 테마 스캔 실행", type="primary", use_container_width=True)

    if scan_btn:
        if force_rescan:
            fetch_market_universe.clear()
            run_theme_scan_engine.clear()
            fetch_fchart_ohlcv.clear()
            fetch_naver_investor_flow.clear()
        with st.spinner("KOSPI·KOSDAQ 시장 데이터 및 테마별 자금 흐름 스캔 중 (약 8~15초 소요)..."):
            df_u, meta = fetch_market_universe(max_stocks=max_stocks)
            if df_u.empty:
                st.error("시장 데이터를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.")
            else:
                df_t, t_map, df_stats = run_theme_scan_engine(df_u, meta, custom_t)
                st.session_state["df_u"], st.session_state["meta"] = df_u, meta
                st.session_state["df_themes"], st.session_state["theme_map"], st.session_state["df_stats"] = df_t, t_map, df_stats
                st.rerun()

    if st.session_state["df_themes"] is not None and not st.session_state["df_themes"].empty:
        df_t = st.session_state["df_themes"].copy()
        flt = df_t[df_t["최대시가총액(억)"] >= mkt_cap_min].copy()

        if ret_mode == "상한 이하(미급등 초기 포착)":
            flt = flt[flt["평균 5일 등락률(%)"] <= ret_5d_val]
        elif ret_mode == "하한 이상(강세 돌파)":
            flt = flt[(flt["평균 5일 등락률(%)"] >= ret_5d_val) & (flt["평균 5일상승일수"] >= min(up_days_min, 3))]

        if only_early:
            flt = flt[flt["단계"].isin(["1단계: 자금 유입 초기", "2단계: 수급 유입 확대"])]
        if only_fi_buy:
            flt = flt[(flt["외국인 5일(억)"] > 0) & (flt["기관 5일(억)"] > 0)]
        if only_strong_rs:
            flt = flt[flt["시장대비 상대강도(%)"] > 0]
        if excl_outflow:
            flt = flt[flt["단계"] != "5단계: 자금 이탈"]

        st.caption(f"기준일: {st.session_state['meta']['base_date']} | 수집시각: {st.session_state['meta']['fetched_at']} | ※ 테마 자금 유입은 구성 종목 거래대금·추정 수급 합계입니다.")

        show_cols = [
            "순위", "테마", "수급 점수", "단계", "전일대비 거래대금(%)", "5일평균대비 거래대금(배)",
            "테마 거래대금(억)", "외국인·기관 수급", "외인+기관 5일(억)", "상승 종목 비율(%)",
            "확산 진단", "평균 5일 등락률(%)", "대장주", "단계 분류 근거",
        ]
        st.dataframe(flt[show_cols], use_container_width=True, hide_index=True)

        if not flt.empty:
            p1, p2 = st.columns([3, 1])
            chosen = p1.selectbox("STEP 2로 넘겨 분석할 테마 선택", flt["테마"].tolist())
            if p2.button("STEP 2 · 종목 분석 이동", type="primary", use_container_width=True):
                st.session_state["selected_theme"] = chosen
                st.session_state["active_tab"] = "STEP 2 · 종목 분석"
                st.rerun()

            g1, g2 = st.columns(2)
            with g1:
                d5_map = st.session_state.get("daily_5d_by_theme", {})
                if chosen in d5_map:
                    s5 = d5_map[chosen]
                    st.plotly_chart(px.bar(x=s5.index.strftime("%m-%d"), y=s5.values, labels={"x": "날짜", "y": "거래대금(억)"}, title=f"[{chosen}] 최근 5일 거래대금 추이"), use_container_width=True)
            with g2:
                st.plotly_chart(px.scatter(flt, x="평균 5일 등락률(%)", y="5일평균대비 거래대금(배)", size="테마 거래대금(억)",
                                           color="단계", color_discrete_map=STAGE_COLORS, hover_name="테마",
                                           title="자금 유입 vs 5일 등락률 (좌상단: 미급등 초기 유입)"), use_container_width=True)
    else:
        st.info("위 슬라이더 조건을 확인한 뒤 **[수급 테마 스캔 실행]** 버튼을 누르세요.")


# ==============================================================================
# TAB 2: STEP 2 · 종목 분석 (대장주 · 핵심 · 후발 · 수혜주)
# ==============================================================================
elif st.session_state["active_tab"] == "STEP 2 · 종목 분석":
    st.markdown('<div class="green-bar">STEP 2 · 테마별 종목 분석 (대장주 · 핵심 · 후발 · 수혜주)</div>', unsafe_allow_html=True)

    if st.session_state["df_themes"] is None:
        st.warning("먼저 **STEP 1 · 수급 테마 검색**에서 스캔을 실행해 주세요.")
        if st.button("STEP 1로 이동", type="primary"):
            st.session_state["active_tab"] = "STEP 1 · 수급 테마 검색"
            st.rerun()
        st.stop()

    t_list = list(st.session_state["theme_map"].keys())
    def_idx = t_list.index(st.session_state["selected_theme"]) if st.session_state["selected_theme"] in t_list else 0
    sel_t = st.selectbox("분석 테마 선택", t_list, index=def_idx)
    st.session_state["selected_theme"] = sel_t

    members = st.session_state["theme_map"][sel_t]
    df_stats = st.session_state["df_stats"]
    codes = [m["종목코드"] for m in members if m["종목코드"] in df_stats.index]
    sub = df_stats.loc[codes].copy()
    m_map = {m["종목코드"]: m for m in members}

    sub["거래대금순위"] = sub["거래대금(억)"].rank(ascending=False, method="min").astype(int)
    sub["테마상대강도"] = (sub["5일등락률"] - float(sub["5일등락률"].mean())).round(2)
    val_q70, cap_q60 = float(sub["거래대금(억)"].quantile(0.70)), float(sub["시가총액(억)"].quantile(0.60))

    rows = []
    for code, r in sub.iterrows():
        mi = m_map[code]
        rel, rat, s_role = mi["연관신뢰도"], mi["테마연관근거"], mi["공급망역할"]
        roles, reasons = [], []

        if r["거래대금순위"] <= 2 and r["거래대금(억)"] >= val_q70 and (r["시가총액(억)"] >= cap_q60 or r["테마상대강도"] >= 0):
            roles.append("대장주")
            reasons.append(f"테마 내 거래대금 {r['거래대금순위']}위({r['거래대금(억)']:,.0f}억), 상대강도 {r['테마상대강도']:+.1f}%")
        if rel >= 90 and (r["거래대금(억)"] >= 30 or (r["외국인5일(억)"] + r["기관5일(억)"]) > 0):
            roles.append("핵심 테마주")
            reasons.append(f"사업 연관성 {rel}점({s_role})")
        if r["테마상대강도"] < 0 and r["5일등락률"] <= 8.0 and (r["거래량배수"] >= 1.25 or r["5일거래대금배수"] >= 1.15) and r["시가총액(억)"] >= 800:
            roles.append("후발 테마주")
            reasons.append(f"5일 {r['5일등락률']:+.1f}% 미상승 + 거래량 {r['거래량배수']:.2f}배 유입")
        if any(k in s_role for k in ["장비", "소재", "부품", "기판", "엔진", "기자재", "케이블", "변압기", "ODM", "설계", "디텍터", "CDMO"]) or rel >= 82:
            roles.append("수혜주")
            reasons.append(f"공급망({s_role}): {rat}")
        if not roles:
            roles.append("관찰주")
            reasons.append(rat)

        rows.append({
            "종목코드": code, "종목명": r["종목명"], "역할 분류": ", ".join(roles), "대표역할": roles[0],
            "현재가": int(r["종가"]), "시가총액(억)": int(r["시가총액(억)"]),
            "당일(%)": round(r["당일등락률"], 2), "5일(%)": round(r["5일등락률"], 2), "20일(%)": round(r["20일등락률"], 2),
            "거래대금(억)": round(r["거래대금(억)"], 1), "거래량배수": round(r["거래량배수"], 2),
            "외국인5일(억)": round(r["외국인5일(억)"], 1), "기관5일(억)": round(r["기관5일(억)"], 1),
            "테마상대강도(%)": r["테마상대강도"], "연관신뢰도": rel, "분류 근거": " | ".join(reasons),
        })

    order = {"대장주": 1, "핵심 테마주": 2, "후발 테마주": 3, "수혜주": 4, "관찰주": 5}
    df_s2 = pd.DataFrame(rows)
    df_s2["_o"] = df_s2["대표역할"].map(order).fillna(9)
    df_s2 = df_s2.sort_values(["_o", "거래대금(억)"], ascending=[True, False]).drop(columns=["_o"]).reset_index(drop=True)

    st.dataframe(df_s2.drop(columns=["대표역할"]), use_container_width=True, hide_index=True)

    opts = [f"{r['종목명']} ({r['종목코드']}) - {r['대표역할']}" for _, r in df_s2.iterrows()]
    c1, c2 = st.columns([3, 1])
    pick = df_s2.iloc[opts.index(c1.selectbox("심층 리포트를 생성할 종목 선택", opts))]
    if c2.button("STEP 3 · 심층 리포트 생성", type="primary", use_container_width=True):
        st.session_state["selected_ticker"] = pick["종목코드"]
        st.session_state["active_tab"] = "STEP 3 · 심층 리포트"
        st.rerun()


# ==============================================================================
# TAB 3: STEP 3 · 개별 종목 심층 리포트 (이미지 3 형식 그대로 구현)
# ==============================================================================
elif st.session_state["active_tab"] == "STEP 3 · 심층 리포트":
    st.markdown('<div class="navy-bar">STEP 3 · 개별 종목 심층 분석 리포트</div>', unsafe_allow_html=True)

    ic1, ic2 = st.columns([3, 1])
    ticker = ic1.text_input("종목코드 6자리 입력 (예: 000660 SK하이닉스, 228850 레이언스, 267260 HD현대일렉트릭)", value=st.session_state["selected_ticker"]).strip()
    if ic2.button("리포트 생성", type="primary", use_container_width=True):
        st.session_state["selected_ticker"] = ticker
        st.rerun()

    if not re.match(r"^\d{6}$", ticker):
        st.info("6자리 숫자 종목코드를 입력해 주세요.")
        st.stop()

    with st.spinner("기업 재무·공시·뉴스·동종업계·외국인/기관 수급·차트 분석 중..."):
        prof = fetch_naver_company_profile(ticker)
        stock_name = prof["stock_name"]
        df_o = fetch_fchart_ohlcv(ticker, count=270)
        if df_o.empty:
            st.error("해당 종목코드의 시세를 찾을 수 없습니다. 종목코드를 확인해 주세요.")
            st.stop()
        df_idx = fetch_fchart_ohlcv("KOSPI" if prof["market"] == "KOSPI" else "KOSDAQ", count=270)
        df_ta, ta = analyze_stock_technicals(df_o, df_idx)
        df_flow = fetch_naver_investor_flow(ticker, pages=3)
        disclosures, disc_src = fetch_disclosures(ticker)
        news_list, news_src = fetch_news(stock_name, display=10)

        # 시가총액 확보
        mkt_cap_uk = None
        if st.session_state["df_u"] is not None and ticker in st.session_state["df_u"].index:
            mkt_cap_uk = float(st.session_state["df_u"].loc[ticker, "시가총액(억)"])
        if mkt_cap_uk is None:
            # 네이버 메인에서 시총 직접 파싱 보완
            try:
                r_m = requests.get(f"https://finance.naver.com/item/main.naver?code={ticker}", headers=HEADERS, timeout=8)
                s_m = BeautifulSoup(r_m.content.decode("cp949", errors="ignore"), "lxml")
                em = s_m.select_one("#_market_sum")
                if em:
                    raw_cap = em.get_text(strip=True).replace(",", "").replace("조", " ").split()
                    mkt_cap_uk = float(raw_cap[0]) * 10000 + (float(raw_cap[1]) if len(raw_cap) > 1 else 0) if "조" in em.get_text() else _to_num(em.get_text())
            except Exception:
                mkt_cap_uk = np.nan

    # 1단계: 재무 건전성 10점 평가 및 한 줄 해석
    lq = prof.get("latest_quarter", {})
    q_period = lq.get("period", "최근 분기")
    rev_q = lq.get("매출액", np.nan)
    op_q = lq.get("영업이익", np.nan)
    ni_q = lq.get("당기순이익", np.nan)
    opm_q = lq.get("영업이익률", np.nan)
    debt_q = lq.get("부채비율", np.nan)
    yoy = lq.get("yoy", {})

    fin_score = 5
    fin_notes = []
    if pd.notna(debt_q):
        if debt_q <= 100:
            fin_score += 2
            fin_notes.append("부채비율이 낮고")
        elif debt_q > 200:
            fin_score -= 2
            fin_notes.append("부채비율이 높아 재무 부담이 있으며")
    if pd.notna(opm_q):
        if opm_q >= 10:
            fin_score += 2
            fin_notes.append("영업이익률이 우수하나")
        elif opm_q > 0:
            fin_score += 1
            fin_notes.append("영업이익 흑자를 유지하고 있으나")
        else:
            fin_score -= 2
            fin_notes.append("영업적자 상태이며")
    if lq.get("has_recent_loss"):
        fin_score -= 1
        fin_notes.append("최근 분기 적자 기록이 있어 점수 일부 하락.")
    else:
        fin_score += 1
        fin_notes.append("최근 4개 분기 안정적인 흑자 흐름 유지.")
    fin_score = max(1, min(10, fin_score))
    fin_one_line = f"재무 건전성 점수 {fin_score}/10, 이유: {' '.join(fin_notes)}" if lq else "재무 건전성 점수: 분기 재무 데이터 확인 불가"

    # 3단계: 소속 테마 및 동종업계 흐름 분석
    matched_themes = []
    biz_rationale = ""
    for tn, info in THEME_SEED_DB.items():
        if ticker in info["stocks"]:
            matched_themes.append(tn)
            if not biz_rationale:
                biz_rationale = info["stocks"][ticker][0]
    theme_display = ", ".join(matched_themes) if matched_themes else prof["sector"]

    # 테마 내 대장주 여부 & 동종업계 흐름
    leader_status = "개별 조회 (STEP 1 스캔 시 테마 내 대장주 자동 판별)"
    peer_flow = f"업종 '{prof['sector']}' 기준 최근 20일 시장대비 상대강도 {ta.get('rs_20d', 0):+.1f}%"
    theme_cycle = "중립/관찰"
    if matched_themes and st.session_state["df_themes"] is not None:
        main_t = matched_themes[0]
        t_rows = st.session_state["df_themes"][st.session_state["df_themes"]["테마"] == main_t]
        if not t_rows.empty:
            tr0 = t_rows.iloc[0]
            theme_cycle = tr0["단계"]
            is_leader = (tr0["대장주코드"] == ticker)
            leader_status = f"{'대장주' if is_leader else '대장주 아님'} (현재 테마 대장주: {tr0['대장주']}, 테마 내 상대강도 {ta.get('rs_20d', 0):+.1f}%)"
            peer_flow = f"{main_t} 테마 상승비율 {tr0['상승 종목 비율(%)']}%, 거래대금 {tr0['5일평균대비 거래대금(배)']}배 ({tr0['확산 진단']})"

    # 4단계: 외국인·기관 20거래일 수급
    if not df_flow.empty:
        f20_qty = int(df_flow["외국인순매수(주)"].tail(20).sum())
        i20_qty = int(df_flow["기관순매수(주)"].tail(20).sum())
        f20_uk = float(df_flow["외국인추정(억)"].tail(20).sum())
        i20_uk = float(df_flow["기관추정(억)"].tail(20).sum())
        sr = df_flow["외국인지분율(%)"].dropna()
        if len(sr) >= 2:
            diff_r = float(sr.iloc[-1] - sr.iloc[max(0, len(sr) - 20)])
            frgn_chg_txt = f"{'증가' if diff_r > 0 else ('감소' if diff_r < 0 else '보합')} (현재 {sr.iloc[-1]:.2f}%, 20일 {diff_r:+.2f}%p)"
        else:
            frgn_chg_txt = "확인 불가"
        # 수급 패턴 (A~F)
        ret20 = ta["ret_20d"]
        if ret20 >= 3 and f20_qty > 0 and i20_qty > 0:
            flow_pat = "A. 주가 상승 + 외국인·기관 동반 순매수"
        elif -4 <= ret20 < 3 and (f20_uk + i20_uk) > 0:
            flow_pat = "B. 주가 횡보 + 외국인·기관 순매수 (매집 관찰 구간)"
        elif ret20 >= 3 and f20_qty < 0 and i20_qty < 0:
            flow_pat = "D. 주가 상승 + 외국인·기관 순매도 (차익실현 주의)"
        elif ret20 < -3 and (f20_uk + i20_uk) < 0:
            flow_pat = "F. 주가 하락 + 외국인·기관 동반 순매도"
        elif ret20 < -3 and (f20_uk + i20_uk) > 0:
            flow_pat = "E. 주가 하락 + 외국인·기관 순매수"
        else:
            flow_pat = "혼조 / 방향성 탐색"
    else:
        f20_qty, i20_qty, f20_uk, i20_uk, frgn_chg_txt, flow_pat = 0, 0, 0.0, 0.0, "확인 불가", "수급 데이터 없음"

    # 스윙 시나리오 계산
    atr = ta["atr14"]
    target_2 = max(ta["resist_2"], round(ta["close"] + 3 * atr, -1))
    stop_line = min(ta["support_1"], round((ta["ma20"] or ta["support_1"]) - 1.5 * atr, -1))

    # 공시·뉴스 요약 텍스트
    disc_summary = ", ".join([f"{d['title']}({d['date']})" for d in disclosures[:3]]) if disclosures else "최근 3개월 내 주요 공시 확인 불가"
    news_top = news_list[0]["title"] if news_list else "최근 주요 뉴스 없음"
    neg_news = [n["title"] for n in news_list if n["category"] == "악재·위험"]

    # 이미지 3 스타일 애널리스트 리포트 HTML 렌더링
    def _fmt(v, unit="", dec=0):
        if pd.isna(v):
            return "확인 불가"
        return f"{v:,.{dec}f}{unit}"

    report_html = f"""
    <div class="report-paper">
      <div class="report-date">리포트 날짜: {ta['base_date']} &nbsp;|&nbsp; 대상 종목: <b>{stock_name} ({ticker})</b> &nbsp;|&nbsp; 출처: 네이버 금융·{disc_src}·{news_src}</div>

      <div class="report-h2">1단계. 종목 기본 정보</div>
      <ul>
        <li><b>시가총액:</b> {_fmt(mkt_cap_uk, '억원')} (기준일 {ta['base_date']})</li>
        <li><b>상장시장:</b> {prof['market']}</li>
        <li><b>업종:</b> {prof['sector']}</li>
        <li><b>최근 분기 매출액 ({q_period}):</b> {_fmt(rev_q, '억원', 1)} {f"({yoy.get('매출액')})" if yoy.get('매출액') else ''}</li>
        <li><b>영업이익:</b> {_fmt(op_q, '억원', 1)} {f"({yoy.get('영업이익')})" if yoy.get('영업이익') else ''}</li>
        <li><b>당기순이익:</b> {_fmt(ni_q, '억원', 1)} {f"({yoy.get('당기순이익')})" if yoy.get('당기순이익') else ''}</li>
        <li><b>부채비율:</b> {_fmt(debt_q, '%', 2)}</li>
        <li><b>영업이익률:</b> {_fmt(opm_q, '%', 2)}</li>
        <li><b>기업 개요:</b> {prof['summary'][:240] if prof['summary'] else (biz_rationale or '사업보고서 확인 필요')}</li>
      </ul>
      <div class="one-line"><b>한 줄 해석:</b> {fin_one_line}</div>

      <div class="report-h2">2단계. 최근 공시 및 재료 분석</div>
      <ul>
        <li><b>최근 3개월 내 주요 공시:</b> {disc_summary}</li>
        <li><b>시장에 영향을 준 최신 뉴스/재료:</b> [{news_list[0]['category'] if news_list else '-'}] {news_top}</li>
        {f"<li><b>리스크/악재 키워드 탐지:</b> {', '.join(neg_news[:2])}</li>" if neg_news else "<li><b>특이 악재 키워드:</b> 최근 뉴스에서 유상증자·CB 등 희석/악재 키워드 미탐지</li>"}
      </ul>

      <div class="report-h2">3단계. 엮인 테마 및 동종업계 흐름</div>
      <ul>
        <li><b>주요 테마:</b> {theme_display}</li>
        <li><b>대장주 여부:</b> {leader_status}</li>
        <li><b>동종업계 흐름:</b> {peer_flow}</li>
      </ul>
      <div class="one-line"><b>한 줄 해석:</b> 테마 사이클상 현재 위치는 <b>'{theme_cycle}'</b>이며, {biz_rationale if biz_rationale else '실제 매출 기여도와 분기 실적 개선 여부를 함께 점검해야 합니다.'}</div>

      <div class="report-h2">4단계. 외국인·기관 수급</div>
      <ul>
        <li><b>최근 20거래일간 외국인 순매수 추이:</b> {f20_qty:+,}주 (추정 {f20_uk:+,.1f}억원)</li>
        <li><b>최근 20거래일간 기관 순매수 추이:</b> {i20_qty:+,}주 (추정 {i20_uk:+,.1f}억원)</li>
        <li><b>외국인 지분율 변화:</b> {frgn_chg_txt}</li>
        <li><b>수급 패턴 판정:</b> <b>{flow_pat}</b></li>
      </ul>

      <div class="report-h2">5단계. 주가 위치 · 기술적 분석 및 스윙 구간 (2주~3개월)</div>
      <ul>
        <li><b>현재가:</b> {ta['close']:,.0f}원 (기준일 {ta['base_date']})</li>
        <li><b>최근 52주 최고가 / 최저가:</b> {ta['high_52w']:,.0f}원 / {ta['low_52w']:,.0f}원</li>
        <li><b>이동평균선 / 크로스:</b> {ta['ma_align']} | {ta['gc_status']} | RSI(14): {ta['rsi14']}</li>
        <li><b>스윙 구간 진단:</b> <b>{ta['swing_stage']}</b> (초기 상승 패턴 {ta['matched_early']}/5 충족, 20일 내 매집봉 {ta['accum_candles_20d']}회)</li>
        <li><b>주요 지지선 / 저항선:</b> 지지 {ta['support_1']:,.0f}원(1차) · {ta['support_2']:,.0f}원(2차) / 저항 {ta['resist_1']:,.0f}원(1차) · {ta['resist_2']:,.0f}원(2차)</li>
        <li><b>긍정 시나리오:</b> {ta['resist_1']:,.0f}원 거래량 돌파 안착 시 → 2차 목표 {target_2:,.0f}원 (14일 ATR 3배 기준)</li>
        <li><b>부정 시나리오:</b> {stop_line:,.0f}원 종가 이탈 및 수급 약화 시 → {ta['support_2']:,.0f}원 하방 점검</li>
      </ul>
      <div class="warn-box">※ 본 리포트는 관측된 공개 시장 데이터를 자동 집계한 분석 결과이며, 매수·매도 추천이나 투자 권유가 아닙니다.</div>
    </div>
    """
    st.markdown(report_html, unsafe_allow_html=True)

    # 리포트 다운로드 버튼 (인쇄/PDF 저장용 완성 HTML)
    full_download_html = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"/>
    <title>{stock_name}({ticker}) 심층 리포트</title>
    <style>body{{font-family:'Malgun Gothic',sans-serif;max-width:860px;margin:20px auto;padding:0 16px;color:#1e293b;line-height:1.7}}
    .report-h2{{font-size:17px;font-weight:800;border-bottom:2px solid #cbd5e1;padding-bottom:6px;margin-top:22px}}
    .one-line{{background:#f8fafc;border-left:3px solid #146c43;padding:8px 12px;margin-top:6px}}
    .warn-box{{background:#fef2f2;border-left:3px solid #dc2626;padding:8px 12px;margin-top:12px}}
    @media print{{.no-print{{display:none}}}}</style></head><body>
    <div class="no-print" style="text-align:right"><button onclick="window.print()" style="padding:8px 14px;background:#0f172a;color:#fff;border:none;border-radius:6px;cursor:pointer">PDF로 인쇄/저장</button></div>
    {report_html}</body></html>"""

    st.download_button(
        "리포트 HTML 다운로드 (열어서 PDF 인쇄 가능)",
        data=full_download_html.encode("utf-8"),
        file_name=f"report_{ticker}_{stock_name}_{ta['base_date']}.html",
        mime="text/html",
        type="primary",
    )

    # 하단 상세 탭 (차트 · 수급 그래프 · 원문 뉴스/공시 링크 · 재무제표)
    d_tabs = st.tabs(["일봉 차트 & 이평선", "외국인·기관 수급 차트", "공시·뉴스 원문 링크", "연간·분기 재무제표"])
    with d_tabs[0]:
        pdf = df_ta.tail(140)
        fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.05, row_heights=[0.55, 0.2, 0.25])
        fig.add_trace(go.Candlestick(x=pdf.index, open=pdf["시가"], high=pdf["고가"], low=pdf["저가"], close=pdf["종가"], name="주가"), row=1, col=1)
        for mc, hx in [("MA20", "#f59e0b"), ("MA50", "#10b981"), ("MA200", "#ef4444")]:
            fig.add_trace(go.Scatter(x=pdf.index, y=pdf[mc], name=mc, line=dict(width=1.5, color=hx)), row=1, col=1)
        fig.add_hline(y=ta["support_1"], line_dash="dot", line_color="blue", annotation_text="1차 지지", row=1, col=1)
        fig.add_hline(y=ta["resist_1"], line_dash="dot", line_color="red", annotation_text="1차 저항", row=1, col=1)
        fig.add_trace(go.Bar(x=pdf.index, y=pdf["거래량"], name="거래량", marker_color="#64748b"), row=2, col=1)
        fig.add_trace(go.Scatter(x=pdf.index, y=pdf["RSI14"], name="RSI(14)", line=dict(color="#8b5cf6")), row=3, col=1)
        fig.update_layout(height=620, xaxis_rangeslider_visible=False)
        st.plotly_chart(fig, use_container_width=True)
        for lbl, ok, det in ta["early_checks"]:
            st.write(f"{'✅' if ok else '⬜'} **{lbl}** — {det}")

    with d_tabs[1]:
        if not df_flow.empty:
            s20 = df_flow.tail(20)
            fig_f = go.Figure()
            fig_f.add_bar(x=s20.index, y=s20["외국인순매수(주)"], name="외국인(주)")
            fig_f.add_bar(x=s20.index, y=s20["기관순매수(주)"], name="기관(주)")
            fig_f.update_layout(barmode="group", title="최근 20거래일 외국인·기관 일별 순매수(주)")
            st.plotly_chart(fig_f, use_container_width=True)
            st.dataframe(s20.sort_index(ascending=False), use_container_width=True)
        else:
            st.warning("수급 데이터가 없습니다.")

    with d_tabs[2]:
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"#### 최근 3개월 공시 ({disc_src})")
            for d in disclosures:
                st.markdown(f"- [{d['title']}]({d['link']}) ({d['date']} | {d['source']})")
            if not disclosures:
                st.info("최근 3개월 공시가 없습니다.")
        with c2:
            st.markdown(f"#### 최신 뉴스 ({news_src})")
            for n in news_list:
                st.markdown(f"- `[{n['category']}]` [{n['title']}]({n['link']}) ({n['source']} | {n['date']})")

    with d_tabs[3]:
        if not prof["quarter_df"].empty:
            st.markdown("#### 최근 분기 실적 (단위: 억원, %)")
            st.dataframe(prof["quarter_df"], use_container_width=True)
        if not prof["annual_df"].empty:
            st.markdown("#### 최근 연간 실적 (단위: 억원, %)")
            st.dataframe(prof["annual_df"], use_container_width=True)


# ==============================================================================
# TAB 4: ◆ 세력 흔적 스캔 · 매집 각인 (이미지 2 세 번째 탭 구현)
# ==============================================================================
elif st.session_state["active_tab"] == "◆ 세력 흔적 스캔 · 매집 각인":
    st.markdown('<div class="navy-bar">◆ 세력 흔적 스캔 · 매집 각인 (박스권 횡보 + 거래량 급증 + 외인·기관 유입)</div>', unsafe_allow_html=True)
    st.caption("※ 통계적으로 '아직 크게 오르지 않은 박스권 구간에서 거래량(매집봉)과 외인·기관 수급이 포착된 종목'을 추출합니다. 세력의 의도를 단정하는 지표가 아닌 1차 스크리닝 보조 도구입니다.")

    with st.container(border=True):
        a1, a2, a3, a4 = st.columns(4)
        ac_cap = a1.slider("시총 하한 (억 원)", 300, 10000, 1000, 100, key="ac_cap")
        ac_vol = a2.slider("거래량 배수 하한 (x)", 1.2, 5.0, 2.0, 0.2, key="ac_vol")
        ac_ret = a3.slider("5일 상승률 상한 (%)", 0.0, 25.0, 10.0, 1.0, key="ac_ret")
        ac_cnt = a4.slider("스캔 대상 (거래대금 상위)", 50, 200, 100, 25, key="ac_cnt")
        run_ac = st.button("◆ 세력 흔적 · 매집 각인 스캔 시작", type="primary", use_container_width=True)

    if run_ac:
        with st.spinner("거래대금 상위 종목의 박스권·매집봉·200일선 수렴·20일 외인/기관 수급 분석 중 (약 10~15초)..."):
            if st.session_state["df_u"] is None:
                df_u, meta = fetch_market_universe(max_stocks=1500)
                st.session_state["df_u"], st.session_state["meta"] = df_u, meta
            st.session_state["df_accum"] = run_accumulation_scanner(st.session_state["df_u"], ac_cap, ac_vol, ac_ret, ac_cnt)

    if st.session_state["df_accum"] is not None:
        df_ac = st.session_state["df_accum"]
        if df_ac.empty:
            st.warning("현재 조건에 부합하는 매집 패턴 후보가 없습니다. 시총 하한이나 5일 상승률 상한을 완화해 보세요.")
        else:
            st.success(f"총 **{len(df_ac)}개** 종목에서 횡보·매집봉·수급 흔적이 포착되었습니다.")
            st.dataframe(df_ac, use_container_width=True, hide_index=True)

            opts_a = [f"{r['종목명']} ({r['종목코드']}) - 매집점수 {r['매집각인 점수']}점" for _, r in df_ac.iterrows()]
            p1, p2 = st.columns([3, 1])
            picked_a = df_ac.iloc[opts_a.index(p1.selectbox("STEP 3 리포트로 바로 분석할 종목 선택", opts_a))]
            if p2.button("선택 종목 심층 리포트 보기", type="primary", use_container_width=True):
                st.session_state["selected_ticker"] = picked_a["종목코드"]
                st.session_state["active_tab"] = "STEP 3 · 심층 리포트"
                st.rerun()
