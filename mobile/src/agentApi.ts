export const server = (process.env.EXPO_PUBLIC_AGENT_URL || 'http://127.0.0.1:8765').replace(/\/+$/, '');
export const demoOnly = process.env.EXPO_PUBLIC_DEMO_ONLY === '1';
let accessToken = '';
let sessionVersion = 0;
export function setAccountCredential(value: string) {
  if (value !== accessToken) sessionVersion++;
  accessToken = value;
}
export type MatchBinding =
  | { role: string; key: string; method?: string; expires?: string }
  | { scene: string; topics: string[]; channel: string; window: { start: string; end: string } }
  | { excluded_scenes?: string[]; excluded_topics?: string[]; blocked_users?: string[];
      pause_new_through?: string; pause_all_through?: string; pause_new_until_resume?: boolean; pause_all_until_resume?: boolean };
export type Item = {
  id: string; text: string; evidence: string; kind: string; source: string; source_hint: string;
  time_hint: string; horizon: string; intent: string; binding?: MatchBinding | null;
  confirmed: boolean; match_allowed: boolean; report_id?: string; external_quote?: string;
  external_speaker?: 'author' | 'model' | 'quoted' | 'unknown' | null; external_marker?: string;
};
export type Sentence = { item_id: string; text: string };
export type ScreenshotMime = 'image/png' | 'image/jpeg' | 'image/webp';
export type Report = { id: string; filename?: string; source_label: string; scope: string; boundaries: string; read_allowed: boolean; method: string; created_at: string;
  input_kind?: 'report' | 'external_profile'; source_medium?: 'text' | 'screenshot' };
export type Profile = { version: number; items: Item[]; sentences: Sentence[]; reports: Report[]; model_available?: boolean };
export type Draft = { draft_id: string; version: number; changes: { item_id: string; after: Item | null }[]; sentences?: Sentence[]; report?: Report };
export type Result = Draft | { question: string };
export class AgentHttpError extends Error {
  readonly status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}
export function api<T>(path: string, body?: object, method = body ? 'POST' : 'GET') {
  return request<T>('/api/personal-agent' + path, body, method);
}
/** All drafts, picked bytes and permissions on a report screen belong to the account that opened it. */
export function openReportSession() {
  const opened = sessionVersion;
  function verifyAccount() {
    if (opened !== sessionVersion) throw new Error('账号已切换，请关闭此页面并重新打开个人报告。');
  }
  return {
    async api<T>(path: string, body?: object, method = body ? 'POST' : 'GET') {
      verifyAccount();
      const result = await api<T>(path, body, method);
      verifyAccount();
      return result;
    },
    async recognizeScreenshot(bytes: ArrayBuffer, mime: ScreenshotMime) {
      verifyAccount();
      const result = await request<{ text: string }>('/api/personal-agent/reports/screenshot-text?read_allowed=true', bytes, 'POST', accessToken, mime);
      verifyAccount();
      return result.text;
    },
  };
}
export async function request<T>(path: string, body?: object, method = body ? 'POST' : 'GET', credential = accessToken, contentType = 'application/json'): Promise<T> {
  if (demoOnly) throw new Error('现场体验只使用本机的虚构演示。');
  if (credential && !/^https:\/\/|^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/i.test(server)) throw new Error('服务账号需要 HTTPS 或本机回环连接。');
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 90000);
  try {
    let response: Response;
    try {
      response = await fetch(server + path, { method,
        headers: { ...(body ? { 'Content-Type': contentType } : {}), ...(credential ? { Authorization: 'Bearer ' + credential } : {}) },
        body: body instanceof ArrayBuffer ? body : body ? JSON.stringify(body) : undefined, signal: controller.signal });
    } catch {
      throw new Error('无法连接个人 Agent 服务，或请求已超时。请检查服务地址和手机连接。保存中断后，可重新读取画像核对版本。');
    }
    if (!response.ok) {
      const detail = (await response.json().catch(() => ({}))).detail;
      throw new AgentHttpError(response.status, typeof detail === 'string' ? detail : '服务未完成请求（' + response.status + '）。');
    }
    return response.status === 204 ? undefined as T : await response.json();
  } finally { clearTimeout(timeout); }
}

type ItemReview =
  | { confirmed: true; match_allowed: true; binding: MatchBinding }
  | { confirmed: boolean; match_allowed: false };
type Wording = Readonly<{ revision: number; text: string; purpose: 'recommendation'; audience: 'recommended_peer' }>;
export type PreviewProposal = Readonly<{ itemId: string; session: number; wording: Wording }>;
export type PreviewGrant = Readonly<{ itemId: string; id: string; session: number }>;

async function participantRequest<T>(path: string, body?: object, method?: string, expectedSession = sessionVersion): Promise<T> {
  if (!accessToken || expectedSession !== sessionVersion) throw new Error('请用当前服务账号重新读取授权。');
  const result = await request<T>(path, body, method, accessToken);
  if (expectedSession !== sessionVersion) throw new Error('账号已切换，请重新读取。');
  return result;
}

/** Use the version the person actually reviewed. The server rejects stale decisions. */
export function reviewItem(itemId: string, version: number, review: ItemReview) {
  return participantRequest<Profile>('/api/personal-agent/items/' + encodeURIComponent(itemId) + '/review',
    { ...review, version }, 'PUT');
}
export async function readPreviewProposal(itemId: string): Promise<PreviewProposal> {
  const session = sessionVersion;
  const wording = await participantRequest<Wording>('/me/items/' + encodeURIComponent(itemId) + '/preview');
  return { itemId, session, wording };
}
/** Call only after the person has approved the displayed wording, purpose and audience. */
export async function approvePreview({ itemId, wording, session }: PreviewProposal): Promise<PreviewGrant> {
  const grant = await participantRequest<{ id: string }>('/me/items/' + encodeURIComponent(itemId) + '/preview', wording, 'PUT', session);
  return { itemId, id: grant.id, session };
}
export async function listPreviewGrants(): Promise<PreviewGrant[]> {
  const session = sessionVersion;
  const grants = await participantRequest<{ id: string; field: string; source: string; permission: string; status: string; purpose: string; audience: string }[]>('/me/grants');
  return grants.filter(g => g.source === 'agent_item' && g.permission === 'disclosure' && g.status === 'active'
    && g.purpose === 'recommendation' && g.audience === 'recommended_peer')
    .map(g => ({ itemId: g.field, id: g.id, session }));
}
export function revokePreview(grant: PreviewGrant) {
  return participantRequest<void>('/me/grants/' + encodeURIComponent(grant.id), undefined, 'DELETE', grant.session);
}
