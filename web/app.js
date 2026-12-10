
/* ---------------------------------------------------------------------------
   0. 공통 도구 · 화면 상태
   --------------------------------------------------------------------------- */

const $ = (id) => document.getElementById(id);

// 화면 상태 (페이지 하나에 하나)
//   query     지금 검색어 (의미 후보를 받은 검색어. 준비를 시작할 때 서버에 다시 보낸다)
//   sessionId 질문을 보낼 세션 id. 서버가 "질문 받을 준비 됨"을 알려 주면 채워진다
//   jobId     지금 보고 있는 준비 작업 id. 새 검색어를 넣으면 바뀌어서, 이전 작업 확인(poll)은 멈춘다
//   ready     질문을 받을 수 있게 되면 세션 id로 풀리는 약속(Promise). DB에 저장된 기사가 있으면 준비 중에,
//             없으면 3번 과정이 모두 끝난 뒤에 풀린다. 준비 중에 적은 질문은 이것을 기다렸다가 보낸다
//   fresh     3번 과정(수집 · 필터링 · 인덱싱 · 이미지 글자 읽기)이 모두 끝나 새 기사까지 들어가면 풀리는 약속.
//             먼저 답하는 중에 "DB에 근거 없음"이 온 질문은 이것을 기다렸다가 다시 묻는다
//   chain     질문을 입력 순서대로 하나씩 보낸다. 새 기사를 기다리는 질문은 나중에 다시 보낸다.
const state = { query: "", sessionId: null, jobId: null, ready: null, fresh: null, chain: Promise.resolve() };

// 외부에서 resolve와 reject를 호출할 수 있는 Promise를 만든다
function deferred() {
  let resolve, reject;
  const p = new Promise((res, rej) => { resolve = res; reject = rej; });
  p.catch(() => {});                  // 아무도 기다리지 않을 때 실패가 콘솔 오류로 남지 않게
  p.resolve = resolve; p.reject = reject;
  return p;
}

// 새 준비를 시작할 때마다 대기 상태와 질문 대기열을 초기화한다.
function newReady() {
  state.ready = deferred();
  state.fresh = deferred();
  state.chain = Promise.resolve();
  state.sessionId = null;
}

// 준비가 실패하면 아직 ready나 fresh를 기다리는 질문에 오류를 전달한다.
function failReady(err) {
  state.ready.reject(err);
  state.fresh.reject(err);
}

// 요청 본문이 있으면 JSON으로 POST하고, 없으면 GET한다. 실패하면 서버 오류 메시지를 전달한다.
async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;   // FastAPI 오류: 문자열이거나, 입력 검사 실패면 [{msg: …}] 목록
    throw new Error(typeof d === "string" ? d : (Array.isArray(d) ? d.map(x => x.msg).join(", ") : `오류 ${res.status}`));
  }
  return data;
}

// 서버에서 받은 텍스트를 HTML에 넣기 전에 특수문자를 이스케이프한다.
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// busy는 로딩 표시와 문구를, setStatus는 상태 문구만 보여 준다.
const busy = (el, text) => { el.className = "status"; el.innerHTML = `<span class="spinner"></span> ${esc(text)}`; };
const setStatus = (el, text, kind = "") => { el.className = "status " + kind; el.textContent = text; };

// 페이지를 떠나거나 새 검색·준비를 시작하면 서버에 이전 작업과 세션을 해제를 요청한다.
// 수집한 기사는 DB에 남는다.
function release() {
  if (!state.jobId && !state.sessionId) return;
  const body = JSON.stringify({ job_id: state.jobId || "", session_id: state.sessionId || "" });
  navigator.sendBeacon("/api/leave", new Blob([body], { type: "application/json" }));
  state.jobId = null; state.sessionId = null;
}
window.addEventListener("pagehide", release);

// 페이지를 열면 서버의 LLM 모델 이름을 표시
api("/api/info").then(i => {
  $("info").textContent = `LLM 모델: ${i.chat_model}`;
}).catch(() => {});


/* ---------------------------------------------------------------------------
   1. 검색어 → 의미 후보 찾기
   --------------------------------------------------------------------------- */

