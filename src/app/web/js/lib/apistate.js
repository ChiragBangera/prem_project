// What a page's data is at each step of a request (see useApi in api.js). `own` says whether the data answers the question being asked, or is
// the previous one's, kept on screen while the new answer loads. If that answer never comes, only data of its own may stay: the last league's
// numbers under the new league's name would be wrong, and would hide the page that says why there is nothing.

export const landed = (key, data, { stale = false } = {}) => ({ data, own: true, error: null, loading: false, refetching: stale, restored: stale, key });

export function asking(state, key, { hit = null, previous = null } = {}) {
  const data = hit ? hit.data : previous;
  return { data, own: Boolean(hit) || (state.key === key && Boolean(state.own)), error: null, loading: !hit && !previous, refetching: Boolean(hit || previous), restored: false, key };
}

export const failed = (state, key, error) => ({ data: state.own ? state.data : null, own: Boolean(state.own), error, loading: false, refetching: false, restored: false, key });
