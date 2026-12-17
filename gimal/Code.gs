/**
 * A* Pathfinding Lab — Google Apps Script Bridge (Code.gs)
 * UrlFetchApp으로 Google Cloud Run(main.py)의 헬스체크 및 A* 탐색 API 호출
 * + Cloud Run 오프라인 시 동일 스키마의 GAS 내장 A* 폴백 엔진 지원
 */

var DEFAULT_CLOUD_RUN_URL = 'http://localhost:8080';

function getCloudRunBaseUrl() {
  var props = PropertiesService.getScriptProperties();
  return props.getProperty('CLOUD_RUN_URL') || props.getProperty('FASTAPI_URL') || DEFAULT_CLOUD_RUN_URL;
}

function doGet(e) {
  return HtmlService.createHtmlOutputFromFile('index')
    .setTitle('A* 길찾기 및 동작 모형 시각화 — A* Pathfinding Lab')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL)
    .addMetaTag('viewport', 'width=device-width, initial-scale=1.0');
}

/**
 * GitHub Actions(gas-url-sync) 웹훅: 배포된 Cloud Run URL을 ScriptProperties에 자동 등록
 */
function doPost(e) {
  try {
    var data = JSON.parse(e.postData.contents);
    var serviceUrl = data.serviceUrl || data.url;
    if (serviceUrl) {
      PropertiesService.getScriptProperties().setProperty('CLOUD_RUN_URL', serviceUrl);
      return ContentService
        .createTextOutput(JSON.stringify({ status: 'ok', message: 'CLOUD_RUN_URL updated', url: serviceUrl }))
        .setMimeType(ContentService.MimeType.JSON);
    }
    return ContentService
      .createTextOutput(JSON.stringify({ status: 'error', message: 'serviceUrl not provided' }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService
      .createTextOutput(JSON.stringify({ status: 'error', message: err.toString() }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

/**
 * Cloud Run 서버 헬스체크 (/health)
 */
function checkServerStatus() {
  var baseUrl = getCloudRunBaseUrl();
  var t0 = new Date().getTime();
  try {
    var res = UrlFetchApp.fetch(baseUrl + '/health', {
      method: 'get',
      muteHttpExceptions: true
    });
    var code = res.getResponseCode();
    var rtt = new Date().getTime() - t0;
    if (code === 200) {
      var body = JSON.parse(res.getContentText());
      return {
        connected: true,
        status: 'Connected',
        statusCode: 200,
        endpoint: baseUrl,
        rttMs: rtt,
        service: body.service || 'A* Pathfinding Lab Engine'
      };
    }
    return {
      connected: false,
      status: 'Disconnected',
      statusCode: code,
      endpoint: baseUrl,
      message: 'HTTP ' + code + ' (GAS 로컬 폴백 사용)'
    };
  } catch (err) {
    return {
      connected: false,
      status: 'Disconnected',
      endpoint: baseUrl,
      message: 'Cloud Run 미연결 (GAS 로컬 폴백 사용)'
    };
  }
}

/**
 * Cloud Run A* 탐색 API 호출 (/api/astar/solve)
 * 실패 시 동일 스키마의 GAS 내장 A* 엔진으로 자동 폴백
 */
function fetchAStarTrace(options) {
  options = options || {};
  var preset = options.preset || 'campus_nav';
  var start = options.start || null;
  var goal = options.goal || null;
  var heuristic = options.heuristic || 'euclidean';
  var heuristicWeight = typeof options.heuristic_weight === 'number' ? options.heuristic_weight : 1.0;

  var baseUrl = getCloudRunBaseUrl();
  try {
    var res = UrlFetchApp.fetch(baseUrl + '/api/astar/solve', {
      method: 'post',
      contentType: 'application/json',
      payload: JSON.stringify({
        preset: preset,
        start: start,
        goal: goal,
        heuristic: heuristic,
        heuristic_weight: heuristicWeight
      }),
      muteHttpExceptions: true
    });
    if (res.getResponseCode() === 200) {
      var data = JSON.parse(res.getContentText());
      data.server = data.server || {};
      data.server.connected = true;
      data.server.endpoint = baseUrl + '/api/astar/solve';
      data.server.source = 'Google Cloud Run (@main.py)';
      return data;
    }
  } catch (err) {
    // 오프라인 시 아래 GAS 로컬 폴백 엔진 실행
  }

  var fallback = runGasLocalAStar_(preset, start, goal, heuristic, heuristicWeight);
  fallback.server.connected = false;
  fallback.server.endpoint = baseUrl;
  fallback.server.source = 'GAS Local Fallback Engine';
  return fallback;
}

/**
 * 프리셋 데이터 (main.py와 100% 동일)
 */
function getAStarPresets_() {
  return {
    campus_nav: {
      id: 'campus_nav',
      name: '캠퍼스 도로망 경로 탐색 (9노드)',
      default_start: 'S',
      default_goal: 'T',
      coord_scale: 60.0,
      nodes: [
        { id: 'S', name: '정문', mapX: 80, mapY: 160, graphX: 55, graphY: 170 },
        { id: 'A', name: '본관', mapX: 240, mapY: 75, graphX: 145, graphY: 75 },
        { id: 'B', name: '공학관', mapX: 265, mapY: 245, graphX: 145, graphY: 265 },
        { id: 'C', name: '중앙도서관', mapX: 460, mapY: 155, graphX: 240, graphY: 170 },
        { id: 'D', name: '자연과학관', mapX: 530, mapY: 60, graphX: 295, graphY: 60 },
        { id: 'E', name: '학생회관', mapX: 540, mapY: 265, graphX: 295, graphY: 280 },
        { id: 'F', name: '정보통신관', mapX: 730, mapY: 130, graphX: 375, graphY: 120 },
        { id: 'G', name: '체육관', mapX: 745, mapY: 245, graphX: 375, graphY: 245 },
        { id: 'T', name: 'AI연구센터', mapX: 920, mapY: 165, graphX: 435, graphY: 170 }
      ],
      edges: [
        { u: 'S', v: 'A', w: 3.2 },
        { u: 'S', v: 'B', w: 3.8 },
        { u: 'A', v: 'C', w: 3.5 },
        { u: 'A', v: 'D', w: 4.6 },
        { u: 'B', v: 'C', w: 3.9 },
        { u: 'B', v: 'E', w: 4.4 },
        { u: 'C', v: 'D', w: 2.9 },
        { u: 'C', v: 'F', w: 4.1 },
        { u: 'C', v: 'E', w: 3.6 },
        { u: 'D', v: 'F', w: 3.4 },
        { u: 'E', v: 'G', w: 3.1 },
        { u: 'F', v: 'T', w: 3.1 },
        { u: 'G', v: 'T', w: 4.2 }
      ]
    },
    smart_city: {
      id: 'smart_city',
      name: '스마트시티 교차로망 (10노드)',
      default_start: 'S',
      default_goal: 'T',
      coord_scale: 65.0,
      nodes: [
        { id: 'S', name: '중앙역', mapX: 75, mapY: 165, graphX: 45, graphY: 170 },
        { id: 'A', name: '시청광장', mapX: 225, mapY: 70, graphX: 125, graphY: 65 },
        { id: 'B', name: '테크노파크', mapX: 235, mapY: 255, graphX: 125, graphY: 270 },
        { id: 'C', name: '컨벤션센터', mapX: 405, mapY: 150, graphX: 210, graphY: 155 },
        { id: 'D', name: '북부IC', mapX: 465, mapY: 55, graphX: 250, graphY: 55 },
        { id: 'E', name: '남부터미널', mapX: 475, mapY: 270, graphX: 250, graphY: 285 },
        { id: 'F', name: '데이터센터', mapX: 635, mapY: 120, graphX: 330, graphY: 110 },
        { id: 'G', name: '로봇연구소', mapX: 655, mapY: 235, graphX: 335, graphY: 235 },
        { id: 'H', name: '혁신타워', mapX: 795, mapY: 85, graphX: 395, graphY: 85 },
        { id: 'T', name: '공항터미널', mapX: 930, mapY: 170, graphX: 445, graphY: 175 }
      ],
      edges: [
        { u: 'S', v: 'A', w: 3.0 },
        { u: 'S', v: 'B', w: 3.4 },
        { u: 'S', v: 'C', w: 5.5 },
        { u: 'A', v: 'C', w: 3.1 },
        { u: 'A', v: 'D', w: 3.9 },
        { u: 'B', v: 'C', w: 3.6 },
        { u: 'B', v: 'E', w: 4.0 },
        { u: 'C', v: 'F', w: 3.8 },
        { u: 'C', v: 'G', w: 4.3 },
        { u: 'D', v: 'F', w: 3.2 },
        { u: 'D', v: 'H', w: 5.4 },
        { u: 'E', v: 'G', w: 3.0 },
        { u: 'F', v: 'H', w: 2.9 },
        { u: 'F', v: 'T', w: 5.1 },
        { u: 'G', v: 'T', w: 4.6 },
        { u: 'H', v: 'T', w: 2.8 }
      ]
    }
  };
}

/**
 * GAS 내장 A* 폴백 엔진 (main.py와 동일한 응답 구조)
 */
function runGasLocalAStar_(presetId, startId, goalId, heuristic, heuristicWeight) {
  var t0 = new Date().getTime();
  var presets = getAStarPresets_();
  var preset = presets[presetId] || presets.campus_nav;
  var start = startId || preset.default_start;
  var goal = goalId || preset.default_goal;
  var scale = preset.coord_scale || 60.0;
  heuristic = (heuristic === 'manhattan') ? 'manhattan' : 'euclidean';
  heuristicWeight = typeof heuristicWeight === 'number' ? heuristicWeight : 1.0;

  var rawNodes = preset.nodes;
  var edges = preset.edges;
  var nodeMap = {};
  var adj = {};
  for (var i = 0; i < rawNodes.length; i++) {
    nodeMap[rawNodes[i].id] = rawNodes[i];
    adj[rawNodes[i].id] = [];
  }
  if (!nodeMap[start]) start = preset.default_start;
  if (!nodeMap[goal]) goal = preset.default_goal;

  for (var ei = 0; ei < edges.length; ei++) {
    var e = edges[ei];
    adj[e.u].push({ to: e.v, w: e.w });
    adj[e.v].push({ to: e.u, w: e.w });
  }

  var goalNode = nodeMap[goal];
  var hMap = {};
  var nodesWithH = [];
  for (var ni = 0; ni < rawNodes.length; ni++) {
    var nd = rawNodes[ni];
    var dx = Math.abs(nd.mapX - goalNode.mapX) / scale;
    var dy = Math.abs(nd.mapY - goalNode.mapY) / scale;
    var rawH = (heuristic === 'manhattan') ? (dx + dy) : Math.sqrt(dx * dx + dy * dy);
    var hv = (nd.id === goal) ? 0.0 : Math.round(rawH * heuristicWeight * 10) / 10;
    hMap[nd.id] = hv;
    nodesWithH.push({
      id: nd.id, name: nd.name, mapX: nd.mapX, mapY: nd.mapY, graphX: nd.graphX, graphY: nd.graphY, h: hv
    });
  }

  var V = rawNodes.length;
  var E = edges.length;
  var theoreticalMax = Math.max(1, Math.round((V + E) * (Math.log(Math.max(2, V)) / Math.LN2)));

  var gScore = {};
  var fScore = {};
  var parent = {};
  for (var k = 0; k < V; k++) {
    gScore[rawNodes[k].id] = Infinity;
    fScore[rawNodes[k].id] = Infinity;
    parent[rawNodes[k].id] = null;
  }
  gScore[start] = 0.0;
  fScore[start] = hMap[start];

  var openHeap = [{ f: fScore[start], h: hMap[start], id: start }];
  var openSet = {};
  openSet[start] = true;
  var closedList = [];
  var closedSet = {};
  var steps = [];
  var operations = 1;

  function sortHeap() {
    openHeap.sort(function (a, b) {
      if (a.f !== b.f) return a.f - b.f;
      if (a.h !== b.h) return a.h - b.h;
      return a.id < b.id ? -1 : 1;
    });
  }

  function sortedOpen() {
    var arr = [];
    for (var id in openSet) {
      if (openSet.hasOwnProperty(id)) {
        arr.push({ id: id, g: Math.round(gScore[id] * 10) / 10, h: hMap[id], f: Math.round(fScore[id] * 10) / 10 });
      }
    }
    arr.sort(function (a, b) {
      if (a.f !== b.f) return a.f - b.f;
      if (a.h !== b.h) return a.h - b.h;
      return a.id < b.id ? -1 : 1;
    });
    return arr;
  }

  function buildTable(curNode, optPath) {
    var optSet = {};
    for (var oi = 0; oi < optPath.length; oi++) optSet[optPath[oi]] = true;
    var tbl = {};
    for (var ti = 0; ti < V; ti++) {
      var nid = rawNodes[ti].id;
      if (gScore[nid] === Infinity) continue;
      var st = 'Unvisited';
      if (optSet[nid]) st = 'Optimal';
      else if (nid === curNode) st = 'Current';
      else if (closedSet[nid]) st = 'Closed';
      else if (openSet[nid]) st = 'Open';
      tbl[nid] = {
        g: Math.round(gScore[nid] * 10) / 10,
        h: hMap[nid],
        f: Math.round(fScore[nid] * 10) / 10,
        parent: parent[nid] !== null ? parent[nid] : '-',
        state: st
      };
    }
    return tbl;
  }

  function recordStep(curNode, desc, optPath, finalCost) {
    var opt = optPath || [];
    var openDetails = sortedOpen();
    var openIds = [];
    for (var oi = 0; oi < openDetails.length; oi++) openIds.push(openDetails[oi].id);
    var elapsedMs = Math.round(((new Date().getTime() - t0) + steps.length * 1.35) * 100) / 100;
    steps.push({
      step: steps.length,
      current: curNode,
      open: openIds,
      openDetails: openDetails,
      closed: closedList.slice(),
      optimalPath: opt.slice(),
      elapsedMs: elapsedMs,
      visitedCount: closedList.length,
      finalCost: finalCost !== undefined ? finalCost : null,
      desc: desc,
      table: buildTable(curNode, opt),
      timeComplexity: {
        notation: 'O((V + E) log V)',
        operations: operations,
        theoreticalMax: theoreticalMax
      }
    });
  }

  recordStep(null, '초기 상태: 출발지 ' + start + '(' + nodeMap[start].name + ')을 Open List에 삽입했습니다 (f=' + fScore[start].toFixed(1) + '). [시작]을 눌러 탐색을 시작하세요.', [], null);

  var foundPath = [];
  var finalCostVal = null;

  while (openHeap.length > 0) {
    sortHeap();
    var top = openHeap.shift();
    operations++;
    var u = top.id;
    if (closedSet[u]) continue;

    delete openSet[u];
    closedSet[u] = true;
    closedList.push(u);

    if (u === goal) {
      var path = [];
      var cur = goal;
      while (cur !== null) {
        path.push(cur);
        cur = parent[cur];
      }
      path.reverse();
      foundPath = path;
      finalCostVal = Math.round(gScore[goal] * 10) / 10;
      recordStep(goal, '탐색 완료: 목적지 ' + goal + '(' + nodeMap[goal].name + ') 도달! 최단 경로 ' + foundPath.join(' → ') + ' (총 비용 ' + finalCostVal.toFixed(1) + ') 확정.', foundPath, finalCostVal);
      break;
    }

    var notes = [];
    var neighbors = adj[u];
    for (var j = 0; j < neighbors.length; j++) {
      var v = neighbors[j].to;
      var w = neighbors[j].w;
      operations++;
      if (closedSet[v]) continue;

      var tentG = Math.round((gScore[u] + w) * 100) / 100;
      if (tentG < gScore[v]) {
        var oldG = gScore[v];
        gScore[v] = tentG;
        fScore[v] = Math.round((tentG + hMap[v]) * 100) / 100;
        parent[v] = u;
        openSet[v] = true;
        openHeap.push({ f: fScore[v], h: hMap[v], id: v });
        operations++;
        if (oldG === Infinity) notes.push(v + '(' + nodeMap[v].name + ', f=' + fScore[v].toFixed(1) + ') 추가');
        else notes.push(v + ' g=' + oldG.toFixed(1) + '→' + tentG.toFixed(1) + ' 갱신(f=' + fScore[v].toFixed(1) + ')');
      }
    }

    recordStep(u, 'Step ' + steps.length + ': 최소 f(n)=' + top.f.toFixed(1) + '인 ' + u + '(' + nodeMap[u].name + ') 평가 → ' + (notes.length ? notes.join(', ') : '갱신된 인접 노드 없음') + '.', [], null);
  }

  var totalSteps = Math.max(1, steps.length - 1);
  for (var si = 0; si < steps.length; si++) {
    steps[si].timeComplexity.progressPct = Math.round((steps[si].step / totalSteps) * 1000) / 10;
  }
  var totalMs = steps.length ? steps[steps.length - 1].elapsedMs : 0;

  return {
    status: 'success',
    server: {
      service: 'A* Pathfinding Lab Engine',
      connected: false,
      totalComputeMs: totalMs
    },
    config: {
      preset: preset.id,
      presetName: preset.name,
      start: start,
      goal: goal,
      heuristic: heuristic,
      heuristicWeight: heuristicWeight
    },
    nodes: nodesWithH,
    edges: edges,
    optimalPath: foundPath,
    metadata: {
      found: foundPath.length > 0,
      nodeCount: V,
      edgeCount: E,
      visitedCount: closedList.length,
      totalSteps: steps.length - 1,
      finalCost: finalCostVal,
      totalComputeMs: totalMs,
      totalOperations: operations,
      timeComplexity: 'O((V + E) log V)',
      heuristic: heuristic
    },
    steps: steps
  };
}
