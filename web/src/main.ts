// Small client for the design-guidance agent: ask a question, see the answer, the tools the
// agent called, and the paragraphs it cited (click one to read it in full).

interface ToolCall { name: string; args: Record<string, unknown>; }
interface Source { id: string; ref: string; }
interface AskResult {
  answer: string;
  citations: string[];
  compliant: string;
  needs_review: boolean;
  tool_calls: ToolCall[];
  dropped_citations: string[];
  sources: Source[];
  steps: number;
  error: string | null;
}
interface Paragraph { id: string; ref: string; section: string; text: string; }

const $ = <T extends HTMLElement>(sel: string): T => {
  const el = document.querySelector<T>(sel);
  if (!el) throw new Error(`missing ${sel}`);
  return el;
};

function esc(s: string): string {
  return s.replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

async function showParagraph(id: string): Promise<void> {
  const r = await fetch(`/paragraph/${encodeURIComponent(id)}`);
  const p = (await r.json()) as Paragraph;
  $("#reader").innerHTML = `<h3>${esc(p.ref)}</h3><p class="sec">${esc(p.section)}</p><pre>${esc(p.text)}</pre>`;
}

function render(r: AskResult): void {
  const badge = r.compliant === "yes" ? "ok" : r.compliant === "no" ? "fail" : "neutral";
  const tools = r.tool_calls
    .map(t => `<li><code>${esc(t.name)}</code> <span>${esc(JSON.stringify(t.args))}</span></li>`).join("");
  const srcs = r.sources
    .map(s => `<li><a href="#" data-id="${esc(s.id)}">${esc(s.ref)}</a></li>`).join("");
  $("#out").innerHTML = `
    ${r.error ? `<p class="err">${esc(r.error)}</p>` : ""}
    <p class="badges"><span class="b ${badge}">compliant: ${esc(r.compliant)}</span>
      ${r.needs_review ? '<span class="b warn">needs human review</span>' : ""}</p>
    <div class="answer">${esc(r.answer)}</div>
    <h4>Sources</h4><ul class="src">${srcs || "<li>none</li>"}</ul>
    ${r.dropped_citations.length ? `<p class="err">Citations removed (not returned by any tool): ${esc(r.dropped_citations.join(", "))}</p>` : ""}
    <details><summary>${r.tool_calls.length} tool calls, ${r.steps} model turns</summary><ol>${tools}</ol></details>`;
  document.querySelectorAll<HTMLAnchorElement>("a[data-id]").forEach(a =>
    a.addEventListener("click", e => { e.preventDefault(); void showParagraph(a.dataset.id!); }));
}

async function ask(): Promise<void> {
  const q = $<HTMLTextAreaElement>("#q").value.trim();
  if (!q) return;
  const btn = $<HTMLButtonElement>("#go");
  btn.disabled = true;
  $("#out").innerHTML = "<p>Thinking…</p>";
  try {
    render(await post<AskResult>("/ask", { question: q }));
  } catch (e) {
    $("#out").innerHTML = `<p class="err">${esc(String(e))}</p>`;
  } finally {
    btn.disabled = false;
  }
}

$("#go").addEventListener("click", () => void ask());
document.querySelectorAll<HTMLButtonElement>("button.example").forEach(b =>
  b.addEventListener("click", () => { $<HTMLTextAreaElement>("#q").value = b.textContent ?? ""; void ask(); }));
