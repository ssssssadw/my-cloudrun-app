/**
 * NovelCraft — Google Apps Script Bridge (Code.gs)
 * Google Cloud Run(FastAPI) 경량 HTTP API 브리지 + gas-url-sync 웹훅 지원
 */

var DEFAULT_CLOUD_RUN_URL = 'http://localhost:8080';

function getApiBaseUrl_() {
  var props = PropertiesService.getScriptProperties();
  return props.getProperty('CLOUD_RUN_URL') || props.getProperty('FASTAPI_URL') || DEFAULT_CLOUD_RUN_URL;
}

function doGet(e) {
  return HtmlService.createHtmlOutputFromFile('index')
    .setTitle('NovelCraft — 웹소설 올인원 창작 플랫폼')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL)
    .addMetaTag('viewport', 'width=device-width, initial-scale=1.0');
}

/**
 * GitHub Actions(gas-url-sync) 웹훅: 배포된 Cloud Run URL 자동 등록
 */
function doPost(e) {
  try {
    var data = JSON.parse(e.postData.contents);
    var url = data.serviceUrl || data.url;
    if (url) {
      PropertiesService.getScriptProperties().setProperty('CLOUD_RUN_URL', url);
      return ContentService
        .createTextOutput(JSON.stringify({ status: 'ok', url: url }))
        .setMimeType(ContentService.MimeType.JSON);
    }
    return ContentService
      .createTextOutput(JSON.stringify({ status: 'error', message: 'serviceUrl required' }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService
      .createTextOutput(JSON.stringify({ status: 'error', message: err.toString() }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

/**
 * 현재 로그인된 Google 계정 이메일 반환 (관리자 인증 보조용)
 */
function getActiveUserEmail() {
  try {
    return Session.getActiveUser().getEmail() || '';
  } catch (e) {
    return '';
  }
}

/**
 * 경량 HTTP 프록시: Cloud Run FastAPI 엔드포인트 호출
 * HTTP 상태 코드(200, 403 등)와 JSON 응답을 그대로 클라이언트에 전달
 */
function apiProxy(method, path, payload, extraHeaders) {
  var baseUrl = getApiBaseUrl_();
  var url = baseUrl + path;
  var opts = {
    method: (method || 'get').toLowerCase(),
    muteHttpExceptions: true,
    headers: extraHeaders || {}
  };
  if (payload !== null && payload !== undefined && opts.method !== 'get') {
    opts.contentType = 'application/json';
    opts.payload = JSON.stringify(payload);
  }

  try {
    var res = UrlFetchApp.fetch(url, opts);
    var code = res.getResponseCode();
    var text = res.getContentText();
    var parsed = null;
    try {
      parsed = JSON.parse(text);
    } catch (e) {
      parsed = { raw: text };
    }
    return {
      ok: code >= 200 && code < 300,
      statusCode: code,
      endpoint: baseUrl,
      data: parsed
    };
  } catch (err) {
    return {
      ok: false,
      statusCode: 0,
      endpoint: baseUrl,
      offline: true,
      error: err.toString()
    };
  }
}
