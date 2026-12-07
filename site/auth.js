/* Members area: sign-in state and members-only data (Supabase).
 *
 * window.SNOW_CONFIG comes from config.js, which "Publish dashboard" writes from
 * the SUPABASE_URL / SUPABASE_ANON_KEY repository variables. With no settings
 * the login is off and every page behaves as a fully open dashboard.
 *
 * The detailed forecasts sit in the private Supabase bucket "members". Supabase
 * only hands them to a signed-in person whose profile has member access
 * (row level security, see supabase/schema.sql), so hiding things in this
 * file is never what protects them.
 */
window.DLT = (() => {
  const C = window.SNOW_CONFIG || {};
  const enabled = !!(C.supabaseUrl && C.supabaseAnonKey && window.supabase?.createClient);
  const sb = enabled ? window.supabase.createClient(C.supabaseUrl, C.supabaseAnonKey, {
    // implicit flow: the emailed link works even when it opens in a different
    // browser than the one that asked for it (common with phone mail apps)
    auth: {persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, flowType: 'implicit'}
  }) : null;
  let cached = null;

  async function state(fresh){
    if(!sb) return {enabled: false};
    if(cached && !fresh) return cached;
    const {data: {session}} = await sb.auth.getSession();
    if(!session){ cached = {enabled: true, user: null}; return cached; }
    const {data: profile, error} = await sb.from('profiles').select('*').eq('id', session.user.id).maybeSingle();
    if(error) console.error('Could not read the member profile:', error);
    const role = profile?.role || (error ? 'error' : 'pending');
    const expired = !!(profile?.access_until && new Date(profile.access_until) < new Date());
    cached = {enabled: true, session, user: session.user, profile, role, expired,
              member: (role === 'member' || role === 'admin') && !expired, admin: role === 'admin'};
    sb.rpc('touch_last_seen').then(() => {}, () => {});
    return cached;
  }

  // One file from the private "members" bucket, e.g. 'summary.json' or 'areas/golden.json'.
  async function memberJSON(path){
    const s = await state();
    const r = await fetch(`${C.supabaseUrl}/storage/v1/object/authenticated/members/${path}`, {
      cache: 'no-cache', headers: {Authorization: 'Bearer ' + s.session.access_token, apikey: C.supabaseAnonKey}});
    if(!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
    return r.json();
  }

  // Opened from a phone home-screen icon rather than a browser tab. On iPhone
  // such an app keeps its own storage, apart from Safari: an emailed link opens
  // in Safari and signs in Safari only, so in the app riders type the code.
  const standalone = () => !!(navigator.standalone || window.matchMedia?.('(display-mode: standalone)').matches);

  // The address a code was just sent to, kept for an hour (as long as the code
  // lasts) so the "type the code" step is still there when the rider switches
  // to their mail app and back, even if the phone reloads the page meanwhile.
  const PENDING = 'dlt-pending-signin', PENDING_MS = 60 * 60 * 1000;
  function pendingEmail(){
    try {
      const p = JSON.parse(localStorage.getItem(PENDING) || 'null');
      if(p?.email && Date.now() - p.at < PENDING_MS) return p.email;
      localStorage.removeItem(PENDING);
    } catch(e) {}
    return null;
  }
  function setPending(email){
    try { email ? localStorage.setItem(PENDING, JSON.stringify({email, at: Date.now()})) : localStorage.removeItem(PENDING); } catch(e) {}
  }

  async function sendLink(email){
    const {error} = await sb.auth.signInWithOtp({email, options: {
      emailRedirectTo: new URL('account.html', location.href).href, shouldCreateUser: true}});
    if(error) throw error;
    setPending(email);
  }
  async function verifyCode(email, token){
    // New riders get the "Confirm signup" email, returning riders "Magic Link";
    // both carry the same kind of code, which type 'email' accepts.
    const {error} = await sb.auth.verifyOtp({email, token, type: 'email'});
    if(error) throw error;
    setPending(null);
    cached = null;
  }
  async function signOut(){ await sb.auth.signOut(); cached = null; }

  // Header actions, placed after #upd: a "Sign up free" prompt (signed-out
  // visitors only), a Feedback button (see feedback.js) and the account link.
  async function headerLink(){
    if(!sb) return;
    const s = await state();
    const bar = document.createElement('div');
    bar.className = 'dlt-bar';
    bar.innerHTML = (!s.user ? `<a class="dlt-join" href="account.html" data-goatcounter-click="join-prompt">
        <span class="dlt-free">Free</span><span class="dlt-jt"><b>Sign up</b> for the long-range forecast<span class="dlt-more">: next week, this month &amp; beyond</span></span><span class="dlt-arr" aria-hidden="true">→</span></a>` : '')
      + `<button type="button" class="dlt-acct dlt-fb" data-feedback>Feedback</button>`
      + `<a class="dlt-acct" href="account.html">${!s.user ? 'Sign in' : s.admin ? 'Account · Admin' : s.member ? 'Account' : 'Account (pending)'}</a>`;
    const css = document.createElement('style');
    css.textContent = `.dlt-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end}
      .dlt-acct{font:600 14px/1 Inter,system-ui,sans-serif;color:#fff;text-decoration:none;border:1px solid rgba(255,255,255,.35);background:transparent;
      padding:8px 12px;border-radius:999px;white-space:nowrap;cursor:pointer}.dlt-acct:hover{border-color:#fff}
      .dlt-acct:focus-visible,.dlt-join:focus-visible{outline:2px solid #fff;outline-offset:2px}
      .dlt-join{display:inline-flex;align-items:center;gap:9px;color:#fff;text-decoration:none;font:500 14px/1.2 Inter,system-ui,sans-serif;
        background:linear-gradient(90deg,rgba(254,105,42,.28),rgba(254,105,42,.12));border:1px solid #fe692a;border-radius:999px;padding:5px 14px 5px 5px;
        box-shadow:0 0 18px rgba(254,105,42,.45)}
      .dlt-join:hover{background:rgba(254,105,42,.4)}
      .dlt-join b{font-weight:700}
      .dlt-free{font:800 15px/1 'Barlow Condensed',sans-serif;letter-spacing:.12em;text-transform:uppercase;background:#fe692a;color:#fff;border-radius:999px;padding:6px 10px 5px;
        animation:dlt-pulse 2.4s ease-in-out infinite}
      .dlt-arr{font-weight:700;color:#fe692a;transition:transform .2s}.dlt-join:hover .dlt-arr{transform:translateX(3px)}
      @keyframes dlt-pulse{0%,100%{box-shadow:0 0 0 0 rgba(254,105,42,.7)}50%{box-shadow:0 0 0 6px rgba(254,105,42,0)}}
      @media(prefers-reduced-motion:reduce){.dlt-free{animation:none}}
      @media(max-width:1000px){.dlt-more{display:none}}
      @media(max-width:600px){.dlt-bar{width:100%;justify-content:flex-start}.dlt-join{width:100%;justify-content:flex-start}.dlt-arr{margin-left:auto}}`;
    document.head.appendChild(css);
    const upd = document.getElementById('upd');
    if(upd) upd.insertAdjacentElement('afterend', bar); else document.querySelector('header .wrap, header')?.appendChild(bar);
    window.DLTFeedback?.wire();
  }

  return {enabled, client: sb, config: C, state, memberJSON, sendLink, verifyCode, signOut, headerLink,
          standalone, pendingEmail, setPending};
})();
