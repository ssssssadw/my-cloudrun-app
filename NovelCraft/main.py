import datetime
import json
import os
import re
import time
from typing import Any, Dict, List, Optional

import requests
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

# ============================================================================
# NovelCraft — 1인용 웹소설 창작·노벨피아 투고 보조 백엔드 (FastAPI)
# - Node.js 의존성 없음 (순수 Python 3.11)
# - Supabase(PostgreSQL) 연동 + 인메모리 자동 폴백
# - Gemini AI 서버 측 환경 변수(GEMINI_API_KEY) 연동 + 비용 최적화 컨텍스트 선별
# - AI 챗봇 가드레일 + /admin 이메일 기반 서버 측 403 접근 제어
# ============================================================================

app = FastAPI(
    title="NovelCraft — Editorial Studio API",
    description="1인용 웹소설 창작·설정 위키·타임라인·Gemini AI 검증 및 노벨피아 투고 보조 API",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 서버 전용 환경 변수 (클라이언트 절대 노출 금지)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip()
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "rkdfhr1217@gmail.com").strip().lower()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", os.getenv("SUPABASE_ANON_KEY", "")).strip()

GUARDRAIL_REFUSAL = "죄송합니다. 포트폴리오(작품)와 관련된 질문에만 답변할 수 있습니다."


# ============================================================================
# Pydantic Models
# ============================================================================
class NovelCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    genre: str = "판타지"
    synopsis: str = ""


class NovelUpdate(BaseModel):
    title: Optional[str] = None
    genre: Optional[str] = None
    synopsis: Optional[str] = None


class SubchapterCreate(BaseModel):
    novel_id: int = 1
    title: str = Field(min_length=1, max_length=200)
    sort_order: int = 0


class SubchapterUpdate(BaseModel):
    title: Optional[str] = None
    sort_order: Optional[int] = None


class EpisodeCreate(BaseModel):
    novel_id: int = 1
    subchapter_id: Optional[int] = None
    episode_no: int = Field(default=1, ge=1)
    title: str = Field(min_length=1, max_length=200)
    content: str = ""
    summary: str = ""
    status: str = "draft"


class EpisodeUpdate(BaseModel):
    subchapter_id: Optional[int] = None
    title: Optional[str] = None
    content: Optional[str] = None
    summary: Optional[str] = None
    status: Optional[str] = None


class EntityCreate(BaseModel):
    novel_id: int = 1
    category: str = Field(pattern="^(세계관|인물|세력|상태창/스킬|지명)$")
    name: str = Field(min_length=1, max_length=120)
    subtitle: str = ""
    description: str = ""
    attributes: Dict[str, Any] = Field(default_factory=dict)


class EntityUpdate(BaseModel):
    category: Optional[str] = None
    name: Optional[str] = None
    subtitle: Optional[str] = None
    description: Optional[str] = None
    attributes: Optional[Dict[str, Any]] = None


class RelationCreate(BaseModel):
    novel_id: int = 1
    source_entity_id: int
    target_entity_id: int
    relation_type: str
    description: str = ""


class TimelineCreate(BaseModel):
    novel_id: int = 1
    episode_ref: str = ""
    era_label: str = ""
    title: str = Field(min_length=1)
    description: str = ""
    sort_order: int = 0


class TimelineUpdate(BaseModel):
    episode_ref: Optional[str] = None
    era_label: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None


class EpisodeLogCreate(BaseModel):
    novel_id: int = 1
    subchapter_id: int
    episode_label: str = Field(default="", max_length=120)
    log_date: str = ""
    content: str = Field(min_length=1)


class EpisodeLogUpdate(BaseModel):
    episode_label: Optional[str] = None
    log_date: Optional[str] = None
    content: Optional[str] = None


class ContextMatchRequest(BaseModel):
    novel_id: int = 1
    content: str = ""


class AISuggestRequest(BaseModel):
    novel_id: int = 1
    episode_id: Optional[int] = None
    title: str = ""
    content: str = ""
    user_email: str = ""


class AIConsistencyRequest(BaseModel):
    novel_id: int = 1
    episode_id: Optional[int] = None
    content: str = ""
    user_email: str = ""


class AIChatRequest(BaseModel):
    novel_id: int = 1
    message: str = Field(min_length=1)
    current_content: str = ""
    user_email: str = ""


# ============================================================================
# Data Repository (Supabase PostgREST 우선 -> 미설정 시 인메모리 폴백)
# ============================================================================
def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def calc_char_counts(text: str) -> Dict[str, int]:
    with_spaces = len(text or "")
    no_spaces = len(re.sub(r"\s+", "", text or ""))
    return {"with_spaces": with_spaces, "no_spaces": no_spaces}


