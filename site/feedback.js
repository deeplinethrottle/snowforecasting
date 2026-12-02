/* Feedback form: any element with data-feedback opens a short form in a dialog.
 *
 * Messages go to the Supabase table "feedback" through the submit_feedback
 * function (supabase/feedback.sql), which also does the spam checks and emails
 * the admins. Admins read them on admin.html. With the members area switched
 * off, the links fall back to an email to CONTACT_EMAIL, or are hidden.
 */
(() => {
  const C = window.SNOW_CONFIG || {};
  const sb = window.DLT?.enabled ? window.DLT.client : null;
  const mail = C.contactEmail ? 'mailto:' + C.contactEmail + '?subject=' + encodeURIComponent('Snow forecast feedback') : '';
  let dlg = null, opened = 0;

  const css = `
  .fb-dlg{width:min(520px,calc(100vw - 32px));max-height:calc(100dvh - 32px);overflow:auto;background:#181f36;color:#f4f6fa;border:1px solid #262f49;
    border-top:3px solid #fe692a;border-radius:8px;padding:22px;font:15px/1.5 Inter,system-ui,sans-serif;box-shadow:0 20px 60px rgba(0,0,0,.6)}
  .fb-dlg::backdrop{background:rgba(5,8,16,.7);backdrop-filter:blur(3px)}
  .fb-dlg h2{font:800 28px/1.05 'Barlow Condensed',sans-serif;text-transform:uppercase;margin:0 0 4px}
  .fb-dlg h2 em{font-style:normal;color:#fe692a}
  .fb-dlg p{margin:0 0 12px;color:#8f9bb8;font-size:14px}
  .fb-dlg label{display:block;font-weight:600;font-size:14px;margin:12px 0 6px}
  .fb-dlg textarea,.fb-dlg input[type=email]{width:100%;box-sizing:border-box;font:16px Inter,sans-serif;background:#111626;color:#f4f6fa;border:1px solid #404c6a;border-radius:4px;padding:10px 12px}
  .fb-dlg textarea{min-height:120px;resize:vertical}
  .fb-kinds{display:flex;flex-wrap:wrap;gap:6px}
  .fb-kinds button{font:500 14px/1 Inter,sans-serif;border:1px solid #404c6a;background:#111626;color:#f4f6fa;padding:9px 12px;border-radius:4px;cursor:pointer;min-height:36px}
  .fb-kinds button[aria-pressed=true]{background:#fe692a;border-color:#fe692a;color:#fff;font-weight:600}
  .fb-hp{position:absolute!important;left:-9999px!important;width:1px;height:1px;overflow:hidden}
  .fb-row{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:16px}
  .fb-btn{font:600 15px/1 Inter,sans-serif;background:#fe692a;color:#fff;border:1px solid #fe692a;border-radius:4px;padding:12px 16px;min-height:44px;cursor:pointer}
  .fb-btn.ghost{background:transparent;border-color:#404c6a;color:#f4f6fa}
  .fb-btn:disabled{opacity:.5;cursor:default}
  .fb-msg{font-size:14px;margin-top:10px}.fb-msg.err{color:#ff5d5d}.fb-msg.ok{color:#4cc38a}
  .fb-small{font-size:12px!important;margin:10px 0 0!important}
  .fb-small a{color:#fe692a}
  .fb-dlg :focus-visible{outline:2px solid #fe692a;outline-offset:2px}`;

  const KINDS = [['idea','💡 Idea'],['problem','🐞 Something\'s broken'],['forecast','❄️ Forecast was off'],['other','Other']];

  function build(signedIn){
    const s = document.createElement('style'); s.textContent = css; document.head.appendChild(s);
    dlg = document.createElement('dialog');
    dlg.className = 'fb-dlg';
    dlg.setAttribute('aria-labelledby', 'fb-h');
    dlg.innerHTML = `
      <form id="fb-f" novalidate>
        <h2 id="fb-h">Send us <em>feedback</em></h2>
        <p>Ideas, bugs, or a forecast that missed? Tell us. We read every one.</p>
        <div class="fb-kinds" role="group" aria-label="Type of feedback">
          ${KINDS.map(([k, n], i) => `<button type="button" data-kind="${k}" aria-pressed="${i === 0}">${n}</button>`).join('')}</div>
        <label for="fb-m">Your message</label>
        <textarea id="fb-m" maxlength="2000" required placeholder="e.g. Golden got 30 cm on Saturday, the forecast said 10."></textarea>
        ${signedIn ? '' : `<label for="fb-e">Email <span style="font-weight:400;color:#8f9bb8">(optional, only if you want a reply)</span></label>
        <input type="email" id="fb-e" maxlength="200" autocomplete="email" inputmode="email" placeholder="you@example.com">`}
        <div class="fb-hp" aria-hidden="true"><label for="fb-w">Website</label><input type="text" id="fb-w" tabindex="-1" autocomplete="off"></div>
        <div class="fb-row"><button class="fb-btn" id="fb-go">Send feedback</button><button class="fb-btn ghost" type="button" id="fb-x">Close</button></div>
        <div class="fb-msg" id="fb-s" role="status"></div>
        <p class="fb-small">We keep your message${signedIn ? ' and account email' : ' (and email, if you add one)'} only to improve the forecast and reply to you. See our <a href="privacy.html">privacy notice</a>.</p>
      </form>`;
    document.body.appendChild(dlg);
    const $ = id => dlg.querySelector('#' + id);
    let kind = 'idea';
    dlg.querySelectorAll('[data-kind]').forEach(b => b.onclick = () => {
      kind = b.dataset.kind;
      dlg.querySelectorAll('[data-kind]').forEach(x => x.setAttribute('aria-pressed', x === b));
    });
    $('fb-x').onclick = () => dlg.close();
    dlg.addEventListener('click', e => { if(e.target === dlg) dlg.close(); });   // tap outside closes
    $('fb-f').addEventListener('submit', async e => {
      e.preventDefault();
      const msg = $('fb-m').value.trim(), out = $('fb-s');
      if(msg.length < 3){ out.className = 'fb-msg err'; out.textContent = 'Please write a little more.'; $('fb-m').focus(); return; }
      $('fb-go').disabled = true; out.className = 'fb-msg'; out.textContent = 'Sending…';
      const {error} = await sb.rpc('submit_feedback', {
        message: msg, kind, contact: $('fb-e')?.value.trim() || null,
        page: (location.pathname + location.hash).slice(0, 300), website: $('fb-w').value,
        elapsed_ms: Date.now() - opened});
      if(error){ $('fb-go').disabled = false; out.className = 'fb-msg err'; out.textContent = error.message || 'Something went wrong. Please try again.'; return; }
      try { window.goatcounter?.count?.({path: 'feedback/' + kind, title: 'Feedback sent', event: true}); } catch(_){}
      $('fb-f').innerHTML = `<h2>Thanks for the <em>feedback!</em></h2><p>It went straight to the DeepLineThrottle crew.</p>
        <div class="fb-row"><button class="fb-btn" type="button" id="fb-x">Back to the forecast</button></div>`;
      $('fb-x').onclick = () => { dlg.close(); dlg.remove(); dlg = null; };
    });
  }

  async function open(e){
    if(!sb){ if(mail){ location.href = mail; } return; }
    e?.preventDefault();
    if(!dlg){ const s = await window.DLT.state().catch(() => ({})); build(!!s.user); }
    opened = Date.now();
    dlg.showModal();
    dlg.querySelector('#fb-m')?.focus();
  }

  function wire(){
    document.querySelectorAll('[data-feedback]').forEach(el => {
      if(!sb && !mail){ el.hidden = true; return; }
      if(el.dataset.fbWired) return;
      el.dataset.fbWired = '1';
      el.addEventListener('click', open);
    });
  }
  window.DLTFeedback = {open, wire};
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire); else wire();
})();
