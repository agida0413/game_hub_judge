"""
재판장 배정 — 재판마다 명단(makgan_contract/seeds/judges.json)에서 한 명을 무작위로

  traits          플레이어에게 보이는 성향 (공략 포인트)
  likes · dislikes 판정에만 쓰는 숨은 선호 — 화면에 내보내지 않는다. 반영 폭은 작게 (설득력 ±5 안쪽)
  speech          재판장 대사 · 판결문의 말투
"""
import random
from functools import lru_cache
from typing import Optional

from makgan_contract.seeds import judge_public, load_judges

LIKE_BONUS, LIKE_MAX = 2, 4       # 규칙 판사(LLM 없음)일 때만 — LLM 은 프롬프트로 같은 폭 안에서 판단
DISLIKE_PENALTY, DISLIKE_MAX = 3, 6


@lru_cache(maxsize=1)
def roster() -> tuple:
    return tuple(load_judges())


def assign() -> Optional[str]:
    judges = roster()
    return random.choice(judges)["id"] if judges else None


def get(judge_id: Optional[str]) -> Optional[dict]:
    return next((j for j in roster() if j["id"] == judge_id), None)


def title_for(title: str, civil: bool = False) -> str:
    """민사 사건(손해배상 등)이면 '형사부 부장판사' → '민사부 부장판사' — 명단의 직함이 모두 형사부라 민사 법정에서 어긋났다"""
    return (title or "").replace("형사", "민사") if civil else (title or "")


def public(judge_id: Optional[str], civil: bool = False) -> Optional[dict]:
    j = get(judge_id)
    if not j:
        return None
    out = judge_public(j)
    if civil and out.get("title"):
        out = {**out, "title": title_for(out["title"], True)}
    return out


def voice(judge_id: Optional[str], civil: bool = False) -> str:
    """재판장 대사 · 판결문용 — 이 재판장의 말투로"""
    j = get(judge_id)
    if not j:
        return ""
    return (f"\n\n[이 재판의 재판장] {j['name']} {title_for(j['title'], civil)}. 말투: {j['speech']}\n"
            "모든 대사를 이 재판장의 말투로 하세요. 성향은 말투에만 묻어나게 하고, 점수나 가산점 얘기는 하지 마세요.")


def taste(judge_id: Optional[str]) -> str:
    """변론 평가용 — 숨은 선호. 작게만 반영"""
    j = get(judge_id)
    if not j:
        return ""
    return (f"\n\n[재판장의 성향 — 플레이어에게 절대 드러내지 마세요] {j['name']}: {' / '.join(j['traits'])}\n"
            f"반기는 표현·태도: {', '.join(j['likes'])}\n거슬리는 표현·태도: {', '.join(j['dislikes'])}\n"
            "성향에 맞는 변론이면 persuasion 을 최대 +5, 거슬리면 최대 −5 범위에서만 조정하세요. "
            "성향 때문에 logic · evidence 점수를 바꾸지 마세요 (내용이 약하면 말씨가 좋아도 낮게). comment 는 이 재판장의 말투로.")


def nudge(judge_id: Optional[str], argument: str) -> int:
    """규칙 판사용 설득력 가감 (LLM 이 없을 때)"""
    j = get(judge_id)
    if not j:
        return 0
    up = min(LIKE_MAX, LIKE_BONUS * sum(1 for w in j["likes"] if w in argument))
    down = min(DISLIKE_MAX, DISLIKE_PENALTY * sum(1 for w in j["dislikes"] if w in argument))
    return up - down