$("f-query").addEventListener("submit", async (e) => {
  e.preventDefault();                 // 폼 기본 동작(페이지 새로고침) 막기
  const query = $("query").value.trim();
  if (!query) return;
  release();                          // 이전 검색어의 작업 · 대화는 서버에서 지운다 (jobId도 비워서 확인을 멈춘다)
  state.query = query; state.sessionId = null; state.jobId = null;
  // 새 검색을 시작하면 이전 결과 카드를 숨긴다.
  ["c-sense", "c-job", "c-hot", "c-qa"].forEach(id => $(id).classList.add("hidden"));
  $("b-query").disabled = true;       // 기다리는 동안 버튼을 두 번 누르지 않게
  busy($("s-query"), "의미 후보를 찾는 중…");
  try {
    const r = await api("/api/senses", { query });
    setStatus($("s-query"), "");
    renderSenses(r);
  } catch (err) {
    setStatus($("s-query"), err.message, "err");
  } finally { $("b-query").disabled = false; }
});

// 첫 번째 의미 후보를 기본으로 선택한다. 후보가 없으면 '기타'를 선택한다.
function renderSenses(r) {
  $("sense-src").textContent = r.senses.length
    ? (r.senses.length === 1 ? "후보가 하나라 미리 골라 두었습니다." : "")
    : "의미 후보를 만들지 못했습니다. 찾고 싶은 대상을 직접 설명해 주세요.";
  const items = r.senses.map((s, i) => `
    <label class="sense"><input type="radio" name="sense" value="${i}" ${i === 0 ? "checked" : ""}>
      <span class="name">${esc(s.name)}</span>
      <div class="def">${esc(s.definition)}</div>
      <div class="tags">${[...s.aliases.map(a => "별칭 " + a), ...s.related_terms].map(t => `<span class="tag">${esc(t)}</span>`).join("")}</div>
    </label>`);
  items.push(`<label class="sense"><input type="radio" name="sense" value="custom" ${r.senses.length ? "" : "checked"}>
      <span class="name">기타 (직접 입력)</span></label>`);
  $("senses").innerHTML = items.join("");
  // "기타"를 선택했을 때만 설명 입력칸을 표시한다.
  const sync = () => $("custom-box").classList.toggle("hidden",
    document.querySelector("input[name=sense]:checked")?.value !== "custom");
  $("senses").querySelectorAll("input").forEach(el => el.addEventListener("change", sync));
  sync();
  $("c-sense").classList.remove("hidden");
}


/* ---------------------------------------------------------------------------
   2. 의미 선택 → 준비 작업 시작  ([이 의미로 뉴스 모으기] 버튼, 2번 카드)
   --------------------------------------------------------------------------- */

$("f-sense").addEventListener("submit", async (e) => {
  e.preventDefault();
  // 선택값은 후보 번호 또는 직접 입력을 뜻하는 "custom"이다.
  const v = document.querySelector("input[name=sense]:checked")?.value;
  const body = {
    query: state.query, period_days: Number($("days").value), max_articles: Number($("maxn").value),
    sense_index: v === "custom" ? null : Number(v), custom_description: v === "custom" ? $("custom").value : "",
  };
  // "기타"인데 설명을 안 적었으면 보내지 않고 입력칸으로 커서를 옮긴다
  if (v === "custom" && !body.custom_description.trim()) { $("custom").focus(); return; }
  $("b-sense").disabled = true;
  $("c-job").classList.remove("hidden");
  $("log").textContent = "";
  busy($("s-job"), "작업을 시작하는 중…");
  release();                          // 같은 검색어로 다시 준비하면 이전 작업 · 대화는 서버에서 지운다
  // 질문 칸은 준비가 끝나기 전부터 연다: DB에 저장된 기사가 있으면 바로, 없으면 3번 과정이 끝나는 대로 차례로 답한다
  newReady();
  $("chat").innerHTML = "";
  $("qa-label").textContent = "";
  $("qa-note").textContent = "DB에 저장된 기사가 있는지 확인하는 중… 질문은 지금 적어 두어도 됩니다.";
  $("c-qa").classList.remove("hidden");
  // 많이 보도된 기사 카드는 먼저 열고, 준비가 끝나면 결과를 채운다.
  $("hot").innerHTML = `<div class="muted">⏳ 뉴스 준비가 끝나면 같은 내용을 다룬 기사가 많은 순서로 보여 드립니다.</div>`;
  $("c-hot").classList.remove("hidden");
  try {
    const { job_id, label } = await api("/api/prepare", body);
    state.jobId = job_id;
    $("qa-label").textContent = label;
    poll(job_id);                     // 이제부터 진행 상황을 몇 초마다 확인한다
  } catch (err) {
    setStatus($("s-job"), err.message, "err");
    $("b-sense").disabled = false;
    failReady(err);                   // 적어 둔 질문에 "답할 수 없습니다"를 띄운다
    hotFailed();
  }
});

