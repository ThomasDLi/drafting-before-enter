/* The live engine's client (spotter/live.py behind /live/* on the Skis server), shared by the editor extension and the test page.
   One session per folder: opened on the first words, fed the whole text on every change, told about Enter, and polled for
   what the model did. A session the server no longer knows (it was restarted) is opened again and told where things stand.
     new LiveClient({ call(path, body) -> Promise<json>, post(event), dir() -> folder path, model, opts() -> session options ({ check }) })
     .typed(text, pause)   .enter(text)   .undo()   .close()
   post() gets the server's events as they are ({ t: 'heard' | 'look' | 'edit' | 'turn' | 'applied' | 'merged' | 'conflict' | 'check' | 'dropped' |
   'undone' | 'done' | 'error', ... }), plus
   { t: 'opened', model } and, when the server cannot be used, { t: 'error', text, lost: true } (nothing more will come for what was sent). */
(function (root, make) { if (typeof module === 'object' && module.exports) module.exports = make(); else root.LiveClient = make(); })(this, function () {
  function LiveClient(o) {
    let ses = null, opening = null, last = null, entering = null, shut = false, queue = Promise.resolve(), said = { text: '', at: 0 };
    const sleep = ms => new Promise(r => setTimeout(r, ms));
    const call = (p, b) => o.call(p, b).catch(() => { throw new Error('the Skis server could not be reached (is Skis running?)'); });
    function lost(text) {                                                // said once, not on every key
      const now = Date.now(), again = said.text === text && now - said.at < 8000 && entering == null;
      entering = null; if (again) return; said = { text, at: now }; o.post({ t: 'error', text, lost: true });
    }
    async function open() {
      if (ses) return ses;
      if (!opening) opening = (async () => {
        const dir = o.dir(); if (!dir) throw new Error('open a folder first');
        const r = await call('/live/open', { dir, model: o.model || undefined, opts: (typeof o.opts === 'function' ? o.opts() : o.opts) || undefined });
        if (!r || r.error || !r.id) throw new Error(r && r.error || 'the server did not open a session');
        ses = { id: r.id, model: r.model }; o.post({ t: 'opened', model: r.model }); poll(ses); return ses;
      })().finally(() => { opening = null; });
      return opening;
    }
    function again() {                                                   // a new session is told where things stand
      if (entering != null) send('/live/enter', { text: entering }); else if (last && last.text.trim()) send('/live/typed', last);
    }
    async function poll(s) {
      let after = 0;
      while (!shut && ses === s) {
        let r = null; try { r = await o.call('/live/poll', { id: s.id, after, wait: 25 }); } catch (e) {}
        if (shut || ses !== s) return;
        if (!r) { ses = null; if (entering != null || (last && last.text.trim())) lost('the Skis server could not be reached (is Skis running?)'); return; }
        if (r.error) { ses = null; return /no such session/.test(r.error) ? again() : lost(r.error); }
        for (const ev of r.events || []) { if (ev.t === 'done') entering = null; o.post(ev); }
        after = r.next == null ? after : r.next; if (r.closed) { ses = null; return; }
        if (!(r.events || []).length) await sleep(50);
      }
    }
    function send(path, body) {                                          // one at a time, in the order they were asked for
      return (queue = queue.then(async () => {
        if (shut) return;
        try {
          for (let i = 0; i < 2; i++) {
            const s = await open(), r = await call(path, Object.assign({ id: s.id }, body));
            if (!r || !r.error) return;
            if (!/no such session/.test(r.error) || i) throw new Error(r.error);
            if (ses === s) ses = null;
          }
        } catch (e) { lost(String(e && e.message || e)); }
      }));
    }
    this.typed = (text, pause) => { last = { text: String(text || ''), pause: !!pause }; if (!ses && !last.text.trim()) return; send('/live/typed', last); };
    this.enter = text => { entering = String(text || ''); last = null; send('/live/enter', { text: entering }); };
    this.undo = () => {                                                  // puts back what the last finished request changed; the answer is the 'undone' event
      if (!ses) return o.post({ t: 'undone', files: [], kept: [] });     // the session that could undo it is gone
      const s = ses; queue = queue.then(async () => {
        if (shut) return;
        try { const r = await call('/live/undo', { id: s.id }); if (r && r.error) o.post(/no such session/.test(r.error) ? { t: 'undone', files: [], kept: [] } : { t: 'error', text: r.error }); }
        catch (e) { o.post({ t: 'error', text: String(e && e.message || e) }); }
      });
    };
    this.close = () => { const s = ses; shut = true; ses = null; if (s) o.call('/live/close', { id: s.id }).catch(() => {}); };
  }
  return LiveClient;
});
