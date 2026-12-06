import { demo, importReport, initial, revise } from './model.mjs';

// Both fictional characters have checked the sample grants before the scene opens.
export function startScene() {
  let state = initial();
  for (const active of ['A','B']) {
    state = importReport({ ...state, active }, 'sample', '', {
      match: true, preview: true, alias: true, address: true,
    });
  }
  return { ...state, active: 'A' };
}
export function changeIntent(state) {
  return state.active === 'A' ? revise(state, 2, demo.comment) : state;
}