function hotFailed() {
  $("hot").innerHTML = `<div class="status err">뉴스 준비에 실패해 보여 드릴 기사가 없습니다.</div>`;
}


/* ---------------------------------------------------------------------------
   3. 진행 상황 확인  (3번 카드, 서버의 준비 작업을 몇 초마다 확인)
   --------------------------------------------------------------------------- */

// session_id가 생기면 질문을 보낼 수 있다.
// DB 모드에서는 basis.stage가 "fresh"가 되면 새 기사까지 반영된 상태다.
async function poll(jobId) {
  if (jobId !== state.jobId) return;          // 새 검색어·새 준비를 시작했으면 이전 작업은 더 보지 않는다
  try {
    const j = await api(`/api/jobs/${jobId}`);
    if (jobId !== state.jobId) return;        // 기다리는 사이에 새 작업이 시작된 경우
    $("log").textContent = j.logs.join("\n");
    $("log").scrollTop = $("log").scrollHeight; // 로그는 항상 최신이 보이게
    const early = j.basis && j.basis.stage === "db";   // DB에 저장해 둔 기사로 먼저 답하는 중
    // 메모리 모드는 basis가 없으므로 세션이 열리면 새 기사 준비가 끝난 것으로 본다.
    const fresh = j.basis ? j.basis.stage === "fresh" : !!j.session_id;
    // 세션이 처음 열리면 대기 중인 질문 처리를 시작한다.
    if (j.session_id && state.sessionId !== j.session_id) {
      state.sessionId = j.session_id;
      $("qa-label").textContent = j.label;
      state.ready.resolve(j.session_id);
      $("question").focus();
    }
    if (fresh) state.fresh.resolve();         // 새 기사까지 들어감: "근거 없음"으로 미룬 질문을 다시 묻는다
    $("qa-note").textContent = fresh ? ""
      : early ? `${j.db_collected ? j.db_collected + "까지 수집한" : "DB에 저장된"} 기사로 먼저 답합니다. 새 기사 수집 · 정리가 끝나면 그 기사까지 넣어 답합니다.`
      : j.db_articles === 0 ? "DB에 저장된 관련 기사가 없어서, 새 기사를 모아 저장한 뒤에 답합니다. 질문은 지금 적어 두어도 됩니다."
      : $("qa-note").textContent;
    if (j.status === "running") {
      busy($("s-job"), early
        ? "새 기사를 모으는 중… 그동안 DB에 저장된 기사로 먼저 답합니다."
        : "처리 중… 기사 수에 따라 몇 분 걸릴 수 있습니다. 그동안 아래에서 질문을 적어 둘 수 있어요.");
      setTimeout(() => poll(jobId), 1500);
      return;
    }
    $("b-sense").disabled = false;            // 준비가 끝났으니(완료든 실패든) 다시 준비할 수 있게
    if (j.status === "done") {
      renderHot(j);                            // 많이 보도된 기사 Top 5 (준비 완료 뒤 서버가 이어서 만든다)
      const took = `준비 완료 · ${j.elapsed}초`;
      // 이미지 속 글자 읽기도 준비 완료 뒤 서버에서 이어서 한다. 이게 끝나야 새 기사 기준으로 답한다 → 끝날 때까지 가끔 확인
      const after = early ? "새 기사까지 넣어 답합니다" : "질문에 답합니다";
      if (!fresh) {
        busy($("s-job"), j.images === "running"
          ? `${took} · 이미지 속 글자를 읽는 중… 끝나면 ${after}.`
          : `${took} · 마무리하는 중…`);
        if (!j.session_id) $("qa-note").textContent = "이미지 속 글자 읽기가 끝나면 답합니다. 질문은 지금 적어 두어도 됩니다.";
      } else {
        setStatus($("s-job"), j.images === "done" ? `${took} · 이미지 속 글자까지 반영됨 · 이제 질문할 수 있습니다` : `${took} · 이제 질문할 수 있습니다`, "ok");
      }
      if (j.hot === "running") setTimeout(() => poll(jobId), 1000);
      else if (!fresh) setTimeout(() => poll(jobId), 3000);
    } else {
      const msg = j.error || "작업이 실패했습니다.";
      setStatus($("s-job"), msg, "err");
      $("qa-note").textContent = early
        ? "새 기사 준비에 실패했습니다. 질문은 DB에 저장된 기사로만 답합니다."
        : "뉴스 준비에 실패해 질문에 답할 수 없습니다. 의미·기간을 바꿔 다시 준비해 주세요.";
      failReady(new Error(msg));               // 적어 둔 질문에 "답할 수 없습니다"를 띄운다 (먼저 답하던 세션은 그대로)
      hotFailed();
    }
  } catch (err) {                              // 서버에 연결이 안 되는 경우 등
    setStatus($("s-job"), err.message, "err");
    $("b-sense").disabled = false;
    failReady(err);
    hotFailed();
  }
}