class Store:
    def __init__(self) -> None:
        self.use_supabase = bool(SUPABASE_URL and SUPABASE_KEY)
        self._init_memory_seed()

    def _sb_headers(self) -> Dict[str, str]:
        return {
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def _sb_request(self, method: str, table: str, params: Optional[Dict[str, Any]] = None, payload: Any = None):
        if not self.use_supabase:
            return None
        try:
            url = f"{SUPABASE_URL}/rest/v1/{table}"
            res = requests.request(
                method,
                url,
                headers=self._sb_headers(),
                params=params,
                json=payload,
                timeout=8,
            )
            if res.status_code in (200, 201, 204):
                return res.json() if res.text else []
        except Exception:
            pass
        return None

    def _init_memory_seed(self) -> None:
        ts = now_iso()
        self.novels: List[Dict[str, Any]] = [
            {
                "id": 1,
                "title": "북부 변경의 냉기 마검사",
                "genre": "판타지 / 아카데미",
                "synopsis": "북부 변경 백작가의 서자 강시우가 냉기 속성의 마검술을 각성해 아르카나 마탑의 음모에 맞서는 이야기.",
                "author_email": ADMIN_EMAIL,
                "created_at": ts,
                "updated_at": ts,
            }
        ]
        ep34_content = (
            "차가운 석조 복도 끝에서 푸른 마력광이 새어 나왔다.\n\n"
            "강시우는 허리춤의 검자루를 천천히 쥐었다. 4서클 마검사로서 단련해 온 냉기 마나가 손끝을 따라 검신으로 스며들었다.\n\n"
            "\"여기가 아르카나 마탑의 지하 서고인가.\"\n\n"
            "그의 뒤를 따르던 이서연이 랜턴을 들어 올리며 낮게 속삭였다. "
            "\"카르밀라 마탑주님과의 계약 기한은 오늘 자정까지예요. 만년빙결검의 봉인을 깨기 전에 제국 황실 기사단의 감시망부터 피해야 해요.\"\n\n"
            "강시우는 고개를 끄덕이며 숨을 고른 뒤, 균열이 선명하게 그어진 서고의 철문을 밀어 열었다."
        )
        c34 = calc_char_counts(ep34_content)
        self.subchapters: List[Dict[str, Any]] = [
            {
                "id": 1,
                "novel_id": 1,
                "title": "1부. 북부 변경의 각성",
                "sort_order": 1,
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 2,
                "novel_id": 1,
                "title": "2부. 아르카나 마탑의 음모",
                "sort_order": 2,
                "created_at": ts,
                "updated_at": ts,
            },
        ]
        self.episodes: List[Dict[str, Any]] = [
            {
                "id": 1,
                "novel_id": 1,
                "subchapter_id": 1,
                "episode_no": 32,
                "title": "32화. 빙결의 서약",
                "content": "북부 변경의 설원 위에서 강시우는 자신의 한계를 넘어서며 만년빙결검의 첫 번째 공명을 이끌어냈다.",
                "summary": "강시우가 설원에서 만년빙결검의 냉기 공명에 성공하고 아카데미로 복귀한다.",
                "char_count_with_spaces": 5120,
                "char_count_no_spaces": 4180,
                "status": "published",
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 2,
                "novel_id": 1,
                "subchapter_id": 2,
                "episode_no": 33,
                "title": "33화. 지하 서고의 그림자",
                "content": "카르밀라 마탑주와의 비밀 계약 이후, 강시우와 이서연은 아르카나 마탑 지하 서고의 열쇠를 손에 넣었다.",
                "summary": "카르밀라 마탑주와 비밀 계약을 맺고 아르카나 마탑 지하 서고 잠입을 준비한다.",
                "char_count_with_spaces": 4890,
                "char_count_no_spaces": 3995,
                "status": "completed",
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 3,
                "novel_id": 1,
                "subchapter_id": 2,
                "episode_no": 34,
                "title": "34화. 북부 마탑의 균열",
                "content": ep34_content,
                "summary": "강시우와 이서연이 제국 황실 기사단의 감시를 피해 아르카나 마탑 지하 서고에 진입한다.",
                "char_count_with_spaces": c34["with_spaces"],
                "char_count_no_spaces": c34["no_spaces"],
                "status": "draft",
                "created_at": ts,
                "updated_at": ts,
            },
        ]
        self.entities: List[Dict[str, Any]] = [
            {
                "id": 1,
                "novel_id": 1,
                "category": "인물",
                "name": "강시우",
                "subtitle": "주인공 · 4서클 마검사",
                "description": "북부 변경 백작가의 서자. 12화에서 냉기 속성의 마검술을 각성한다. 현재 최고 경지는 4서클이며 화염 속성 마법은 사용할 수 없다.",
                "attributes": {"circle": 4, "element": "냉기", "forbidden_element": "화염"},
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 2,
                "novel_id": 1,
                "category": "인물",
                "name": "이서연",
                "subtitle": "조력자 · 아카데미 수석 기록관",
                "description": "아르카나 마탑의 고문서를 해독할 수 있는 유일한 기록관. 강시우의 비밀 조력자.",
                "attributes": {"role": "기록관"},
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 3,
                "novel_id": 1,
                "category": "인물",
                "name": "카르밀라",
                "subtitle": "아르카나 마탑주 · 7서클 대마법사",
                "description": "제국 최고 마법 연구 기관인 아르카나 마탑의 수장. 33화에서 강시우와 비밀 계약을 체결한다.",
                "attributes": {"circle": 7},
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 4,
                "novel_id": 1,
                "category": "상태창/스킬",
                "name": "만년빙결검",
                "subtitle": "S급 고유기 · 마나 소모 40%",
                "description": "마나 소모 40%. 반경 15m 내 적의 이동 속도를 70% 감소시키며, 연속 2회 이상 사용 시 마나 탈진 페널티가 발생한다.",
                "attributes": {"grade": "S", "mana_cost_pct": 40, "range_m": 15},
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 5,
                "novel_id": 1,
                "category": "세력",
                "name": "제국 황실 기사단",
                "subtitle": "제국 수도 치안·감찰 세력",
                "description": "황실 직속 정예 기사단. 마탑 지하 서고의 고대 유물 유출을 극도로 경계하며 감시망을 운영한다.",
                "attributes": {"alignment": "경계/대립"},
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 6,
                "novel_id": 1,
                "category": "지명",
                "name": "제국 수도",
                "subtitle": "수도/중추 구역",
                "description": "[이동 시간과 비용] 마차 기준 인접 국경까지 3일, 마도열차 반나절.\n[병목 지점] 4대 성문 검문소 및 귀족 통행증 필수.\n[환경 페널티] 마력 감지 결계가 상시 작동해 은신 마법 효율 감소.\n[정보 전파 속도] 황실 신문 및 마도통신망으로 반나절 내 전역 확산.",
                "attributes": {"pin_type": "수도/중추 구역", "connected_from": "", "route_label": ""},
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 7,
                "novel_id": 1,
                "category": "지명",
                "name": "아르카나 마탑",
                "subtitle": "특수 구역(던전·아카데미·폐허)",
                "description": "[이동 시간과 비용] 제국 수도 중앙구에서 도보 20분.\n[병목 지점] 1층 마력 인증 게이트 및 지하 3층 봉인 철문.\n[환경 페널티] 고농도 마나로 인해 3서클 이하 술자는 마력 역류 위험.\n[정보 전파 속도] 내부 결계 차단으로 외부 마도통신 불가.",
                "attributes": {"pin_type": "특수 구역(던전·아카데미·폐허)", "connected_from": "제국 수도", "route_label": "수도 중앙대로: 검문 엄격"},
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 8,
                "novel_id": 1,
                "category": "지명",
                "name": "북부 국경 요새",
                "subtitle": "경계/국경 지대",
                "description": "[이동 시간과 비용] 제국 수도에서 정규 도로로 3일, 산악 우회로 5일.\n[병목 지점] 흑철 관문과 빙하 협곡 외길.\n[환경 페널티] 혹한 기후로 화염 속성 마나 소모 1.5배 증가.\n[정보 전파 속도] 전령 기마 기준 2일, 눈보라 시 통신 두절.",
                "attributes": {"pin_type": "경계/국경 지대", "connected_from": "제국 수도", "route_label": "정규 도로: 빠르지만 검문 엄격"},
                "created_at": ts,
                "updated_at": ts,
            },
            {
                "id": 9,
                "novel_id": 1,
                "category": "지명",
                "name": "자유항",
                "subtitle": "물류 허브(항구·교차로·역참)",
                "description": "[이동 시간과 비용] 산맥 고개 우회로 4일, 밀수선 이용 시 야간 1일.\n[병목 지점] 남부 부두 세관 및 길드 검역소.\n[환경 페널티] 해무가 잦아 원거리 저격·시야 확보 불리.\n[정보 전파 속도] 상단 소문은 빠르나 진위 혼재.",
                "attributes": {"pin_type": "물류 허브(항구·교차로·역참)", "connected_from": "제국 수도", "route_label": "산맥 고개: 험하지만 감시 사각"},
                "created_at": ts,
                "updated_at": ts,
            },
        ]
        self.relations: List[Dict[str, Any]] = [
            {"id": 1, "novel_id": 1, "source_entity_id": 1, "target_entity_id": 2, "relation_type": "신뢰/조력", "description": "고문서 해독 및 지하 서고 동행 파트너", "created_at": ts},
            {"id": 2, "novel_id": 1, "source_entity_id": 1, "target_entity_id": 3, "relation_type": "비밀 계약", "description": "33화 자정 기한부 봉인 해제 계약", "created_at": ts},
            {"id": 3, "novel_id": 1, "source_entity_id": 1, "target_entity_id": 5, "relation_type": "감시/대립", "description": "서고 잠입 발각 시 즉시 체포 대상", "created_at": ts},
        ]
        self.timeline_events: List[Dict[str, Any]] = [
            {"id": 1, "novel_id": 1, "episode_ref": "12화", "era_label": "제국력 412년 겨울", "title": "북부 변경의 각성과 아카데미 입학", "description": "강시우가 북부 변경 백작가에서 냉기 마검술을 각성하고 제국 아카데미에 입학.", "sort_order": 1, "created_at": ts},
            {"id": 2, "novel_id": 1, "episode_ref": "33화", "era_label": "제국력 413년 봄", "title": "카르밀라 마탑주와의 비밀 계약", "description": "강시우가 카르밀라 마탑주로부터 지하 서고 열쇠를 건네받으며 자정까지 기한부 계약 체결.", "sort_order": 2, "created_at": ts},
            {"id": 3, "novel_id": 1, "episode_ref": "34화", "era_label": "제국력 413년 봄 (현재)", "title": "북부 아르카나 마탑 결계 균열 사건", "description": "강시우와 이서연이 황실 기사단의 감시를 피해 마탑 지하 서고의 균열에 도달.", "sort_order": 3, "created_at": ts},
        ]
        self.episode_logs: List[Dict[str, Any]] = [
            {
                "id": 1,
                "novel_id": 1,
                "subchapter_id": 2,
                "episode_label": "33화",
                "log_date": "2026-12-22",
                "content": "[사건 요약] 카르밀라 마탑주와 자정 기한부 비밀 계약을 체결하고 지하 서고 열쇠 확보.\n[바뀐 관계] 강시우 ↔ 카르밀라: 경계 → 임시 비밀 계약 관계\n[남은 떡밥] 마탑 지하 3층 봉인진의 진짜 주인, 황실 기사단의 내통자 여부",
                "created_at": ts,
                "updated_at": ts,
            }
        ]
        self.ai_logs: List[Dict[str, Any]] = [
            {
                "id": 1,
                "novel_id": 1,
                "action_type": "consistency_check",
                "prompt_preview": "34화 초안 설정 충돌 검증 요청",
                "response_preview": "설정 충돌 0건 확인 (4서클 냉기 마검사 설정 일치)",
                "guardrail_triggered": False,
                "context_entity_count": 5,
                "latency_ms": 142.5,
                "user_email": ADMIN_EMAIL,
                "created_at": ts,
            },
            {
                "id": 2,
                "novel_id": 1,
                "action_type": "chat",
                "prompt_preview": "오늘 서울 날씨 알려줘",
                "response_preview": GUARDRAIL_REFUSAL,
                "guardrail_triggered": True,
                "context_entity_count": 0,
                "latency_ms": 1.2,
                "user_email": "guest@example.com",
                "created_at": ts,
            },
        ]

    # --- Novels ---
    def list_novels(self) -> List[Dict[str, Any]]:
        sb = self._sb_request("GET", "novels", params={"order": "id.asc"})
        if sb is not None and len(sb) > 0:
            return sb
        return sorted(self.novels, key=lambda x: x["id"])

    def create_novel(self, data: NovelCreate) -> Dict[str, Any]:
        payload = {
            "title": data.title,
            "genre": data.genre,
            "synopsis": data.synopsis,
            "author_email": ADMIN_EMAIL,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        sb = self._sb_request("POST", "novels", payload=payload)
        if sb:
            return sb[0]
        new_id = max((n["id"] for n in self.novels), default=0) + 1
        item = {"id": new_id, **payload}
        self.novels.append(item)
        return item

    def update_novel(self, novel_id: int, data: NovelUpdate) -> Optional[Dict[str, Any]]:
        patch = {k: v for k, v in data.model_dump().items() if v is not None}
        patch["updated_at"] = now_iso()
        sb = self._sb_request("PATCH", "novels", params={"id": f"eq.{novel_id}"}, payload=patch)
        if sb:
            return sb[0]
        for nv in self.novels:
            if nv["id"] == novel_id:
                nv.update(patch)
                return nv
        return None

    def delete_novel(self, novel_id: int) -> bool:
        sb = self._sb_request("DELETE", "novels", params={"id": f"eq.{novel_id}"})
        if sb is not None:
            return True
        before = len(self.novels)
        self.novels = [n for n in self.novels if n["id"] != novel_id]
        self.subchapters = [s for s in self.subchapters if s["novel_id"] != novel_id]
        self.episodes = [e for e in self.episodes if e["novel_id"] != novel_id]
        self.entities = [e for e in self.entities if e["novel_id"] != novel_id]
        self.relations = [r for r in self.relations if r["novel_id"] != novel_id]
        self.timeline_events = [t for t in self.timeline_events if t["novel_id"] != novel_id]
        self.episode_logs = [l for l in self.episode_logs if l["novel_id"] != novel_id]
        return len(self.novels) < before

    # --- Subchapters (소목차) ---
    def list_subchapters(self, novel_id: Optional[int] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"order": "sort_order.asc,id.asc"}
        if novel_id is not None:
            params["novel_id"] = f"eq.{novel_id}"
        sb = self._sb_request("GET", "subchapters", params=params)
        if sb is not None and len(sb) > 0:
            return sb
        items = self.subchapters if novel_id is None else [s for s in self.subchapters if s["novel_id"] == novel_id]
        return sorted(items, key=lambda x: (x.get("sort_order", 0), x["id"]))

    def create_subchapter(self, data: SubchapterCreate) -> Dict[str, Any]:
        payload = {
            "novel_id": data.novel_id,
            "title": data.title,
            "sort_order": data.sort_order or (len([s for s in self.subchapters if s["novel_id"] == data.novel_id]) + 1),
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        sb = self._sb_request("POST", "subchapters", payload=payload)
        if sb:
            return sb[0]
        new_id = max((s["id"] for s in self.subchapters), default=0) + 1
        item = {"id": new_id, **payload}
        self.subchapters.append(item)
        return item

    def update_subchapter(self, sub_id: int, data: SubchapterUpdate) -> Optional[Dict[str, Any]]:
        patch = {k: v for k, v in data.model_dump().items() if v is not None}
        patch["updated_at"] = now_iso()
        sb = self._sb_request("PATCH", "subchapters", params={"id": f"eq.{sub_id}"}, payload=patch)
        if sb:
            return sb[0]
        for sub in self.subchapters:
            if sub["id"] == sub_id:
                sub.update(patch)
                return sub
        return None

    def delete_subchapter(self, sub_id: int) -> bool:
        sb = self._sb_request("DELETE", "subchapters", params={"id": f"eq.{sub_id}"})
        if sb is not None:
            return True
        before = len(self.subchapters)
        self.subchapters = [s for s in self.subchapters if s["id"] != sub_id]
        self.episodes = [e for e in self.episodes if e.get("subchapter_id") != sub_id]
        return len(self.subchapters) < before

    # --- Episodes ---
    def list_episodes(self, novel_id: Optional[int] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"order": "episode_no.asc,id.asc"}
        if novel_id is not None:
            params["novel_id"] = f"eq.{novel_id}"
        sb = self._sb_request("GET", "episodes", params=params)
        if sb is not None and len(sb) > 0:
            return sb
        items = self.episodes if novel_id is None else [e for e in self.episodes if e["novel_id"] == novel_id]
        return sorted(items, key=lambda x: (x["episode_no"], x["id"]))

    def create_episode(self, data: EpisodeCreate) -> Dict[str, Any]:
        counts = calc_char_counts(data.content)
        payload = {
            "novel_id": data.novel_id,
            "subchapter_id": data.subchapter_id,
            "episode_no": data.episode_no,
            "title": data.title,
            "content": data.content,
            "summary": data.summary or (data.content[:90].replace("\n", " ") if data.content else ""),
            "char_count_with_spaces": counts["with_spaces"],
            "char_count_no_spaces": counts["no_spaces"],
            "status": data.status,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        sb = self._sb_request("POST", "episodes", payload=payload)
        if sb:
            return sb[0]
        new_id = max((e["id"] for e in self.episodes), default=0) + 1
        item = {"id": new_id, **payload}
        self.episodes.append(item)
        return item

    def update_episode(self, ep_id: int, data: EpisodeUpdate) -> Optional[Dict[str, Any]]:
        patch: Dict[str, Any] = {"updated_at": now_iso()}
        if data.subchapter_id is not None:
            patch["subchapter_id"] = data.subchapter_id
        if data.title is not None:
            patch["title"] = data.title
        if data.content is not None:
            patch["content"] = data.content
            counts = calc_char_counts(data.content)
            patch["char_count_with_spaces"] = counts["with_spaces"]
            patch["char_count_no_spaces"] = counts["no_spaces"]
        if data.summary is not None:
            patch["summary"] = data.summary
        if data.status is not None:
            patch["status"] = data.status

        sb = self._sb_request("PATCH", "episodes", params={"id": f"eq.{ep_id}"}, payload=patch)
        if sb:
            return sb[0]
        for ep in self.episodes:
            if ep["id"] == ep_id:
                ep.update(patch)
                return ep
        return None

    def delete_episode(self, ep_id: int) -> bool:
        sb = self._sb_request("DELETE", "episodes", params={"id": f"eq.{ep_id}"})
        if sb is not None:
            return True
        before = len(self.episodes)
        self.episodes = [e for e in self.episodes if e["id"] != ep_id]
        return len(self.episodes) < before

    # --- Entities ---
    def list_entities(self, novel_id: Optional[int] = None, category: Optional[str] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"order": "id.asc"}
        if novel_id is not None:
            params["novel_id"] = f"eq.{novel_id}"
        if category and category != "전체":
            params["category"] = f"eq.{category}"
        sb = self._sb_request("GET", "entities", params=params)
        if sb is not None and len(sb) > 0:
            return sb
        items = self.entities if novel_id is None else [e for e in self.entities if e["novel_id"] == novel_id]
        if category and category != "전체":
            items = [e for e in items if e["category"] == category]
        return items

    def create_entity(self, data: EntityCreate) -> Dict[str, Any]:
        payload = {**data.model_dump(), "created_at": now_iso(), "updated_at": now_iso()}
        sb = self._sb_request("POST", "entities", payload=payload)
        if sb:
            return sb[0]
        new_id = max((e["id"] for e in self.entities), default=0) + 1
        item = {"id": new_id, **payload}
        self.entities.append(item)
        return item

    def update_entity(self, entity_id: int, data: EntityUpdate) -> Optional[Dict[str, Any]]:
        patch = {k: v for k, v in data.model_dump().items() if v is not None}
        patch["updated_at"] = now_iso()
        sb = self._sb_request("PATCH", "entities", params={"id": f"eq.{entity_id}"}, payload=patch)
        if sb:
            return sb[0]
        for ent in self.entities:
            if ent["id"] == entity_id:
                ent.update(patch)
                return ent
        return None

    def delete_entity(self, entity_id: int) -> bool:
        sb = self._sb_request("DELETE", "entities", params={"id": f"eq.{entity_id}"})
        if sb is not None:
            return True
        before = len(self.entities)
        self.entities = [e for e in self.entities if e["id"] != entity_id]
        return len(self.entities) < before

    # --- Relations ---
    def list_relations(self, novel_id: Optional[int] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"order": "id.asc"}
        if novel_id is not None:
            params["novel_id"] = f"eq.{novel_id}"
        sb = self._sb_request("GET", "relations", params=params)
        if sb is not None and len(sb) > 0:
            return sb
        return self.relations if novel_id is None else [r for r in self.relations if r["novel_id"] == novel_id]

    def create_relation(self, data: RelationCreate) -> Dict[str, Any]:
        payload = {**data.model_dump(), "created_at": now_iso()}
        sb = self._sb_request("POST", "relations", payload=payload)
        if sb:
            return sb[0]
        new_id = max((r["id"] for r in self.relations), default=0) + 1
        item = {"id": new_id, **payload}
        self.relations.append(item)
        return item

    # --- Timeline ---
    def list_timeline(self, novel_id: Optional[int] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"order": "sort_order.asc,id.asc"}
        if novel_id is not None:
            params["novel_id"] = f"eq.{novel_id}"
        sb = self._sb_request("GET", "timeline_events", params=params)
        if sb is not None and len(sb) > 0:
            return sb
        items = self.timeline_events if novel_id is None else [t for t in self.timeline_events if t["novel_id"] == novel_id]
        return sorted(items, key=lambda x: (x["sort_order"], x["id"]))

    def create_timeline(self, data: TimelineCreate) -> Dict[str, Any]:
        payload = {**data.model_dump(), "created_at": now_iso()}
        sb = self._sb_request("POST", "timeline_events", payload=payload)
        if sb:
            return sb[0]
        new_id = max((t["id"] for t in self.timeline_events), default=0) + 1
        item = {"id": new_id, **payload}
        self.timeline_events.append(item)
        return item

    def update_timeline(self, event_id: int, data: TimelineUpdate) -> Optional[Dict[str, Any]]:
        patch = {k: v for k, v in data.model_dump().items() if v is not None}
        sb = self._sb_request("PATCH", "timeline_events", params={"id": f"eq.{event_id}"}, payload=patch)
        if sb:
            return sb[0]
        for ev in self.timeline_events:
            if ev["id"] == event_id:
                ev.update(patch)
                return ev
        return None

    def delete_timeline(self, event_id: int) -> bool:
        sb = self._sb_request("DELETE", "timeline_events", params={"id": f"eq.{event_id}"})
        if sb is not None:
            return True
        before = len(self.timeline_events)
        self.timeline_events = [t for t in self.timeline_events if t["id"] != event_id]
        return len(self.timeline_events) < before

    # --- Episode Logs (회차 로그) ---
    def list_episode_logs(self, subchapter_id: Optional[int] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"order": "id.desc"}
        if subchapter_id is not None:
            params["subchapter_id"] = f"eq.{subchapter_id}"
        sb = self._sb_request("GET", "episode_logs", params=params)
        if sb is not None and len(sb) > 0:
            return sb
        items = self.episode_logs if subchapter_id is None else [x for x in self.episode_logs if x["subchapter_id"] == subchapter_id]
        return sorted(items, key=lambda x: x["id"], reverse=True)

    def create_episode_log(self, data: EpisodeLogCreate) -> Dict[str, Any]:
        payload = {**data.model_dump(), "created_at": now_iso(), "updated_at": now_iso()}
        sb = self._sb_request("POST", "episode_logs", payload=payload)
        if sb:
            return sb[0]
        new_id = max((x["id"] for x in self.episode_logs), default=0) + 1
        item = {"id": new_id, **payload}
        self.episode_logs.insert(0, item)
        return item

    def update_episode_log(self, log_id: int, data: EpisodeLogUpdate) -> Optional[Dict[str, Any]]:
        patch = {k: v for k, v in data.model_dump().items() if v is not None}
        patch["updated_at"] = now_iso()
        sb = self._sb_request("PATCH", "episode_logs", params={"id": f"eq.{log_id}"}, payload=patch)
        if sb:
            return sb[0]
        for item in self.episode_logs:
            if item["id"] == log_id:
                item.update(patch)
                return item
        return None

    def delete_episode_log(self, log_id: int) -> bool:
        sb = self._sb_request("DELETE", "episode_logs", params={"id": f"eq.{log_id}"})
        if sb is not None:
            return True
        before = len(self.episode_logs)
        self.episode_logs = [x for x in self.episode_logs if x["id"] != log_id]
        return len(self.episode_logs) < before

    # --- AI Logs ---
    def add_ai_log(self, log_entry: Dict[str, Any]) -> Dict[str, Any]:
        payload = {**log_entry, "created_at": now_iso()}
        sb = self._sb_request("POST", "ai_logs", payload=payload)
        if sb:
            return sb[0]
        new_id = max((l["id"] for l in self.ai_logs), default=0) + 1
        item = {"id": new_id, **payload}
        self.ai_logs.insert(0, item)
        self.ai_logs = self.ai_logs[:100]
        return item

    def list_ai_logs(self) -> List[Dict[str, Any]]:
        sb = self._sb_request("GET", "ai_logs", params={"order": "id.desc", "limit": "50"})
        if sb is not None and len(sb) > 0:
            return sb
        return self.ai_logs


store = Store()


# ============================================================================
# Cost-Optimized Context Pruning & Gemini AI Helper
# ============================================================================
def select_relevant_context(novel_id: int, content: str, max_entities: int = 6) -> Dict[str, Any]:
    """
    비용 최적화: 전체 원고를 보내지 않고 현재 본문과 연관된 엔티티와 직전 2개 회차 요약만 선별
    """
    all_entities = store.list_entities(novel_id)
    matched = [e for e in all_entities if e["name"] and e["name"] in (content or "")]
    if not matched:
        matched = all_entities[: min(3, len(all_entities))]
    selected_entities = matched[:max_entities]

    episodes = store.list_episodes(novel_id)
    recent_summaries = [
        {"episode_no": ep["episode_no"], "title": ep["title"], "summary": ep.get("summary", "")[:140]}
        for ep in episodes[-3:-1]
    ]
    return {
        "entities": selected_entities,
        "recent_summaries": recent_summaries,
        "content_excerpt": (content or "")[-1200:],
    }


def call_gemini(system_instruction: str, user_prompt: str, temperature: float = 0.4) -> Optional[str]:
    if not GEMINI_API_KEY:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": 600,
        },
    }
    try:
        res = requests.post(url, params={"key": GEMINI_API_KEY}, json=body, timeout=15)
        if res.status_code == 200:
            data = res.json()
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    return parts[0].get("text", "").strip()
    except Exception:
        pass
    return None


# ============================================================================
# AI Chatbot Guardrail Logic
# ============================================================================
PORTFOLIO_DOMAIN_KEYWORDS = [
    "작품", "소설", "웹소설", "회차", "줄거리", "전개", "플롯", "복선", "엔딩", "초안",
    "설정", "위키", "세계관", "인물", "캐릭터", "주인공", "세력", "스킬", "상태창", "지명",
    "타임라인", "연표", "사건", "관계", "충돌", "노벨피아", "투고", "글자", "문체", "대사",
    "포트폴리오", "novelcraft", "에디터", "마법", "서클", "마탑", "기사단",
]

OFFTOPIC_PATTERNS = [
    r"날씨", r"주식", r"코인", r"비트코인", r"로또", r"맛집", r"레시피", r"요리",
    r"파이썬\s*코드", r"자바스크립트", r"번역해", r"영어로", r"수학\s*문제", r"미적분",
    r"대통령", r"정치", r"뉴스", r"축구", r"야구", r"오늘\s*며칠", r"저녁\s*메뉴",
]


def is_portfolio_related(message: str, novel_id: int = 1) -> bool:
    msg_lower = (message or "").lower().strip()
    if not msg_lower:
        return False

    for pat in OFFTOPIC_PATTERNS:
        if re.search(pat, msg_lower):
            return False

    # 등록된 작품 제목 또는 위키 엔티티 이름이 언급되면 통과
    for nv in store.novels:
        if nv["title"].lower() in msg_lower:
            return True
    for ent in store.list_entities(novel_id):
        if ent["name"].lower() in msg_lower:
            return True
    for kw in PORTFOLIO_DOMAIN_KEYWORDS:
        if kw in msg_lower:
            return True
    return False


# ============================================================================
# Admin Guard Helper (/admin 및 /api/admin/*)
# ============================================================================
def verify_admin_access(email: Optional[str]) -> str:
    candidate = (email or "").strip().lower()
    if not candidate or candidate != ADMIN_EMAIL:
        raise HTTPException(
            status_code=403,
            detail={
                "code": 403,
                "message": "접근 권한이 없습니다. 승인된 관리자 계정(ADMIN_EMAIL)으로만 접근할 수 있습니다.",
                "redirect_url": "/?error=403",
            },
        )
    return candidate


# ============================================================================
# Routes — Health & Bootstrap
# ============================================================================
@app.get("/health")
def health_check():
    return {
        "status": "online",
        "service": "NovelCraft Editorial Studio API",
        "version": "1.0.0",
        "ai_configured": bool(GEMINI_API_KEY),
        "db_mode": "supabase" if store.use_supabase else "memory_fallback",
        "timestamp": time.time(),
    }


@app.get("/api/bootstrap")
def bootstrap(novel_id: int = 1):
    novels = store.list_novels()
    active_novel = next((n for n in novels if n["id"] == novel_id), novels[0] if novels else None)
    return {
        "status": "success",
        "novel": active_novel,
        "novels": novels,
        "subchapters": store.list_subchapters(),
        "episodes": store.list_episodes(),
        "entities": store.list_entities(),
        "relations": store.list_relations(),
        "timeline": store.list_timeline(),
        "episode_logs": store.list_episode_logs(),
        "ai_configured": bool(GEMINI_API_KEY),
    }


# ============================================================================
# Routes — Novels, Subchapters & Episodes CRUD
# ============================================================================
@app.get("/api/novels")
def get_novels():
    return {"status": "success", "novels": store.list_novels()}


@app.post("/api/novels")
def post_novel(req: NovelCreate):
    return {"status": "success", "novel": store.create_novel(req)}


@app.put("/api/novels/{novel_id}")
def put_novel(novel_id: int, req: NovelUpdate):
    nv = store.update_novel(novel_id, req)
    if not nv:
        raise HTTPException(status_code=404, detail="작품을 찾을 수 없습니다.")
    return {"status": "success", "novel": nv}


@app.delete("/api/novels/{novel_id}")
def del_novel(novel_id: int):
    if not store.delete_novel(novel_id):
        raise HTTPException(status_code=404, detail="작품을 찾을 수 없습니다.")
    return {"status": "success", "deleted_id": novel_id}


@app.get("/api/subchapters")
def get_subchapters(novel_id: Optional[int] = None):
    return {"status": "success", "subchapters": store.list_subchapters(novel_id)}


@app.post("/api/subchapters")
def post_subchapter(req: SubchapterCreate):
    return {"status": "success", "subchapter": store.create_subchapter(req)}


@app.put("/api/subchapters/{sub_id}")
def put_subchapter(sub_id: int, req: SubchapterUpdate):
    sub = store.update_subchapter(sub_id, req)
    if not sub:
        raise HTTPException(status_code=404, detail="소목차를 찾을 수 없습니다.")
    return {"status": "success", "subchapter": sub}


@app.delete("/api/subchapters/{sub_id}")
def del_subchapter(sub_id: int):
    if not store.delete_subchapter(sub_id):
        raise HTTPException(status_code=404, detail="소목차를 찾을 수 없습니다.")
    return {"status": "success", "deleted_id": sub_id}


@app.get("/api/episodes")
def get_episodes(novel_id: Optional[int] = None):
    return {"status": "success", "episodes": store.list_episodes(novel_id)}


@app.post("/api/episodes")
def post_episode(req: EpisodeCreate):
    ep = store.create_episode(req)
    return {"status": "success", "episode": ep}


@app.put("/api/episodes/{ep_id}")
def put_episode(ep_id: int, req: EpisodeUpdate):
    ep = store.update_episode(ep_id, req)
    if not ep:
        raise HTTPException(status_code=404, detail="회차를 찾을 수 없습니다.")
    return {"status": "success", "episode": ep}


@app.delete("/api/episodes/{ep_id}")
def del_episode(ep_id: int):
    if not store.delete_episode(ep_id):
        raise HTTPException(status_code=404, detail="회차를 찾을 수 없습니다.")
    return {"status": "success", "deleted_id": ep_id}


@app.post("/api/episodes/{ep_id}/export")
def export_novelpia_format(ep_id: int, novel_id: int = 1):
    eps = store.list_episodes(novel_id)
    target = next((e for e in eps if e["id"] == ep_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="회차를 찾을 수 없습니다.")

    # 노벨피아 가독성 포맷: 단락 사이 공백 줄 정리 + 대화문 행간 정리
    raw_lines = [line.strip() for line in target["content"].splitlines()]
    formatted_paragraphs: List[str] = []
    for line in raw_lines:
        if line:
            formatted_paragraphs.append(line)
    novelpia_text = "\n\n".join(formatted_paragraphs)
    counts = calc_char_counts(novelpia_text)

    return {
        "status": "success",
        "episode_id": ep_id,
        "title": target["title"],
        "formatted_text": novelpia_text,
        "char_count_with_spaces": counts["with_spaces"],
        "char_count_no_spaces": counts["no_spaces"],
        "recommended_min_chars": 3000,
    }


# ============================================================================
# Routes — Setting Wiki (Entities, Relations) & Timeline
# ============================================================================
@app.get("/api/entities")
def get_entities(novel_id: int = 1, category: Optional[str] = None):
    return {"status": "success", "entities": store.list_entities(novel_id, category)}


@app.post("/api/entities")
def post_entity(req: EntityCreate):
    return {"status": "success", "entity": store.create_entity(req)}


@app.put("/api/entities/{entity_id}")
def put_entity(entity_id: int, req: EntityUpdate):
    ent = store.update_entity(entity_id, req)
    if not ent:
        raise HTTPException(status_code=404, detail="설정을 찾을 수 없습니다.")
    return {"status": "success", "entity": ent}


@app.delete("/api/entities/{entity_id}")
def del_entity(entity_id: int):
    if not store.delete_entity(entity_id):
        raise HTTPException(status_code=404, detail="설정을 찾을 수 없습니다.")
    return {"status": "success", "deleted_id": entity_id}


@app.get("/api/relations")
def get_relations(novel_id: int = 1):
    return {"status": "success", "relations": store.list_relations(novel_id)}


@app.post("/api/relations")
def post_relation(req: RelationCreate):
    return {"status": "success", "relation": store.create_relation(req)}


@app.get("/api/timeline")
def get_timeline(novel_id: int = 1):
    return {"status": "success", "timeline": store.list_timeline(novel_id)}


@app.post("/api/timeline")
def post_timeline(req: TimelineCreate):
    return {"status": "success", "event": store.create_timeline(req)}


@app.put("/api/timeline/{event_id}")
def put_timeline(event_id: int, req: TimelineUpdate):
    ev = store.update_timeline(event_id, req)
    if not ev:
        raise HTTPException(status_code=404, detail="연표 사건을 찾을 수 없습니다.")
    return {"status": "success", "event": ev}


@app.delete("/api/timeline/{event_id}")
def del_timeline(event_id: int):
    if not store.delete_timeline(event_id):
        raise HTTPException(status_code=404, detail="연표 사건을 찾을 수 없습니다.")
    return {"status": "success", "deleted_id": event_id}


# ============================================================================
# Routes — Episode Logs (소목차별 회차 로그 CRUD)
# ============================================================================
@app.get("/api/episode-logs")
def get_episode_logs(subchapter_id: Optional[int] = None):
    return {"status": "success", "episode_logs": store.list_episode_logs(subchapter_id)}


@app.post("/api/episode-logs")
def post_episode_log(req: EpisodeLogCreate):
    return {"status": "success", "log": store.create_episode_log(req)}


@app.put("/api/episode-logs/{log_id}")
def put_episode_log(log_id: int, req: EpisodeLogUpdate):
    item = store.update_episode_log(log_id, req)
    if not item:
        raise HTTPException(status_code=404, detail="회차 로그를 찾을 수 없습니다.")
    return {"status": "success", "log": item}


@app.delete("/api/episode-logs/{log_id}")
def del_episode_log(log_id: int):
    if not store.delete_episode_log(log_id):
        raise HTTPException(status_code=404, detail="회차 로그를 찾을 수 없습니다.")
    return {"status": "success", "deleted_id": log_id}


# ============================================================================
# Routes — Live Context Matching, AI Suggestion, Consistency Check, Guardrail Chat
# ============================================================================
@app.post("/api/ai/context-match")
def api_context_match(req: ContextMatchRequest):
    ctx = select_relevant_context(req.novel_id, req.content)
    return {
        "status": "success",
        "matched_entities": ctx["entities"],
        "matched_count": len(ctx["entities"]),
    }


@app.post("/api/ai/suggest")
def api_ai_suggest(req: AISuggestRequest):
    t0 = time.perf_counter()
    ctx = select_relevant_context(req.novel_id, req.content)
    entity_lines = "\n".join(
        f"- [{e['category']}] {e['name']} ({e['subtitle']}): {e['description']}"
        for e in ctx["entities"]
    )
    summary_lines = "\n".join(
        f"- {s['title']}: {s['summary']}" for s in ctx["recent_summaries"]
    )

    sys_prompt = (
        "당신은 한국 노벨피아 웹소설 전문 편집자입니다. "
        "제공된 연관 설정과 최근 회차 요약만 참고하여, 현재 원고 직후에 자연스럽게 이어질 다음 전개 아이디어를 3문장 이내로 간결하게 제안하세요."
    )
    user_prompt = (
        f"[연관 설정 위키]\n{entity_lines}\n\n"
        f"[직전 회차 요약]\n{summary_lines}\n\n"
        f"[현재 원고 일부 ({req.title})]\n{ctx['content_excerpt']}"
    )

    ai_text = call_gemini(sys_prompt, user_prompt, temperature=0.6)
    if not ai_text:
        names = ", ".join(e["name"] for e in ctx["entities"][:3]) or "주인공"
        ai_text = (
            f"지하 서고 내부에서 {names}의 설정과 맞물리는 고대 봉인진을 발견하는 장면으로 긴장감을 높이세요. "
            "직후 황실 기사단의 순찰 기척이 가까워지며 자정 기한 안에 선택을 내려야 하는 클리프행어로 회차를 마무리하는 전개를 추천합니다."
        )

    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    store.add_ai_log({
        "novel_id": req.novel_id,
        "action_type": "suggest",
        "prompt_preview": f"{req.title} 다음 화 전개 제안",
        "response_preview": ai_text[:180],
        "guardrail_triggered": False,
        "context_entity_count": len(ctx["entities"]),
        "latency_ms": latency_ms,
        "user_email": req.user_email,
    })

    return {
        "status": "success",
        "suggestion": ai_text,
        "used_entities": [e["name"] for e in ctx["entities"]],
        "latency_ms": latency_ms,
    }


@app.post("/api/ai/consistency-check")
def api_consistency_check(req: AIConsistencyRequest):
    t0 = time.perf_counter()
    ctx = select_relevant_context(req.novel_id, req.content)
    conflicts: List[Dict[str, Any]] = []

    # 1차 규칙 기반 고속 충돌 검사 (비용 0원)
    text = req.content or ""
    for ent in ctx["entities"]:
        attrs = ent.get("attributes") or {}
        if ent["name"] in text:
            # 서클 모순 체크
            max_circle = attrs.get("circle")
            if isinstance(max_circle, int):
                found_circles = [int(m) for m in re.findall(r"(\d+)\s*서클", text)]
                for fc in found_circles:
                    if fc > max_circle and ent["name"] == "강시우":
                        conflicts.append({
                            "entity": ent["name"],
                            "severity": "warning",
                            "message": f"'{ent['name']}'의 설정 최고 경지는 {max_circle}서클이지만 본문에 {fc}서클 언급이 있습니다.",
                        })
            # 금지 속성 체크
            forb = attrs.get("forbidden_element")
            if forb and forb in text:
                conflicts.append({
                    "entity": ent["name"],
                    "severity": "warning",
                    "message": f"'{ent['name']}'은(는) '{forb}' 속성 사용 불가 설정이지만 본문에 '{forb}'이(가) 등장합니다.",
                })

    # 2차 Gemini 정밀 설정 검증 (키가 설정된 경우)
    ai_summary = ""
    if GEMINI_API_KEY:
        entity_lines = "\n".join(
            f"- [{e['category']}] {e['name']} ({e['subtitle']}): {e['description']}"
            for e in ctx["entities"]
        )
        sys_prompt = (
            "당신은 웹소설 설정 오류 검증 편집자입니다. 제공된 설정 위키와 본문을 대조해 "
            "명백한 설정 충돌이 있으면 1~2줄로 지적하고, 없으면 '설정 충돌 없음'이라고 간결히 답하세요."
        )
        user_prompt = f"[설정 위키]\n{entity_lines}\n\n[본문]\n{ctx['content_excerpt']}"
        ai_summary = call_gemini(sys_prompt, user_prompt, temperature=0.1) or ""
        if ai_summary and "충돌 없음" not in ai_summary and not conflicts:
            conflicts.append({
                "entity": "AI 정밀 검증",
                "severity": "info",
                "message": ai_summary,
            })

    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    store.add_ai_log({
        "novel_id": req.novel_id,
        "action_type": "consistency_check",
        "prompt_preview": f"설정 충돌 체크 ({len(text)}자)",
        "response_preview": f"충돌 {len(conflicts)}건" + (f" — {conflicts[0]['message'][:80]}" if conflicts else " (정상)"),
        "guardrail_triggered": False,
        "context_entity_count": len(ctx["entities"]),
        "latency_ms": latency_ms,
        "user_email": req.user_email,
    })

    return {
        "status": "success",
        "conflict_count": len(conflicts),
        "conflicts": conflicts,
        "checked_entities": [e["name"] for e in ctx["entities"]],
        "latency_ms": latency_ms,
    }


@app.post("/api/ai/chat")
def api_ai_chat(req: AIChatRequest):
    t0 = time.perf_counter()
    msg = req.message.strip()

    # 1차 서버 측 가드레일 사전 검증
    if not is_portfolio_related(msg, req.novel_id):
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        store.add_ai_log({
            "novel_id": req.novel_id,
            "action_type": "chat",
            "prompt_preview": msg[:120],
            "response_preview": GUARDRAIL_REFUSAL,
            "guardrail_triggered": True,
            "context_entity_count": 0,
            "latency_ms": latency_ms,
            "user_email": req.user_email,
        })
        return {
            "status": "success",
            "reply": GUARDRAIL_REFUSAL,
            "guardrail_triggered": True,
            "used_entities": [],
            "latency_ms": latency_ms,
        }

    # 연관 컨텍스트 선별 (비용 최적화)
    ctx = select_relevant_context(req.novel_id, msg + "\n" + req.current_content)
    entity_lines = "\n".join(
        f"- [{e['category']}] {e['name']} ({e['subtitle']}): {e['description']}"
        for e in ctx["entities"]
    )
    sys_prompt = (
        "당신은 NovelCraft 작품·포트폴리오 전용 편집 어시스턴트입니다. "
        "오직 현재 웹소설 작품, 설정 위키, 회차 전개, 노벨피아 투고 및 포트폴리오 관련 질문에만 답하세요. "
        f"만약 작품/설정/포트폴리오와 무관한 질문이라면 다른 어떤 설명도 덧붙이지 말고 정확히 다음 문장만 출력하세요: {GUARDRAIL_REFUSAL}"
    )
    user_prompt = f"[연관 설정]\n{entity_lines}\n\n[질문]\n{msg}"

    reply = call_gemini(sys_prompt, user_prompt, temperature=0.3)
    guardrail_hit = False
    if reply:
        if GUARDRAIL_REFUSAL in reply:
            reply = GUARDRAIL_REFUSAL
            guardrail_hit = True
    else:
        matched_names = ", ".join(e["name"] for e in ctx["entities"][:3])
        reply = (
            f"연관 설정({matched_names})을 기준으로 검토했습니다. "
            "현재 회차의 긴장감을 유지하려면 캐릭터의 설정 제약(서클/마나 소모)을 대사나 독백으로 자연스럽게 상기시키며 다음 사건으로 연결하는 것을 권장합니다."
        )

    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    store.add_ai_log({
        "novel_id": req.novel_id,
        "action_type": "chat",
        "prompt_preview": msg[:120],
        "response_preview": reply[:180],
        "guardrail_triggered": guardrail_hit,
        "context_entity_count": len(ctx["entities"]),
        "latency_ms": latency_ms,
        "user_email": req.user_email,
    })

    return {
        "status": "success",
        "reply": reply,
        "guardrail_triggered": guardrail_hit,
        "used_entities": [e["name"] for e in ctx["entities"]],
        "latency_ms": latency_ms,
    }


# ============================================================================
# Routes — Admin Access Control (/admin & /api/admin/dashboard)
# ============================================================================
@app.get("/admin")
@app.get("/api/admin/dashboard")
def api_admin_dashboard(
    x_admin_email: Optional[str] = Header(default=None),
    email: Optional[str] = Query(default=None),
):
    verified_email = verify_admin_access(x_admin_email or email)
    logs = store.list_ai_logs()
    total_calls = len(logs)
    blocked_calls = sum(1 for l in logs if l.get("guardrail_triggered"))
    avg_latency = round(sum(float(l.get("latency_ms", 0)) for l in logs) / max(1, total_calls), 2)

    return {
        "status": "success",
        "admin_email": verified_email,
        "metrics": {
            "total_ai_calls": total_calls,
            "guardrail_blocked": blocked_calls,
            "avg_latency_ms": avg_latency,
            "db_mode": "supabase" if store.use_supabase else "memory_fallback",
            "ai_configured": bool(GEMINI_API_KEY),
        },
        "logs": logs,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
