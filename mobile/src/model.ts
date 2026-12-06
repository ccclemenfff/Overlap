import demo from './demo.json';

export { demo };
export type Person = 'A' | 'B';
export type Response = 'pending' | 'accepted' | 'later' | 'declined';
export type Grant = 'match' | 'preview' | 'alias' | 'address';
export type Grants = Record<Grant, boolean>;
export type Revision = { before: string; after: string; comment: string };
export type Profile = {
  source: 'empty' | 'sample' | 'personal';
  lines: string[];
  version: number;
  lastEdit: Revision | null;
  grants: Grants;
};
export type State = {
  format: 1;
  active: Person;
  people: Record<Person, Profile>;
  replies: Record<Person, Response>;
};

export const other = (id: Person): Person => id === 'A' ? 'B' : 'A';
export const contact = (id: Person) => id === 'A' ? 'linhe@example.org' : 'zhouye@example.org';
export const noGrants = (): Grants => ({ match: false, preview: false, alias: false, address: false });
const empty = (): Profile => ({ source: 'empty', lines: [], version: 0, lastEdit: null, grants: noGrants() });
export const initial = (): State => ({
  format: 1, active: 'A', people: { A: empty(), B: empty() }, replies: { A: 'pending', B: 'pending' },
});

// The packaged opportunity only covers the exact reviewed fixture. Unknown text
// is private and cannot inherit the sample's permission, timing or rationale.
export function eligible(state: State) {
  return (['A', 'B'] as const).every(id => {
    const profile = state.people[id];
    const expected = [...demo.profiles[id].lines.slice(0, 2), demo.opened];
    return profile.source === 'sample' && profile.grants.match && profile.grants.preview
      && profile.lines.length === expected.length && expected.every((line, i) => profile.lines[i] === line);
  });
}

export function phase(state: State) {
  if (!eligible(state) || Object.values(state.replies).includes('declined')) return 'quiet';
  if (Object.values(state.replies).includes('later')) return 'later';
  if (Object.values(state.replies).every(r => r === 'accepted')) return 'connected';
  return 'offered';
}

function updateProfile(state: State, profile: Profile, invalidate: boolean): State {
  const replies = { ...state.replies };
  if (invalidate) {
    for (const id of ['A', 'B'] as const) if (replies[id] === 'accepted') replies[id] = 'pending';
  }
  return { ...state, people: { ...state.people, [state.active]: profile }, replies };
}

export function splitText(text: string) {
  const lines = text.trim().match(/[^。！？\n]+[。！？]*|[。！？]+/gu)?.map(x => x.trim()).filter(Boolean) ?? [];
  if (!lines.some(x => /[\p{L}\p{N}]/u.test(x))) throw new Error('请先输入一段有内容的文字。');
  if (text.length > 16000) throw new Error('每次最多可导入 16,000 字，请分段整理。');
  return lines;
}

export function importReport(state: State, source: 'sample' | 'personal', text: string, grants: Grants): State {
  const lines = source === 'sample' ? [...demo.profiles[state.active].lines] : splitText(text);
  return updateProfile(state, { source, lines, version: state.people[state.active].version + 1,
    grants: source === 'sample' ? { ...grants } : noGrants(), lastEdit: null }, true);
}

export function revise(state: State, index: number | null, comment: string): State {
  const profile = state.people[state.active];
  if (!profile.lines.length || (index !== null && !profile.lines[index])) throw new Error('请重新选择要修改的句子。');
  const text = comment.trim();
  const replacement = splitText(text);
  // One documented offline example has a prepared response. All other
  // corrections use the user's exact replacement text after preview.
  const after = profile.source === 'sample' && text === demo.comment ? [demo.opened] : replacement;
  const before = index === null ? profile.lines.join('\n') : profile.lines[index];
  const lines = [...profile.lines];
  lines.splice(index ?? 0, index === null ? lines.length : 1, ...after);
  if (lines.join('\n').length > 16000) throw new Error('整篇画像最多支持 16,000 字。');
  return updateProfile(state, { ...profile, lines, version: profile.version + 1,
    lastEdit: { before, after: after.join('\n'), comment: text } }, true);
}

export function setGrant(state: State, key: Grant, value: boolean) {
  const p = state.people[state.active];
  if (p.source !== 'sample' || p.grants[key] === value) return state;
  return updateProfile(state, { ...p, grants: { ...p.grants, [key]: value } }, key === 'match' || key === 'preview');
}
export const forget = (state: State) => updateProfile(state, empty(), true);
export function respond(state: State, reply: Response): State {
  const stage = phase(state);
  if (stage === 'quiet' || stage === 'connected') return state;
  if (stage === 'later' && !(state.replies[state.active] === 'later' && reply === 'pending')) return state;
  return { ...state, replies: { ...state.replies, [state.active]: reply } };
}
export function disclosure(state: State, owner: Person) {
  if (phase(state) !== 'connected') return [];
  const grants = state.people[owner].grants;
  return [grants.alias && demo.profiles[owner].name, grants.address && contact(owner)].filter((v): v is string => !!v);
}