/* ---------------------------------------------------------------------------
   ★. 많이 보도된 기사 Top 5  (3번과 4번 카드 사이)
   --------------------------------------------------------------------------- */

// 중복 보도가 많은 기사부터 표시한다. 요약은 묶인 기사들의 공통 문장을 사용한다.
function renderHot(j) {
  $("c-hot").classList.remove("hidden");
  if (j.hot === "running") {
    $("hot").innerHTML = `<div class="status"><span class="spinner"></span> 많이 보도된 기사를 정리하는 중…</div>`;
  } else if (j.hot === "error") {
    $("hot").innerHTML = `<div class="status err">많이 보도된 기사를 정리하지 못했습니다. 질문은 그대로 할 수 있습니다.</div>`;
  } else if (!j.hot_articles.length) {
    $("hot").innerHTML = `<div class="muted">같은 내용을 다룬 기사(중복)가 없어 보여 드릴 기사가 없습니다.</div>`;
  } else {
    $("hot").innerHTML = `<ol class="hot">` + j.hot_articles.map((h, i) => `
      <li><span class="rank">${i + 1}</span>
        <div><a href="${esc(h.link)}" target="_blank" rel="noopener">${esc(h.title)}</a>
          ${h.summary ? `<div class="sum">${esc(h.summary)}</div>` : ""}
          <div class="meta">${esc(h.press)}${h.pub_date ? " · " + esc(h.pub_date) : ""} ·
            ${similarToggle(h)}</div></div></li>`).join("") + `</ol>`;
  }
}

// 비슷한 기사 목록은 펼쳐 볼 수 있다. 목록이 없으면 건수만 표시한다.
function similarToggle(h) {
  const label = `<span class="dup">비슷한 기사 ${h.duplicates}건</span>`;
  const items = h.similar || [];
  if (!items.length) return label;
  const li = items.map(s => `<li><a href="${esc(s.link)}" target="_blank" rel="noopener">${esc(s.title)}</a>
      <span class="muted">· ${esc(s.press)}${s.pub_date ? " · " + esc(s.pub_date) : ""}</span></li>`).join("");
  return `<details><summary>${label}</summary><ul class="similar">${li}</ul></details>`;
}


/* ---------------------------------------------------------------------------
   4. 질문 · 답변  ([질문] 버튼, 4번 카드)
   --------------------------------------------------------------------------- */

$("f-ask").addEventListener("submit", (e) => {
  e.preventDefault();
  const question = $("question").value.trim();
  if (!question || !state.ready) return;      // 아직 준비를 시작하지 않았으면 받지 않는다
  $("question").value = "";
  enqueueQuestion(question);
  $("question").focus();                      // 바로 다음 질문을 적을 수 있게
});

// 질문과 답변 말풍선을 추가하고, 질문을 대기열에 넣는다.
function enqueueQuestion(question) {
  const q = document.createElement("div"); q.className = "q"; q.textContent = question;
  const a = document.createElement("div"); a.className = "a waiting";
  a.innerHTML = state.sessionId ? `<span class="spinner"></span> 차례를 기다리는 중…`
                                : `⏳ 답할 수 있게 되면 차례로 답합니다.`;
  $("chat").append(q, a);
  a.scrollIntoView({ behavior: "smooth", block: "nearest" });
  // 새 준비 작업과 섞이지 않도록 질문을 입력한 시점의 ready와 fresh를 보관한다.
  const ready = state.ready, fresh = state.fresh;
  state.chain = state.chain.then(async () => {
    let sessionId;
    try { sessionId = await ready; }
    catch (err) { cannotAnswer(a, err); return; }
    if (await askStream(sessionId, question, a) === "wait") holdUntilFresh(fresh, sessionId, question, a);
  });
}

