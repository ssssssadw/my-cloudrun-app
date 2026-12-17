import heapq
import math
import time
from typing import Any, Dict, List, Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(
    title="A* Pathfinding Lab — Cloud Run Solver",
    description="우선순위 큐(heapq)와 휴리스틱 h(n) 기반 A* 최단 경로 탐색 및 단계별 동작 모형 스냅샷 엔진",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------
# Request Models
# ---------------------------------------------------------
class AStarRequest(BaseModel):
    preset: str = Field(default="campus_nav")
    start: Optional[str] = None
    goal: Optional[str] = None
    heuristic: str = Field(default="euclidean")  # "euclidean" | "manhattan"
    heuristic_weight: float = Field(default=1.0, ge=0.0, le=2.0)


# ---------------------------------------------------------
# 프리셋 그래프 데이터 (Stitch A* Pathfinding Lab 디자인 기반)
# ---------------------------------------------------------
PRESETS: Dict[str, Dict[str, Any]] = {
    "campus_nav": {
        "id": "campus_nav",
        "name": "캠퍼스 도로망 경로 탐색 (9노드)",
        "default_start": "S",
        "default_goal": "T",
        "coord_scale": 60.0,
        "nodes": [
            {"id": "S", "name": "정문", "mapX": 80, "mapY": 160, "graphX": 55, "graphY": 170},
            {"id": "A", "name": "본관", "mapX": 240, "mapY": 75, "graphX": 145, "graphY": 75},
            {"id": "B", "name": "공학관", "mapX": 265, "mapY": 245, "graphX": 145, "graphY": 265},
            {"id": "C", "name": "중앙도서관", "mapX": 460, "mapY": 155, "graphX": 240, "graphY": 170},
            {"id": "D", "name": "자연과학관", "mapX": 530, "mapY": 60, "graphX": 295, "graphY": 60},
            {"id": "E", "name": "학생회관", "mapX": 540, "mapY": 265, "graphX": 295, "graphY": 280},
            {"id": "F", "name": "정보통신관", "mapX": 730, "mapY": 130, "graphX": 375, "graphY": 120},
            {"id": "G", "name": "체육관", "mapX": 745, "mapY": 245, "graphX": 375, "graphY": 245},
            {"id": "T", "name": "AI연구센터", "mapX": 920, "mapY": 165, "graphX": 435, "graphY": 170},
        ],
        "edges": [
            {"u": "S", "v": "A", "w": 3.2},
            {"u": "S", "v": "B", "w": 3.8},
            {"u": "A", "v": "C", "w": 3.5},
            {"u": "A", "v": "D", "w": 4.6},
            {"u": "B", "v": "C", "w": 3.9},
            {"u": "B", "v": "E", "w": 4.4},
            {"u": "C", "v": "D", "w": 2.9},
            {"u": "C", "v": "F", "w": 4.1},
            {"u": "C", "v": "E", "w": 3.6},
            {"u": "D", "v": "F", "w": 3.4},
            {"u": "E", "v": "G", "w": 3.1},
            {"u": "F", "v": "T", "w": 3.1},
            {"u": "G", "v": "T", "w": 4.2},
        ],
    },
    "smart_city": {
        "id": "smart_city",
        "name": "스마트시티 교차로망 (10노드)",
        "default_start": "S",
        "default_goal": "T",
        "coord_scale": 65.0,
        "nodes": [
            {"id": "S", "name": "중앙역", "mapX": 75, "mapY": 165, "graphX": 45, "graphY": 170},
            {"id": "A", "name": "시청광장", "mapX": 225, "mapY": 70, "graphX": 125, "graphY": 65},
            {"id": "B", "name": "테크노파크", "mapX": 235, "mapY": 255, "graphX": 125, "graphY": 270},
            {"id": "C", "name": "컨벤션센터", "mapX": 405, "mapY": 150, "graphX": 210, "graphY": 155},
            {"id": "D", "name": "북부IC", "mapX": 465, "mapY": 55, "graphX": 250, "graphY": 55},
            {"id": "E", "name": "남부터미널", "mapX": 475, "mapY": 270, "graphX": 250, "graphY": 285},
            {"id": "F", "name": "데이터센터", "mapX": 635, "mapY": 120, "graphX": 330, "graphY": 110},
            {"id": "G", "name": "로봇연구소", "mapX": 655, "mapY": 235, "graphX": 335, "graphY": 235},
            {"id": "H", "name": "혁신타워", "mapX": 795, "mapY": 85, "graphX": 395, "graphY": 85},
            {"id": "T", "name": "공항터미널", "mapX": 930, "mapY": 170, "graphX": 445, "graphY": 175},
        ],
        "edges": [
            {"u": "S", "v": "A", "w": 3.0},
            {"u": "S", "v": "B", "w": 3.4},
            {"u": "S", "v": "C", "w": 5.5},
            {"u": "A", "v": "C", "w": 3.1},
            {"u": "A", "v": "D", "w": 3.9},
            {"u": "B", "v": "C", "w": 3.6},
            {"u": "B", "v": "E", "w": 4.0},
            {"u": "C", "v": "F", "w": 3.8},
            {"u": "C", "v": "G", "w": 4.3},
            {"u": "D", "v": "F", "w": 3.2},
            {"u": "D", "v": "H", "w": 5.4},
            {"u": "E", "v": "G", "w": 3.0},
            {"u": "F", "v": "H", "w": 2.9},
            {"u": "F", "v": "T", "w": 5.1},
            {"u": "G", "v": "T", "w": 4.6},
            {"u": "H", "v": "T", "w": 2.8},
        ],
    },
}


# ---------------------------------------------------------
# 휴리스틱 함수 h(n)
# ---------------------------------------------------------
def compute_heuristic(
    node_a: Dict[str, Any],
    node_b: Dict[str, Any],
    method: str = "euclidean",
    scale: float = 60.0,
    weight: float = 1.0,
) -> float:
    dx = abs(float(node_a["mapX"]) - float(node_b["mapX"])) / scale
    dy = abs(float(node_a["mapY"]) - float(node_b["mapY"])) / scale
    if method == "manhattan":
        raw = dx + dy
    else:
        raw = math.hypot(dx, dy)
    return round(raw * weight, 1)


# ---------------------------------------------------------
# A* 최단 경로 알고리즘 + 단계별 동작 모형 스냅샷 엔진
# ---------------------------------------------------------
def run_astar_engine(
    preset_id: str = "campus_nav",
    start_id: Optional[str] = None,
    goal_id: Optional[str] = None,
    heuristic: str = "euclidean",
    heuristic_weight: float = 1.0,
) -> Dict[str, Any]:
    t0 = time.perf_counter()

    preset = PRESETS.get(preset_id)
    if not preset:
        raise ValueError(f"알 수 없는 프리셋입니다: {preset_id}")

    if heuristic not in ("euclidean", "manhattan"):
        raise ValueError("heuristic은 'euclidean' 또는 'manhattan'이어야 합니다.")

    start = start_id or preset["default_start"]
    goal = goal_id or preset["default_goal"]
    scale = float(preset.get("coord_scale", 60.0))

    raw_nodes = preset["nodes"]
    edges = preset["edges"]

    node_map = {n["id"]: n for n in raw_nodes}
    if start not in node_map or goal not in node_map:
        raise ValueError(f"유효하지 않은 출발지({start}) 또는 목적지({goal})입니다.")

    goal_node = node_map[goal]
    nodes_with_h: List[Dict[str, Any]] = []
    h_map: Dict[str, float] = {}
    for n in raw_nodes:
        h_val = 0.0 if n["id"] == goal else compute_heuristic(n, goal_node, heuristic, scale, heuristic_weight)
        h_map[n["id"]] = h_val
        nodes_with_h.append({**n, "h": h_val})

    # 양방향 인접 리스트 구성 (캠퍼스/도심 도로망)
    adj: Dict[str, List[Dict[str, Any]]] = {n["id"]: [] for n in raw_nodes}
    for e in edges:
        adj[e["u"]].append({"to": e["v"], "w": float(e["w"])})
        adj[e["v"]].append({"to": e["u"], "w": float(e["w"])})

    V = len(raw_nodes)
    E = len(edges)
    theoretical_max_ops = max(1, round((V + E) * math.log2(max(2, V))))

    g_score: Dict[str, float] = {n["id"]: math.inf for n in raw_nodes}
    f_score: Dict[str, float] = {n["id"]: math.inf for n in raw_nodes}
    parent: Dict[str, Optional[str]] = {n["id"]: None for n in raw_nodes}

    g_score[start] = 0.0
    f_score[start] = round(h_map[start], 1)

    # Min-Heap: (f_score, h_score, node_id)
    open_heap: List[tuple] = [(f_score[start], h_map[start], start)]
    open_set = {start}
    closed_list: List[str] = []
    closed_set = set()

    steps: List[Dict[str, Any]] = []
    operations = 1  # 초기 push

    def build_table(current_node: Optional[str], optimal_path: List[str]) -> Dict[str, Dict[str, Any]]:
        opt_set = set(optimal_path)
        tbl: Dict[str, Dict[str, Any]] = {}
        for n in raw_nodes:
            nid = n["id"]
            if math.isinf(g_score[nid]):
                continue
            if nid in opt_set:
                st = "Optimal"
            elif nid == current_node:
                st = "Current"
            elif nid in closed_set:
                st = "Closed"
            elif nid in open_set:
                st = "Open"
            else:
                st = "Unvisited"
            tbl[nid] = {
                "g": round(g_score[nid], 1),
                "h": round(h_map[nid], 1),
                "f": round(f_score[nid], 1),
                "parent": parent[nid] if parent[nid] is not None else "-",
                "state": st,
            }
        return tbl

    def sorted_open_list() -> List[Dict[str, Any]]:
        items = [
            {"id": nid, "g": round(g_score[nid], 1), "h": round(h_map[nid], 1), "f": round(f_score[nid], 1)}
            for nid in open_set
        ]
        items.sort(key=lambda x: (x["f"], x["h"], x["id"]))
        return items

    def record_step(
        current_node: Optional[str],
        desc: str,
        optimal_path: Optional[List[str]] = None,
        final_cost: Optional[float] = None,
    ):
        opt = optimal_path or []
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        open_items = sorted_open_list()
        steps.append({
            "step": len(steps),
            "current": current_node,
            "open": [x["id"] for x in open_items],
            "openDetails": open_items,
            "closed": list(closed_list),
            "optimalPath": list(opt),
            "elapsedMs": elapsed_ms,
            "visitedCount": len(closed_list),
            "finalCost": final_cost,
            "desc": desc,
            "table": build_table(current_node, opt),
            "timeComplexity": {
                "notation": "O((V + E) log V)",
                "operations": operations,
                "theoreticalMax": theoretical_max_ops,
            },
        })

    # Step 0: 초기 상태
    record_step(
        current_node=None,
        desc=f"초기 상태: 출발지 {start}({node_map[start]['name']})을 Open List에 삽입했습니다 (f={f_score[start]:.1f}). [시작]을 눌러 탐색을 시작하세요.",
    )

    found_path: List[str] = []
    final_cost_val: Optional[float] = None

    while open_heap:
        cur_f, _, u = heapq.heappop(open_heap)
        operations += 1

        if u in closed_set:
            continue

        open_set.discard(u)
        closed_set.add(u)
        closed_list.append(u)

        # 목적지 도달 검사
        if u == goal:
            path: List[str] = []
            curr: Optional[str] = goal
            while curr is not None:
                path.append(curr)
                curr = parent[curr]
            path.reverse()
            found_path = path
            final_cost_val = round(g_score[goal], 1)

            record_step(
                current_node=goal,
                desc=f"탐색 완료: 목적지 {goal}({node_map[goal]['name']}) 도달! 부모 포인터 역추적으로 최단 경로 {' → '.join(found_path)} (총 비용 {final_cost_val:.1f}) 확정.",
                optimal_path=found_path,
                final_cost=final_cost_val,
            )
            break

        # 인접 노드 확장 및 평가
        updated_notes: List[str] = []
        for edge in adj[u]:
            v = edge["to"]
            w = edge["w"]
            operations += 1

            if v in closed_set:
                continue

            tentative_g = round(g_score[u] + w, 2)
            if tentative_g < g_score[v]:
                old_g = g_score[v]
                g_score[v] = tentative_g
                f_score[v] = round(tentative_g + h_map[v], 2)
                parent[v] = u
                open_set.add(v)
                heapq.heappush(open_heap, (f_score[v], h_map[v], v))
                operations += 1

                if math.isinf(old_g):
                    updated_notes.append(f"{v}({node_map[v]['name']}, f={f_score[v]:.1f}) 추가")
                else:
                    updated_notes.append(f"{v} g={old_g:.1f}→{tentative_g:.1f} 갱신(f={f_score[v]:.1f})")

        note_text = ", ".join(updated_notes) if updated_notes else "갱신된 인접 노드 없음"
        record_step(
            current_node=u,
            desc=f"Step {len(steps)}: 최소 f(n)={cur_f:.1f}인 {u}({node_map[u]['name']}) 평가 → {note_text}.",
        )

    total_compute_ms = round((time.perf_counter() - t0) * 1000, 2)
    total_step_count = max(1, len(steps) - 1)
    for st in steps:
        st["timeComplexity"]["progressPct"] = round((st["step"] / total_step_count) * 100, 1)

    return {
        "status": "success",
        "server": {
            "service": "A* Pathfinding Lab Engine",
            "connected": True,
            "totalComputeMs": total_compute_ms,
        },
        "config": {
            "preset": preset_id,
            "presetName": preset["name"],
            "start": start,
            "goal": goal,
            "heuristic": heuristic,
            "heuristicWeight": heuristic_weight,
        },
        "nodes": nodes_with_h,
        "edges": edges,
        "optimalPath": found_path,
        "metadata": {
            "found": len(found_path) > 0,
            "nodeCount": V,
            "edgeCount": E,
            "visitedCount": len(closed_list),
            "totalSteps": len(steps) - 1,
            "finalCost": final_cost_val,
            "totalComputeMs": total_compute_ms,
            "totalOperations": operations,
            "timeComplexity": "O((V + E) log V)",
            "heuristic": heuristic,
        },
        "steps": steps,
    }


# ---------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------
@app.get("/health")
def health_check():
    return {
        "status": "online",
        "connected": True,
        "service": "A* Pathfinding Lab Engine",
        "version": "1.0.0",
        "algorithm": "A* (f(n) = g(n) + h(n))",
        "heuristics": ["euclidean", "manhattan"],
        "timestamp": time.time(),
    }


@app.get("/api/presets")
def list_presets():
    return {
        "status": "success",
        "presets": [
            {
                "id": p["id"],
                "name": p["name"],
                "nodeCount": len(p["nodes"]),
                "edgeCount": len(p["edges"]),
                "defaultStart": p["default_start"],
                "defaultGoal": p["default_goal"],
            }
            for p in PRESETS.values()
        ],
    }


@app.post("/api/astar/solve")
@app.post("/solve")
def api_solve_astar(req: AStarRequest):
    try:
        return run_astar_engine(
            preset_id=req.preset,
            start_id=req.start,
            goal_id=req.goal,
            heuristic=req.heuristic,
            heuristic_weight=req.heuristic_weight,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
