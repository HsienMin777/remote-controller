// Remote Controller - mobile web client
(() => {
    'use strict';

    const $ = (sel) => document.querySelector(sel);
    const TOKEN_KEY = 'rc_token';
    const settings = Object.assign(
        { sensitivity: 1.5, naturalScroll: false, haptics: true },
        JSON.parse(localStorage.getItem('rc_settings') || '{}'),
    );
    let token = localStorage.getItem(TOKEN_KEY);
    let socket = null;

    // ------------------------------------------------------------------ helpers
    function toast(message) {
        const el = $('#toast');
        el.textContent = message;
        el.classList.add('show');
        clearTimeout(el._t);
        el._t = setTimeout(() => el.classList.remove('show'), 2000);
    }

    function buzz(ms = 10) {
        if (settings.haptics && navigator.vibrate) navigator.vibrate(ms);
    }

    function saveSettings() {
        localStorage.setItem('rc_settings', JSON.stringify(settings));
    }

    async function api(path, options = {}) {
        const res = await fetch(path, {
            ...options,
            headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(options.headers || {}) },
        });
        const data = await res.json().catch(() => ({}));
        if (res.status === 401) { signOut(); throw new Error('連線已失效，請重新配對'); }
        if (!res.ok || data.ok === false) throw new Error(data.error || `HTTP ${res.status}`);
        return data;
    }

    // 指令優先走 WebSocket；未連線時改用 HTTP 備援
    function send(command, data = {}) {
        return new Promise((resolve) => {
            if (socket && socket.connected) {
                socket.emit('cmd', { command, data }, (reply) => {
                    if (reply && reply.ok === false) toast(reply.error);
                    resolve(reply);
                });
            } else {
                api('/api/command', { method: 'POST', body: JSON.stringify({ command, data }) })
                    .then(resolve).catch((e) => { toast(e.message); resolve(null); });
            }
        });
    }

    // ------------------------------------------------------------------ pairing
    async function pair(code) {
        const res = await fetch('/api/pair', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error === 'wrong pairing code' ? '配對碼錯誤' : (data.error || '配對失敗'));
        token = data.token;
        localStorage.setItem(TOKEN_KEY, token);
    }

    function signOut() {
        localStorage.removeItem(TOKEN_KEY);
        token = null;
        if (socket) socket.disconnect();
        showPair();
    }

    function showPair() {
        $('#appView').hidden = true;
        $('#pairView').hidden = false;
        $('#pairCode').focus();
    }

    async function showApp() {
        $('#pairView').hidden = true;
        $('#appView').hidden = false;
        try {
            const status = await api('/api/status');
            $('#hostName').textContent = status.host;
            $('#deviceInfo').textContent = `${status.platform}・已配對裝置 ${status.devices} 台`;
            $('#lineNewsBtn').hidden = !status.line;
        } catch (e) {
            toast(e.message);
            return;
        }
        connectSocket();
    }

    function connectSocket() {
        if (typeof io === 'undefined') { setStatus(false); return; } // CDN 無法載入時仍可用 HTTP 備援
        socket = io({ auth: { token }, transports: ['websocket', 'polling'] });
        socket.on('connect', () => setStatus(true));
        socket.on('disconnect', () => setStatus(false));
        socket.on('connect_error', () => setStatus(false));
    }

    function setStatus(online) {
        $('#statusDot').classList.toggle('online', online);
    }

    $('#pairForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        $('#pairError').textContent = '';
        try {
            await pair($('#pairCode').value.trim());
            showApp();
        } catch (err) {
            $('#pairError').textContent = err.message;
        }
    });

    // ------------------------------------------------------------------ touchpad
    const pad = $('#touchpad');
    const TAP_MS = 220, TAP_MOVE = 8, LONG_PRESS_MS = 450;
    let touchStart = 0, maxFingers = 0, moved = 0, last = null, pending = { dx: 0, dy: 0, sx: 0, sy: 0 };
    let frameQueued = false, longPressTimer = null, dragging = false;

    function centroid(touches) {
        let x = 0, y = 0;
        for (const t of touches) { x += t.clientX; y += t.clientY; }
        return { x: x / touches.length, y: y / touches.length };
    }

    function flush() {
        frameQueued = false;
        if (pending.dx || pending.dy) {
            send('move', { dx: pending.dx, dy: pending.dy, sensitivity: settings.sensitivity });
        }
        const sy = Math.trunc(pending.sy / 12), sx = Math.trunc(pending.sx / 12);
        if (sy || sx) {
            const dir = settings.naturalScroll ? -1 : 1;
            send('scroll', { dy: sy * dir, dx: -sx * dir });
            pending.sy -= sy * 12;
            pending.sx -= sx * 12;
        }
        pending.dx = pending.dy = 0;
    }

    function queue() {
        if (!frameQueued) { frameQueued = true; requestAnimationFrame(flush); }
    }

    pad.addEventListener('touchstart', (e) => {
        e.preventDefault();
        if (e.touches.length === 1) {
            touchStart = performance.now();
            maxFingers = 1;
            moved = 0;
            longPressTimer = setTimeout(() => {
                if (moved < TAP_MOVE) { dragging = true; buzz(30); send('drag', { state: 'start' }); pad.classList.add('dragging'); }
            }, LONG_PRESS_MS);
        }
        maxFingers = Math.max(maxFingers, e.touches.length);
        if (e.touches.length > 1) clearTimeout(longPressTimer);
        last = centroid(e.touches);
    }, { passive: false });

    pad.addEventListener('touchmove', (e) => {
        e.preventDefault();
        const c = centroid(e.touches);
        const dx = c.x - last.x, dy = c.y - last.y;
        last = c;
        moved += Math.abs(dx) + Math.abs(dy);
        if (moved >= TAP_MOVE) clearTimeout(longPressTimer);
        if (e.touches.length >= 2) { pending.sx += dx; pending.sy += dy; } else { pending.dx += dx; pending.dy += dy; }
        queue();
    }, { passive: false });

    pad.addEventListener('touchend', (e) => {
        e.preventDefault();
        if (e.touches.length > 0) { last = centroid(e.touches); return; }
        clearTimeout(longPressTimer);
        if (dragging) {
            dragging = false;
            pad.classList.remove('dragging');
            send('drag', { state: 'end' });
            return;
        }
        if (performance.now() - touchStart < TAP_MS && moved < TAP_MOVE) {
            buzz();
            send('click', { button: maxFingers >= 2 ? 'right' : 'left' });
        }
    }, { passive: false });

    document.querySelectorAll('[data-click]').forEach((btn) =>
        btn.addEventListener('click', () => { buzz(); send('click', { button: btn.dataset.click }); }));

    // ------------------------------------------------------------------ keyboard & shortcuts
    document.querySelectorAll('[data-key]').forEach((btn) =>
        btn.addEventListener('click', () => { buzz(); send('key', { action: btn.dataset.key }); }));

    $('#typeForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const text = $('#typeText').value;
        if (!text) return;
        const reply = await send('type', { text, enter: $('#typeEnter').checked });
        if (reply && reply.ok !== false) { $('#typeText').value = ''; toast('已送出'); }
    });

    // ------------------------------------------------------------------ system
    $('#urlForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const url = $('#urlInput').value.trim();
        if (!url) return;
        const reply = await send('open_url', { url });
        if (reply && reply.ok !== false) toast('已在電腦開啟');
    });

    $('#lockBtn').addEventListener('click', () => send('lock').then((r) => r && r.ok !== false && toast('已鎖定螢幕')));

    $('#shutdownBtn').addEventListener('click', async () => {
        if (!confirm('確定要在 60 秒後關機嗎？期間可以按「取消關機」。')) return;
        const reply = await send('shutdown', { confirm: true, seconds: 60 });
        if (reply && reply.ok !== false) toast('電腦將在 60 秒後關機');
    });

    $('#cancelShutdownBtn').addEventListener('click', () => send('cancel_shutdown').then(() => toast('已取消關機')));

    $('#newsBtn').addEventListener('click', async () => {
        const list = $('#newsList');
        list.innerHTML = '<li class="muted">載入中…</li>';
        try {
            const data = await api('/api/news?limit=15');
            list.innerHTML = '';
            for (const item of data.items) {
                const li = document.createElement('li');
                const a = document.createElement('a');
                a.textContent = item.title;
                a.href = '#';
                a.addEventListener('click', (ev) => { ev.preventDefault(); send('open_url', { url: item.url }).then(() => toast('已在電腦開啟')); });
                li.appendChild(a);
                list.appendChild(li);
            }
        } catch (err) {
            list.innerHTML = '';
            toast(err.message);
        }
    });

    $('#lineNewsBtn').addEventListener('click', () =>
        api('/api/news/line', { method: 'POST' }).then(() => toast('已推播到 LINE')).catch((e) => toast(e.message)));

    // ------------------------------------------------------------------ tabs & settings
    document.querySelectorAll('[data-tab]').forEach((btn) => btn.addEventListener('click', () => {
        document.querySelectorAll('[data-tab]').forEach((b) => b.classList.toggle('active', b === btn));
        document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.id === `tab-${btn.dataset.tab}`));
    }));

    const dialog = $('#settingsDialog');
    $('#menuBtn').addEventListener('click', () => dialog.showModal());
    $('#sensitivity').value = settings.sensitivity;
    $('#sensValue').textContent = settings.sensitivity;
    $('#naturalScroll').checked = settings.naturalScroll;
    $('#haptics').checked = settings.haptics;
    $('#sensitivity').addEventListener('input', (e) => {
        settings.sensitivity = Number(e.target.value);
        $('#sensValue').textContent = settings.sensitivity.toFixed(1);
        saveSettings();
    });
    $('#naturalScroll').addEventListener('change', (e) => { settings.naturalScroll = e.target.checked; saveSettings(); });
    $('#haptics').addEventListener('change', (e) => { settings.haptics = e.target.checked; saveSettings(); });
    $('#revokeBtn').addEventListener('click', async () => {
        if (!confirm('登出所有已配對的裝置並產生新的配對碼？')) return;
        await api('/api/revoke', { method: 'POST' }).catch(() => {});
        dialog.close();
        signOut();
    });

    // ------------------------------------------------------------------ boot
    (async () => {
        // 掃描 QR code 開啟的網址會帶 ?code=，自動配對後從網址列移除
        const params = new URLSearchParams(location.search);
        const code = params.get('code');
        if (code) {
            history.replaceState(null, '', location.pathname);
            try { await pair(code); } catch (e) { $('#pairError').textContent = e.message; }
        }
        if (token) showApp(); else showPair();
    })();
})();