function cannotAnswer(a, err) {
  a.className = "a";
  a.innerHTML = `<span class="status err">답할 수 없습니다: ${esc(err.message)}</span>`;
}

// 기존 기사에 근거가 없으면 다른 질문을 먼저 처리하고, 새 기사 반영 후 이 질문을 대기열 끝에 다시 넣는다.
function holdUntilFresh(fresh, sessionId, question, a) {
  fresh.then(() => {
    if (fresh !== state.fresh) return;          // 그 사이 새 준비를 시작했다 → 이전 질문은 버린다
    state.chain = state.chain.then(() => askStream(sessionId, question, a));
  }, (err) => cannotAnswer(a, err));
}

// 답변 속 기사 번호를 강조해 출처 목록과 대조하기 쉽게 한다.
const citeHtml = (text) => esc(text).replace(/\(기사\s*\d+(?:\s*,\s*\d+)*\)/g, m => `<span class="cite">${m}</span>`);

// 답변 위에 기존 DB 기사 기준인지, 새 기사까지 반영한 답변인지 표시한다.
function basisHtml(b) {
  if (!b || !b.note) return "";
  return `<div class="basis ${b.stage === "db" ? "db" : "fresh"}">${esc(b.note)}</div>`;
}

// 답변 스트림은 한 줄에 JSON 이벤트 하나를 보낸다.
// wait는 새 기사 반영 후 같은 질문을 다시 보내라는 뜻이다.
async function askStream(sessionId, question, a) {
  a.className = "a waiting";
  a.innerHTML = `<span class="spinner"></span> 근거를 찾고 답변을 만드는 중…`;
  try {
    const res = await fetch("/api/ask/stream", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, question }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(typeof data.detail === "string" ? data.detail : `오류 ${res.status}`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    // 네트워크 조각이 JSON 한 줄 중간에서 끊길 수 있어 줄바꿈까지 버퍼에 모은다.
    let buf = "", text = "", top = "", finished = false;
    while (!finished) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {   // 완성된 줄마다 하나씩 처리
        const line = buf.slice(0, nl).trim(); buf = buf.slice(nl + 1);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.type === "basis") {
          top = basisHtml(ev);
        } else if (ev.type === "token") {
          text += ev.text;
          a.className = "a";
          a.innerHTML = top + citeHtml(text) + `<span class="caret"></span>`;
        } else if (ev.type === "done") {
          a.className = "a";
          a.innerHTML = basisHtml(ev.basis) + citeHtml(ev.answer) + renderSources(ev);
          finished = true;
        } else if (ev.type === "wait") {
          a.className = "a waiting";
          a.innerHTML = `⏳ ${esc(ev.message)}`;
          return "wait";
        } else if (ev.type === "error") {
          throw new Error(ev.message);
        }
      }
    }
    if (!finished) throw new Error("답변 연결이 끊겼습니다. 다시 질문해 주세요.");
  } catch (err) {
    a.className = "a";
    a.innerHTML = `<span class="status err">${esc(err.message)}</span>`;
  }
}

// n은 답변에 표시된 기사 번호, unused는 검색됐지만 인용되지 않은 기사 수
function renderSources(r) {
  if (!r.sources.length) return `<div class="srcs muted">출처: 관련성 있는 기사를 찾지 못해 이번 답변에는 뉴스 출처가 없습니다.</div>`;
  const li = r.sources.map(s => `<li>[${s.n}] <a href="${esc(s.link)}" target="_blank" rel="noopener">${esc(s.title)}</a>
    <span class="muted">· ${esc(s.press)}${s.pub_date ? " · " + esc(s.pub_date) : ""}${s.kind ? " · " + esc(s.kind) : ""}</span></li>`).join("");
  const extra = r.unused > 0 ? `<div class="muted">검색은 됐지만 답변에 쓰이지 않은 기사 ${r.unused}건은 뺐습니다.</div>` : "";
  return `<div class="srcs">출처<ol>${li}</ol>${extra}</div>`;
}
