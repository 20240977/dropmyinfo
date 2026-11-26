"""임베딩 모델 평가 하네스 (Phase 20 D3, D-IMP-08).

embedding 컨테이너 안에서 실행한다 (인터넷 없이 마운트된 모델만 사용):
  docker compose exec -T embedding python /app/eval_models.py /models/multilingual-e5-base [/models/bge-m3 ...]

측정:
- 검색 품질: 의미로만 연결되는(단어가 거의 겹치지 않는) 한국어 질의 20개 → 정답 문단 순위 (Recall@1, Recall@5, MRR)
- 속도: 약 500자 청크 256개를 배치 32로 임베딩한 초당 청크 수 (NFR-COMP-003 목표: 초당 20청크 이상)
- 메모리: 프로세스 최대 RSS
"""

from __future__ import annotations

import json
import resource
import sys
import time
from pathlib import Path

PASSAGES = [
    "소켓을 열고 bind와 listen을 호출한 뒤 accept로 클라이언트 연결을 받아 요청마다 스레드를 만든다.",
    "중간고사는 11월 둘째 주 화요일 오전 10시에 공학관 301호에서 치르며 계산기는 허용되지 않는다.",
    "회의 결과 다음 스프린트에서는 로그인 화면 개선과 결제 오류 수정을 우선하기로 했다.",
    "이번 달 카드 사용액은 식비 42만원, 교통비 8만원, 통신비 6만원으로 지난달보다 15% 늘었다.",
    "감기 기운이 있으면 따뜻한 물을 자주 마시고 충분히 자며, 열이 사흘 넘게 계속되면 병원에 간다.",
    "제주도 여행 일정: 첫날 성산일출봉, 둘째 날 우도 자전거, 셋째 날 한라산 영실 코스.",
    "보라색 화장품 브랜드는 20대 여성을 겨냥해 SNS 체험단과 한정판 패키지로 인지도를 높였다.",
    "데이터베이스 인덱스는 조회를 빠르게 하지만 쓰기 때마다 갱신 비용이 들어 무분별하게 만들면 안 된다.",
    "전세 계약 전에는 등기부등본으로 근저당을 확인하고 확정일자를 받아 보증금을 보호해야 한다.",
    "팀 프로젝트 아이디어로 캠퍼스 분실물을 사진으로 등록하고 위치로 찾는 앱을 제안했다.",
    "고양이가 사료를 잘 먹지 않을 때는 습식 사료를 섞어 주거나 그릇 위치를 조용한 곳으로 옮겨 본다.",
    "운영체제의 교착 상태는 상호 배제, 점유 대기, 비선점, 순환 대기 네 조건이 모두 성립할 때 생긴다.",
    "분기 매출은 전년 대비 12% 증가했으나 원자재 가격 상승으로 영업이익률은 2%p 하락했다.",
    "자기소개서에는 지원 동기, 직무 관련 경험, 입사 후 목표를 구체적인 사례와 함께 적는다.",
    "아침 루틴: 6시 기상, 스트레칭 10분, 물 한 잔, 오늘 할 일 세 가지 적기.",
    "이 레시피는 양파를 갈색이 될 때까지 30분 볶아 단맛을 낸 뒤 육수를 부어 수프를 만든다.",
    "TCP는 3-way handshake로 연결을 맺고 순서 번호와 확인 응답으로 신뢰성 있는 전송을 보장한다.",
    "장학금 신청 서류는 성적증명서, 가족관계증명서, 소득분위 확인서이며 마감은 3월 15일이다.",
    "새 노트북은 램 16GB, SSD 512GB, 무게 1.2kg으로 휴대성과 성능을 함께 고려해 골랐다.",
    "기후 변화로 여름 폭염 일수가 늘면서 도시 열섬 현상을 줄이는 녹지 확충이 중요해졌다.",
]
QUERIES = [
    "서버가 여러 접속을 동시에 처리하는 방법",
    "시험 언제 어디서 봐?",
    "다음 개발 주기 우선순위 결정",
    "지난달보다 지출이 얼마나 늘었나",
    "몸살 났을 때 대처법",
    "섬 관광 계획",
    "젊은 여성 대상 마케팅 사례",
    "검색 속도를 높이는 구조의 단점",
    "집 빌릴 때 보증금 지키는 법",
    "학교에서 잃어버린 물건 찾기 서비스 기획",
    "반려동물이 밥을 안 먹어요",
    "프로세스가 서로 자원을 기다리며 멈추는 조건",
    "실적은 좋아졌는데 수익성은 나빠진 이유",
    "입사 지원서 작성 요령",
    "하루를 시작하는 습관",
    "캐러멜라이즈한 채소로 만드는 국물 요리",
    "신뢰성 있는 전송 계층 프로토콜 연결 과정",
    "등록금 지원 제출 서류와 기한",
    "가벼운 업무용 컴퓨터 사양",
    "도심 온도 상승 대책",
]


def evaluate(model_dir: str) -> dict[str, object]:
    from sentence_transformers import SentenceTransformer

    t0 = time.perf_counter()
    model = SentenceTransformer(model_dir, device="cpu", local_files_only=True)
    load_s = time.perf_counter() - t0
    passage_prefix, query_prefix = ("passage: ", "query: ") if "e5" in model_dir else ("", "")
    p = model.encode([passage_prefix + x for x in PASSAGES], normalize_embeddings=True)
    q = model.encode([query_prefix + x for x in QUERIES], normalize_embeddings=True)
    sims = q @ p.T
    ranks = [int((sims[i] > sims[i, i]).sum()) + 1 for i in range(len(QUERIES))]
    recall1 = sum(r == 1 for r in ranks) / len(ranks)
    recall5 = sum(r <= 5 for r in ranks) / len(ranks)
    mrr = sum(1 / r for r in ranks) / len(ranks)

    chunk = ("네트워크 프로그래밍 과제 보고서의 한 문단입니다. 소켓 서버와 클라이언트의 동작을 설명한다. " * 12)[:500]
    chunks = [f"passage: {i} {chunk}" for i in range(256)]
    model.encode(chunks[:32], batch_size=32)  # 워밍업
    t1 = time.perf_counter()
    model.encode(chunks, batch_size=32, normalize_embeddings=True)
    per_sec = len(chunks) / (time.perf_counter() - t1)
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    return {
        "model": Path(model_dir).name,
        "dim": int(p.shape[1]),
        "recall@1": round(recall1, 3),
        "recall@5": round(recall5, 3),
        "mrr": round(mrr, 3),
        "chunks_per_sec": round(per_sec, 1),
        "load_seconds": round(load_s, 1),
        "max_rss_mb": round(rss_mb),
        "ranks": ranks,
    }


if __name__ == "__main__":
    for d in sys.argv[1:] or ["/models/multilingual-e5-base"]:
        print(json.dumps(evaluate(d), ensure_ascii=False))
