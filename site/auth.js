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

  async function sendLink(email){
    const {error} = await sb.auth.signInWithOtp({email, options: {
      emailRedirectTo: new URL('account.html', location.href).href, shouldCreateUser: true}});
    if(error) throw error;
  }
  async function verifyCode(email, token){
    const {error} = await sb.auth.verifyOtp({email, token, type: 'email'});
    if(error) throw error;
    cached = null;
  }
  async function signOut(){ await sb.auth.signOut(); cached = null; }

  // "Sign in" / "Members" / "Account" link for the dashboard header, placed after #upd.
  async function headerLink(){
    if(!sb) return;
    const s = await state();
    const a = document.createElement('a');
    a.className = 'dlt-acct';
    a.href = 'account.html';
    a.textContent = !s.user ? 'Sign in' : s.admin ? 'Account · Admin' : s.member ? 'Account' : 'Account (pending)';
    const css = document.createElement('style');
    css.textContent = `.dlt-acct{font:600 14px/1 Inter,system-ui,sans-serif;color:#fff;text-decoration:none;border:1px solid rgba(255,255,255,.35);
      padding:8px 12px;border-radius:999px;white-space:nowrap}.dlt-acct:hover{border-color:#fff}
      .dlt-acct:focus-visible{outline:2px solid #fff;outline-offset:2px}`;
    document.head.appendChild(css);
    const upd = document.getElementById('upd');
    if(upd) upd.insertAdjacentElement('afterend', a); else document.querySelector('header .wrap, header')?.appendChild(a);
  }

  return {enabled, client: sb, config: C, state, memberJSON, sendLink, verifyCode, signOut, headerLink};
})();
