/* TJ watch page.
 * Page chrome (language, copy, share, open-in) plus a custom control layer
 * over <movi-player>, which does the demuxing/decoding (MKV, HEVC, audio
 * tracks, embedded subtitles). movi's own UI is left off; this file drives it.
 */
(() => {
    'use strict';

    const CFG = window.__CINEMA_CONFIG__ || {};
    const I18N = window.__TJ_I18N__ || { rtl: [], langs: {} };
    const $ = (id) => document.getElementById(id);
    const store = {
        get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
        set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
    };

    // ------------------------------------------------------------ i18n
    const LANG_KEY = 'tj_lang';
    const pickLang = () => {
        let saved = null;
        try { saved = localStorage.getItem(LANG_KEY); } catch { /* ignore */ }
        if (saved && I18N.langs[saved]) return saved;
        for (const l of navigator.languages || [navigator.language || 'en']) {
            const code = String(l).toLowerCase().split('-')[0];
            if (code === 'iw' && I18N.langs.he) return 'he';
            if (I18N.langs[code]) return code;
        }
        return 'en';
    };
    let lang = pickLang();
    const langListeners = [];
    const t = (key, vars) => {
        let s = (I18N.langs[lang] || {})[key] ?? (I18N.langs.en || {})[key] ?? key;
        if (vars) Object.entries(vars).forEach(([k, v]) => { s = s.replace(`{${k}}`, v); });
        return s;
    };
    const applyLang = () => {
        document.documentElement.lang = lang;
        document.documentElement.dir = I18N.rtl.includes(lang) ? 'rtl' : 'ltr';
        document.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = t(el.dataset.i18n); });
        document.querySelectorAll('[data-i18n-aria]').forEach((el) => { el.setAttribute('aria-label', t(el.dataset.i18nAria)); });
        langListeners.forEach((fn) => fn());
    };
    // Language menu: a code badge + native name, opening a grid of every language.
    const langBtn = $('langBtn');
    const langMenu = $('langMenu');
    const renderLangButton = () => {
        if (!langBtn) return;
        $('langCode').textContent = lang.toUpperCase();
        $('langName').textContent = I18N.langs[lang]?._name || lang;
    };
    const setLangMenu = (open) => {
        if (!langMenu) return;
        langMenu.hidden = !open;
        langBtn.setAttribute('aria-expanded', String(open));
        if (open) langMenu.querySelector('.on')?.scrollIntoView({ block: 'nearest' });
    };
    if (langBtn && langMenu) {
        Object.entries(I18N.langs).forEach(([code, dict]) => {
            const item = document.createElement('button');
            item.type = 'button';
            item.className = 'lang-item';
            item.setAttribute('role', 'option');
            item.dataset.lang = code;
            const badge = document.createElement('span'); badge.className = 'lang-code'; badge.textContent = code.toUpperCase();
            const name = document.createElement('span'); name.className = 'lang-item-name'; name.textContent = dict._name || code;
            item.append(badge, name);
            item.addEventListener('click', () => {
                lang = code;
                try { localStorage.setItem(LANG_KEY, lang); } catch { /* ignore */ }
                applyLang();
                setLangMenu(false);
            });
            langMenu.appendChild(item);
        });
        langBtn.addEventListener('click', (e) => { e.stopPropagation(); setLangMenu(langMenu.hidden); });
        document.addEventListener('click', (e) => { if (!e.target.closest('#langWrap')) setLangMenu(false); });
        document.addEventListener('keydown', (e) => { if (e.key === 'Escape') setLangMenu(false); });
        langListeners.push(() => {
            renderLangButton();
            langMenu.querySelectorAll('.lang-item').forEach((b) => {
                b.classList.toggle('on', b.dataset.lang === lang);
                b.setAttribute('aria-selected', String(b.dataset.lang === lang));
            });
        });
    }
    applyLang();

    // ------------------------------------------------------------ helpers
    const fmt = (s) => {
        if (!Number.isFinite(s) || s < 0) s = 0;
        s = Math.floor(s);
        const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
        const mm = h ? String(m).padStart(2, '0') : String(m);
        return `${h ? `${h}:` : ''}${mm}:${String(sec).padStart(2, '0')}`;
    };
    let pageToastTimer;
    const pageToast = (msg, ms = 2200) => {
        const el = $('pageToast');
        if (!el) return;
        el.textContent = msg; el.hidden = false;
        clearTimeout(pageToastTimer);
        pageToastTimer = setTimeout(() => { el.hidden = true; }, ms);
    };
    const ua = navigator.userAgent;
    const OS = /android/i.test(ua) ? 'android'
        : (/iphone|ipad|ipod/i.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)) ? 'ios'
            : 'desktop';

    // ------------------------------------------------------------ page effects
    const topbar = $('topbar');
    const onScroll = () => topbar?.classList.toggle('scrolled', window.scrollY > 8);
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
    // Logo and footer links light up while held and go dark the moment the finger lifts.
    let pressed = null;
    const release = () => { pressed?.classList.remove('pressed'); pressed = null; };
    document.addEventListener('pointerdown', (e) => {
        release();
        pressed = e.target.closest?.('.brand, .foot a') || null;
        pressed?.classList.add('pressed');
    });
    ['pointerup', 'pointercancel', 'dragstart', 'visibilitychange'].forEach((ev) => document.addEventListener(ev, release));
    ['blur', 'pagehide'].forEach((ev) => window.addEventListener(ev, release));

    // ------------------------------------------------------------ page actions
    const copyText = async (text) => {
        try { await navigator.clipboard.writeText(text); return true; } catch { /* older browsers, below */ }
        const ta = document.createElement('textarea');
        ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        const ok = document.execCommand('copy');
        ta.remove();
        return ok;
    };
    const copyBtn = $('copyBtn');
    copyBtn?.addEventListener('click', async () => {
        const link = copyBtn.dataset.link || location.href;
        pageToast(await copyText(link) ? t('linkCopied') : t('copyFailed'));
    });
    const shareBtn = $('shareBtn');
    if (shareBtn && navigator.share) {
        shareBtn.hidden = false;
        shareBtn.addEventListener('click', () => {
            navigator.share({ title: CFG.fileName || document.title, url: location.href }).catch(() => {});
        });
    }
    const openInBtn = $('openInBtn');
    const openInPanel = $('openInPanel');
    if (openInPanel) {
        // Show this device's group first; keep the others for the rare cross-case.
        const mine = openInPanel.querySelector(`[data-os="${OS}"]`);
        if (mine) openInPanel.prepend(mine);
        if (OS !== 'desktop') openInPanel.querySelector('[data-os="desktop"]')?.remove();
        if (OS === 'android') openInPanel.querySelector('[data-os="ios"]')?.remove();
        if (OS === 'ios') openInPanel.querySelector('[data-os="android"]')?.remove();
        const desk = /windows/i.test(ua) ? 'windows' : /mac/i.test(ua) ? 'mac' : 'linux';
        openInPanel.querySelectorAll('[data-only]').forEach((a) => { if (a.dataset.only !== desk) a.remove(); });

        const abs = new URL(copyBtn?.dataset.link || location.href, location.href).href.replace(/#/g, '%23');
        const enc = encodeURIComponent(abs);
        const title = encodeURIComponent(CFG.fileName || document.title);
        // An app that is not installed opens its Play Store page instead.
        const intent = (pkg) => [
            `intent://${abs.replace(/^https?:\/\//i, '')}#Intent`, `scheme=${abs.split(':')[0]}`,
            'action=android.intent.action.VIEW', `type=${CFG.isAudio ? 'audio' : 'video'}/*`,
            ...(pkg ? [`package=${pkg}`] : []), `S.title=${title}`,
            ...(pkg ? [`S.browser_fallback_url=${encodeURIComponent(`https://play.google.com/store/apps/details?id=${pkg}`)}`] : []),
            'end'].join(';');
        const LINKS = {
            'android-chooser': intent(''), 'android-vlc': intent('org.videolan.vlc'),
            'android-mx': intent('com.mxtech.videoplayer.ad'), 'android-mxpro': intent('com.mxtech.videoplayer.pro'),
            'android-next': intent('dev.anilbeesetti.nextplayer'), 'android-mpv': intent('is.xyz.mpv'),
            'android-just': intent('com.brouken.player'), 'android-nova': intent('org.courville.nova'),
            'android-splayer': intent('com.young.simple.player'), 'android-nplayer': intent('com.newin.nplayer.pro'),
            'ios-vlc': `vlc-x-callback://x-callback-url/stream?url=${enc}`,
            'ios-infuse': `infuse://x-callback-url/play?url=${enc}`, 'ios-nplayer': `nplayer://weblink?url=${enc}`,
            'ios-outplayer': `outplayer://x-callback-url/play?url=${enc}`,
            'ios-oplayer': `oplayer://x-callback-url/play?url=${enc}`,
            'desktop-vlc': `vlc://${abs}`, 'desktop-potplayer': `potplayer://${abs}`,
            'desktop-kmplayer': `kmplayer://${abs}`, 'desktop-iina': `iina://weblink?url=${enc}`, 'desktop-mpv': `mpv://${abs}`,
        };
        openInPanel.querySelectorAll('[data-player]').forEach((a) => {
            a.href = LINKS[a.dataset.player];
            if (a.dataset.player.startsWith('android-')) return;
            // A missing app fails silently here; still being on the page is the only sign.
            a.addEventListener('click', () => {
                let left = false;
                const gone = () => { left = true; };
                window.addEventListener('blur', gone);
                document.addEventListener('visibilitychange', gone);
                setTimeout(() => {
                    window.removeEventListener('blur', gone);
                    document.removeEventListener('visibilitychange', gone);
                    if (!left) pageToast(t('notOpened'), 4500);
                }, 1500);
            });
        });
    }
    const toggleOpenIn = (force) => {
        if (!openInPanel) return;
        const show = force ?? openInPanel.hidden;
        openInPanel.hidden = !show;
        openInBtn?.setAttribute('aria-expanded', String(show));
        if (show) openInPanel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    };
    openInBtn?.addEventListener('click', () => toggleOpenIn());

    // ------------------------------------------------------------ player
    const stage = $('playerStage');
    const el = $('player');
    if (!stage || !el) return;

    const ui = {
        controls: $('controls'), gesture: $('gestureLayer'), play: $('playBtn'),
        back: $('backBtn'), fwd: $('fwdBtn'), cur: $('curTime'), dur: $('durTime'),
        timeline: $('timeline'), fill: $('tlFill'), buf: $('tlBuf'), knob: $('tlKnob'), tip: $('tlTip'),
        mute: $('muteBtn'), vol: $('volRange'), speedBtn: $('speedBtn'), speedLabel: $('speedLabel'),
        pip: $('pipBtn'), fs: $('fsBtn'), exitFs: $('exitFsBtn'), tracks: $('tracksBtn'), settings: $('settingsBtn'),
        subDot: $('subDot'), subs: $('subOverlay'), boost: $('boostBadge'), boostLabel: $('boostLabel'),
        rippleBack: $('rippleBack'), rippleFwd: $('rippleFwd'), toast: $('toast'), scrim: $('scrim'),
        pipCover: $('pipCover'), err: $('errorBox'),
    };

    let toastTimer;
    const toast = (msg) => {
        ui.toast.textContent = msg; ui.toast.hidden = false;
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => { ui.toast.hidden = true; }, 2000);
    };

    const ICONS = {
        play: '<svg viewBox="0 0 24 24"><path d="M8 5.14v13.72a1 1 0 001.5.86l11-6.86a1 1 0 000-1.72l-11-6.86A1 1 0 008 5.14z"/></svg>',
        pause: '<svg viewBox="0 0 24 24"><path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z"/></svg>',
    };
    const osdEl = $('osd');
    const osd = (content, isText) => {
        osdEl.classList.remove('go');
        osdEl.classList.toggle('text', !!isText);
        if (isText) osdEl.textContent = content; else osdEl.innerHTML = content;
        void osdEl.offsetWidth;
        osdEl.classList.add('go');
    };

    // --- state
    let duration = 0;
    let loading = true;
    let scrubbing = false;
    const setState = () => {
        stage.dataset.state = loading ? 'loading' : 'ready';
        stage.classList.toggle('is-playing', !el.paused);
        ui.play.setAttribute('aria-label', el.paused ? 'Play' : 'Pause');
    };
    const setLoading = (on) => { loading = on; setState(); };

    const play = () => { const p = el.play?.(); if (p?.catch) p.catch(() => {}); };
    const togglePlay = () => {
        if (el.paused) { play(); osd(ICONS.play); } else { el.pause(); osd(ICONS.pause); }
    };
    const seekTo = (s) => {
        if (!duration) return;
        el.currentTime = Math.max(0, Math.min(duration - 0.25, s));
        renderTime(el.currentTime);
    };
    const seekBy = (d) => seekTo((el.currentTime || 0) + d);

    // --- time + timeline
    const renderTime = (now) => {
        const pct = duration ? Math.min(100, (now / duration) * 100) : 0;
        ui.fill.style.width = `${pct}%`;
        ui.knob.style.left = `${pct}%`;
        ui.cur.textContent = fmt(now);
    };
    const renderBuffered = () => {
        try {
            const b = el.buffered;
            if (!b || !b.length || !duration) return;
            const now = el.currentTime;
            let end = b.end(b.length - 1);
            for (let i = 0; i < b.length; i++) if (b.start(i) <= now && now <= b.end(i)) end = b.end(i);
            ui.buf.style.width = `${Math.min(100, (end / duration) * 100)}%`;
        } catch { /* not ready */ }
    };
    const setDuration = (d) => {
        if (!Number.isFinite(d) || d <= 0) return;
        duration = d;
        ui.dur.textContent = fmt(d);
        const chip = $('metaDuration');
        if (chip) { chip.querySelector('span').textContent = fmt(d); chip.hidden = false; }
    };
    const setResolution = () => {
        const w = el.videoWidth, h = el.videoHeight;
        const chip = $('metaResolution');
        if (!chip || !w || !h) return;
        const p = Math.min(w, h);
        const tag = p >= 2100 ? '4K' : p >= 1400 ? '1440p' : p >= 1000 ? '1080p' : p >= 700 ? '720p' : `${p}p`;
        chip.querySelector('span').textContent = `${tag} · ${w}×${h}`;
        chip.hidden = false;
    };

    const tlPos = (clientX) => {
        const r = ui.timeline.getBoundingClientRect();
        const f = Math.max(0, Math.min(1, (clientX - r.left) / r.width));
        return { f, x: f * r.width };
    };
    const showTip = (clientX) => {
        const { f, x } = tlPos(clientX);
        ui.tip.textContent = fmt(f * duration);
        const r = ui.timeline.getBoundingClientRect();
        const half = ui.tip.offsetWidth / 2;
        ui.tip.style.left = `${Math.max(half, Math.min(r.width - half, x))}px`;
        return f;
    };
    ui.timeline.addEventListener('pointermove', (e) => { if (duration) showTip(e.clientX); });
    ui.timeline.addEventListener('pointerdown', (e) => {
        if (!duration) return;
        scrubbing = true;
        ui.timeline.classList.add('dragging');
        ui.timeline.setPointerCapture(e.pointerId);
        renderTime(showTip(e.clientX) * duration);
        keepControls();
    });
    ui.timeline.addEventListener('pointermove', (e) => {
        if (!scrubbing) return;
        renderTime(showTip(e.clientX) * duration);
    });
    const endScrub = (e) => {
        if (!scrubbing) return;
        scrubbing = false;
        ui.timeline.classList.remove('dragging');
        seekTo(tlPos(e.clientX).f * duration);
        scheduleHide();
    };
    ui.timeline.addEventListener('pointerup', endScrub);
    ui.timeline.addEventListener('pointercancel', endScrub);

    // --- controls visibility
    let hideTimer;
    const sheetOpen = () => !!stage.querySelector('.sheet:not([hidden])');
    const showControls = () => { stage.classList.add('controls-on'); scheduleHide(); };
    const hideControls = () => {
        if (el.paused || scrubbing || sheetOpen()) return;
        stage.classList.remove('controls-on');
    };
    const scheduleHide = () => { clearTimeout(hideTimer); hideTimer = setTimeout(hideControls, 3200); };
    const keepControls = () => { stage.classList.add('controls-on'); clearTimeout(hideTimer); };
    stage.classList.add('controls-on');
    ui.controls.addEventListener('pointermove', (e) => { if (e.pointerType === 'mouse') showControls(); });
    ui.controls.addEventListener('click', () => scheduleHide());

    // --- buttons
    ui.play.addEventListener('click', (e) => { e.stopPropagation(); togglePlay(); scheduleHide(); });
    ui.back.addEventListener('click', () => { seekBy(-10); flash(ui.rippleBack); });
    ui.fwd.addEventListener('click', () => { seekBy(10); flash(ui.rippleFwd); });

    ui.mute?.addEventListener('click', () => { el.muted = !el.muted; });
    ui.vol?.addEventListener('input', () => {
        el.volume = Number(ui.vol.value);
        if (el.muted && el.volume > 0) el.muted = false;
    });
    const renderVolume = () => {
        stage.classList.toggle('is-muted', !!el.muted || el.volume === 0);
        if (ui.vol) ui.vol.value = el.muted ? 0 : el.volume;
    };

    // --- fullscreen
    const fsEl = () => document.fullscreenElement || document.webkitFullscreenElement;
    const isFs = () => stage.classList.contains('is-fs');
    const setFsClass = (on) => {
        if (on !== stage.classList.contains('is-fs')) closeSheets();
        stage.classList.toggle('is-fs', on);
        document.body.classList.toggle('tj-fs', on);
    };
    const enterFs = async () => {
        const req = stage.requestFullscreen || stage.webkitRequestFullscreen;
        if (req) {
            try {
                await req.call(stage, { navigationUI: 'hide' });
                if (CFG.isVideo) screen.orientation?.lock?.('landscape').catch(() => {});
                return;
            } catch { /* fall through to the in-page version */ }
        }
        setFsClass(true);
        history.pushState({ tjFs: 1 }, '');
    };
    const exitFs = () => {
        if (fsEl()) (document.exitFullscreen || document.webkitExitFullscreen).call(document);
        else if (isFs()) { setFsClass(false); if (history.state?.tjFs) history.back(); }
    };
    const toggleFs = () => (isFs() ? exitFs() : enterFs());
    const onFsChange = () => {
        const on = fsEl() === stage;
        setFsClass(on);
        if (!on) screen.orientation?.unlock?.();
    };
    document.addEventListener('fullscreenchange', onFsChange);
    document.addEventListener('webkitfullscreenchange', onFsChange);
    window.addEventListener('popstate', () => { if (isFs() && !fsEl()) setFsClass(false); });
    ui.fs.addEventListener('click', toggleFs);
    ui.exitFs.addEventListener('click', exitFs);

    // --- picture in picture (movi uses Document PiP)
    if (!('documentPictureInPicture' in window) || CFG.isAudio) ui.pip.hidden = true;
    ui.pip.addEventListener('click', () => {
        el.requestPictureInPicture?.().catch(() => toast(t('pipUnsupported')));
    });
    $('pipReturnBtn')?.addEventListener('click', () => {
        try { window.documentPictureInPicture?.window?.close(); } catch { /* ignore */ }
    });

    // --- gestures (tap / double-tap / long-press)
    // Repeated taps on the same side stack up (-10, -20, -30 …) like YouTube.
    const flash = (node) => {
        const sign = node === ui.rippleBack ? -1 : 1;
        node._n = node.classList.contains('show') ? (node._n || 0) + 10 : 10;
        node.querySelector('span').textContent = `${sign < 0 ? '-' : '+'}${node._n}`;
        node.classList.add('show');
        clearTimeout(node._t);
        node._t = setTimeout(() => { node.classList.remove('show'); node._n = 0; }, 650);
    };
    let tapTimer = null;
    let lastTap = { time: 0, zone: '' };
    let pressTimer = null;
    let boosting = false;
    let boostPrevRate = 1;
    let downAt = null;
    const zoneOf = (x) => {
        const r = stage.getBoundingClientRect();
        const f = (x - r.left) / r.width;
        const rtlFlip = false; // seek zones follow the picture, not the text direction
        if (f < 0.35) return rtlFlip ? 'fwd' : 'back';
        if (f > 0.65) return rtlFlip ? 'back' : 'fwd';
        return 'mid';
    };
    const startBoost = (rate) => {
        boosting = true;
        boostPrevRate = el.playbackRate || 1;
        el.playbackRate = rate;
        ui.boostLabel.textContent = `${rate}x`;
        ui.boost.hidden = false;
        if (el.paused) play();
    };
    const stopBoost = () => {
        if (!boosting) return;
        boosting = false;
        el.playbackRate = boostPrevRate;
        ui.boost.hidden = true;
    };

    ui.gesture.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        downAt = { x: e.clientX, y: e.clientY, type: e.pointerType };
        if (e.pointerType !== 'mouse') {
            clearTimeout(pressTimer);
            const half = (e.clientX - stage.getBoundingClientRect().left) / stage.clientWidth;
            pressTimer = setTimeout(() => { pressTimer = null; startBoost(half < 0.5 ? 1.5 : 2); }, 450);
        }
    });
    ui.gesture.addEventListener('pointermove', (e) => {
        if (e.pointerType === 'mouse') { showControls(); return; }
        if (downAt && pressTimer && Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 12) {
            clearTimeout(pressTimer); pressTimer = null;
        }
    });
    ui.gesture.addEventListener('pointercancel', () => { clearTimeout(pressTimer); pressTimer = null; stopBoost(); downAt = null; });
    ui.gesture.addEventListener('pointerup', (e) => {
        if (!downAt) return;
        const wasPress = boosting;
        clearTimeout(pressTimer); pressTimer = null;
        stopBoost();
        downAt = null;
        if (wasPress) return;

        if (e.pointerType === 'mouse') {
            // Desktop: click = play/pause, double-click = fullscreen.
            const now = Date.now();
            if (now - lastTap.time < 300) { clearTimeout(tapTimer); lastTap.time = 0; toggleFs(); return; }
            lastTap.time = now;
            clearTimeout(tapTimer);
            tapTimer = setTimeout(() => { togglePlay(); showControls(); }, 220);
            return;
        }

        // Touch: tap = show/hide controls, double-tap a side = ±10s (keeps stacking).
        const zone = zoneOf(e.clientX);
        const now = Date.now();
        const isDouble = now - lastTap.time < 320 && zone === lastTap.zone && zone !== 'mid';
        const chaining = now - lastTap.time < 700 && lastTap.chain && zone === lastTap.zone;
        if ((isDouble || chaining) && zone !== 'mid') {
            clearTimeout(tapTimer);
            seekBy(zone === 'back' ? -10 : 10);
            flash(zone === 'back' ? ui.rippleBack : ui.rippleFwd);
            lastTap = { time: now, zone, chain: true };
            return;
        }
        lastTap = { time: now, zone, chain: false };
        clearTimeout(tapTimer);
        tapTimer = setTimeout(() => {
            if (stage.classList.contains('controls-on')) { stage.classList.remove('controls-on'); clearTimeout(hideTimer); }
            else showControls();
        }, zone === 'mid' ? 0 : 260);
    });
    ui.gesture.addEventListener('contextmenu', (e) => e.preventDefault());

    // --- keyboard
    document.addEventListener('keydown', (e) => {
        if (e.target.closest('input, select, textarea') || e.ctrlKey || e.metaKey || e.altKey) return;
        const k = e.key.toLowerCase();
        const handled = {
            ' ': togglePlay, k: togglePlay, f: toggleFs, m: () => { el.muted = !el.muted; },
            arrowleft: () => seekBy(-5), arrowright: () => seekBy(5), j: () => seekBy(-10), l: () => seekBy(10),
            arrowup: () => { el.volume = Math.min(1, (el.volume || 0) + 0.1); osd(`${Math.round(el.volume * 100)}%`, true); },
            arrowdown: () => { el.volume = Math.max(0, (el.volume || 0) - 0.1); osd(`${Math.round(el.volume * 100)}%`, true); },
            r: rotate, s: snapshot, i: () => openInfo(),
            a: () => {
                if (!can('aspect')) return;
                const names = Object.keys(FITS);
                setFit(names[(names.indexOf(fit) + 1) % names.length]);
                osd(t(FITS[fit]), true);
            },
            escape: () => { if (sheetOpen()) closeSheets(); else if (isFs() && !fsEl()) exitFs(); },
        }[k];
        if (!handled) return;
        e.preventDefault();
        handled();
        showControls();
    });

    // ------------------------------------------------------------ sheets
    const sheets = [...stage.querySelectorAll('.sheet')];
    // In fullscreen the sheets must live inside the stage (nothing else is
    // shown); otherwise they open over the whole page, like the app does.
    const placeSheets = () => {
        const floating = !isFs();
        const host = floating ? document.body : stage;
        [ui.scrim, ...sheets].forEach((n) => {
            n.classList.toggle('floating', floating);
            if (n.parentNode !== host) host.appendChild(n);
        });
    };
    const resetSheet = (s) => { s.style.transform = ''; s.style.opacity = ''; s.classList.remove('dragging'); };
    const closeSheets = () => {
        sheets.forEach((s) => { s.hidden = true; resetSheet(s); });
        ui.scrim.hidden = true;
        ui.scrim.style.opacity = '';
        scheduleHide();
    };
    const openSheet = (id) => {
        placeSheets();
        sheets.forEach((s) => { s.hidden = s.id !== id; resetSheet(s); });
        ui.scrim.hidden = false;
        keepControls();
    };
    ui.scrim.addEventListener('click', closeSheets);
    stage.querySelectorAll('.sheet-x').forEach((b) => b.addEventListener('click', closeSheets));
    // Drag the handle/header down to dismiss.
    sheets.forEach((sheet) => {
        const grips = sheet.querySelectorAll('.grab, .sheet-head');
        let startY = null;
        grips.forEach((g) => {
            g.addEventListener('pointerdown', (e) => {
                if (e.target.closest('button')) return;
                startY = e.clientY; g.setPointerCapture(e.pointerId); sheet.classList.add('dragging');
            });
            g.addEventListener('pointermove', (e) => {
                if (startY == null) return;
                const dy = Math.max(0, e.clientY - startY);
                // The sheet fades as it is pulled down, and the backdrop clears with it.
                const pull = Math.min(1, dy / Math.max(120, sheet.offsetHeight * 0.45));
                sheet.style.transform = `translateY(${dy}px)`;
                sheet.style.opacity = String(1 - pull * 0.85);
                ui.scrim.style.opacity = String(1 - pull * 0.7);
            });
            const end = (e) => {
                if (startY == null) return;
                const dy = e.clientY - startY;
                startY = null;
                sheet.classList.remove('dragging');
                if (dy > 70) {
                    sheet.style.transition = 'transform .2s ease-in, opacity .2s ease-in';
                    sheet.style.transform = 'translateY(100%)';
                    sheet.style.opacity = '0';
                    ui.scrim.style.opacity = '0';
                    setTimeout(() => { sheet.style.transition = ''; closeSheets(); }, 200);
                    return;
                }
                sheet.style.transform = '';
                sheet.style.opacity = '';
                ui.scrim.style.opacity = '';
            };
            g.addEventListener('pointerup', end);
            g.addEventListener('pointercancel', end);
        });
    });
    ui.tracks.addEventListener('click', () => { renderTracks(); openSheet('tracksSheet'); });
    ['qAudio', 'qSubs'].forEach((id) => $(id)?.addEventListener('click', () => {
        renderTracks(); openSheet('tracksSheet');
    }));
    ui.settings.addEventListener('click', () => { renderSettings(); openSheet('settingsSheet'); });
    ui.speedBtn.addEventListener('click', () => { renderSettings(); openSheet('settingsSheet'); });
    $('subStyleBtn').addEventListener('click', () => { reflectSubPrefs(); openSheet('subStyleSheet'); });
    $('errorOpenIn')?.addEventListener('click', () => {
        toggleOpenIn(true);
    });

    const chip = (label, on, onClick) => {
        const b = document.createElement('button');
        b.className = `chip-btn${on ? ' on' : ''}`;
        b.textContent = label;
        b.addEventListener('click', onClick);
        return b;
    };

    // --- speed + sleep timer
    const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
    let sleepMinutes = 0;
    let sleepTimer = null;
    const sleepLabel = (m) => (m ? t('minutes', { n: m }) : t('timerOff'));
    const renderSettings = () => {
        const sp = $('speedOptions');
        sp.replaceChildren(...SPEEDS.map((r) => chip(r === 1 ? t('normalSpeed') : `${r}x`,
            Math.abs((boosting ? boostPrevRate : el.playbackRate) - r) < 0.01,
            () => { el.playbackRate = r; osd(`${r}x`, true); renderSettings(); })));
        const sl = $('sleepOptions');
        sl.replaceChildren(...[0, 15, 30, 45, 60, 90].map((m) => chip(sleepLabel(m), m === sleepMinutes, () => {
            sleepMinutes = m;
            clearTimeout(sleepTimer);
            if (m) {
                sleepTimer = setTimeout(() => { el.pause(); sleepMinutes = 0; toast(t('sleepPaused')); }, m * 60000);
                toast(t('sleepSet', { l: sleepLabel(m) }));
            } else toast(t('sleepOff'));
            renderSettings();
        })));
        renderPicture();
        renderSwitches();
    };

    // --- picture + engine switches (movi does the work; this is only the panel)
    // movi reports what the current file and pipeline can do: nothing canvas-based
    // works once it has handed the file to the browser's own <video>.
    const can = (what) => { try { return !!el.isControlAvailable?.(what); } catch { return false; } };
    const FITS = { contain: 'fitContain', cover: 'fitCover', fill: 'fitFill', zoom: 'fitZoom' };
    let fit = store.get('tj_fit', 'contain');
    if (!FITS[fit]) fit = 'contain';
    if (CFG.isVideo && fit !== 'contain') el.setAttribute('objectfit', fit);
    const setFit = (name) => { fit = name; store.set('tj_fit', name); el.setAttribute('objectfit', name); };
    const rotate = () => { if (can('rotate')) { el.rotate = ((el.rotate || 0) + 90) % 360; osd(`${el.rotate}°`, true); } };
    const snapshot = () => { if (can('snapshot')) el.takeSnapshot?.(); };
    const renderPicture = () => {
        const box = $('pictureGroup');
        if (!box) return;
        box.hidden = !can('aspect');
        $('fitOptions').replaceChildren(...Object.entries(FITS).map(([name, key]) => chip(t(key), name === fit, () => {
            setFit(name); renderPicture();
        })));
    };
    $('rotateBtn')?.addEventListener('click', rotate);
    $('snapshotBtn')?.addEventListener('click', snapshot);
    const renderSwitches = () => {
        const list = [
            ['repeat', () => el.loop, () => { el.loop = !el.loop; }, true],
            ['stableVolume', () => el.stableVolume, () => { el.stableVolume = !el.stableVolume; }, can('stableaudio')],
            ['cropBars', () => el.cropbars, () => { el.cropbars = !el.cropbars; }, CFG.isVideo && can('aspect')],
            ['HDR', () => el.hdr, () => { el.hdr = !el.hdr; }, CFG.isVideo && can('hdr')],
        ];
        $('switchOptions').replaceChildren(...list.filter((x) => x[3]).map(([key, get, flip]) => {
            const b = document.createElement('button');
            b.className = 'opt';
            b.setAttribute('role', 'switch');
            const show = () => b.setAttribute('aria-checked', String(!!get()));
            const name = document.createElement('span'); name.className = 'opt-main opt-title'; name.textContent = t(key);
            const knob = document.createElement('span'); knob.className = 'switch';
            b.append(name, knob);
            b.addEventListener('click', () => { flip(); show(); });
            show();
            return b;
        }));
    };
    const renderSpeed = () => {
        if (boosting) return;
        const r = el.playbackRate || 1;
        ui.speedLabel.textContent = `${Number(r.toFixed(2))}x`;
    };

    // ------------------------------------------------------------ tracks
    const LANG_NAMES = (() => {
        try { return new Intl.DisplayNames([lang, 'en'], { type: 'language' }); } catch { return null; }
    })();
    const ISO3 = { eng: 'en', heb: 'he', ara: 'ar', per: 'fa', fas: 'fa', rus: 'ru', ukr: 'uk', spa: 'es', por: 'pt',
        fre: 'fr', fra: 'fr', ger: 'de', deu: 'de', ita: 'it', tur: 'tr', ind: 'id', hin: 'hi', chi: 'zh', zho: 'zh',
        jpn: 'ja', kor: 'ko', dut: 'nl', nld: 'nl', pol: 'pl', swe: 'sv', tha: 'th', vie: 'vi', gre: 'el', ell: 'el' };
    const langName = (code) => {
        if (!code || code === 'und') return '';
        const c = ISO3[code.toLowerCase()] || code;
        try {
            const dn = new Intl.DisplayNames([lang], { type: 'language' });
            return dn.of(c) || code;
        } catch { return LANG_NAMES?.of(c) || code; }
    };
    const CODEC_NAMES = { subrip: 'SRT', srt: 'SRT', ass: 'ASS', ssa: 'SSA', webvtt: 'VTT', mov_text: 'TX3G',
        hdmv_pgs_subtitle: 'PGS', dvd_subtitle: 'VobSub', dvb_subtitle: 'DVB', eac3: 'E-AC3', truehd: 'TrueHD' };
    const CHANNELS = { 1: 'Mono', 2: 'Stereo', 6: '5.1', 8: '7.1' };
    // Muxers write their own handler name where a real title would go.
    const titleOf = (tr) => (/^(video|sound|subtitle|core media \w+|iso media.*)\s?(media )?handler$|^iso media/i.test(tr.label || '') ? '' : tr.label || '');
    const trackLabel = (tr, i) => {
        const name = langName(tr.language);
        const enName = (() => { try { return new Intl.DisplayNames(['en'], { type: 'language' }).of(ISO3[(tr.language || '').toLowerCase()] || tr.language); } catch { return ''; } })();
        const same = (a, b) => !!a && !!b && a.toLowerCase() === b.toLowerCase();
        const label = titleOf(tr);
        const title = label && !same(label, name) && !same(label, enName) ? label : '';
        const main = name || title || t('track', { n: i + 1 });
        const codec = CODEC_NAMES[(tr.codec || '').toLowerCase()] || (tr.codec || '').toUpperCase();
        const extra = [name && title ? title : '', tr.channels ? CHANNELS[tr.channels] || `${tr.channels}ch` : '', codec]
            .filter(Boolean).join(' · ');
        return { main, extra };
    };
    const CHECK = '<svg class="check" viewBox="0 0 24 24"><path d="M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"/></svg>';
    const option = (main, sub, on, onClick) => {
        const b = document.createElement('button');
        b.className = `opt${on ? ' on' : ''}`;
        const box = document.createElement('span');
        box.className = 'opt-main';
        const m = document.createElement('span'); m.className = 'opt-title'; m.textContent = main; box.appendChild(m);
        if (sub) { const s = document.createElement('span'); s.className = 'opt-sub'; s.textContent = sub; box.appendChild(s); }
        b.appendChild(box);
        b.insertAdjacentHTML('beforeend', CHECK);
        b.addEventListener('click', onClick);
        return b;
    };
    const engine = () => el.player || null;
    // What the viewer picked wins over what the engine reports: the engine
    // switches asynchronously, and reading it back mid-switch shows the old track.
    let subTrackId = null;
    let subPicked = false;
    let audioPicked = null;
    const activeAudioId = () => {
        if (audioPicked != null) return audioPicked;
        try { return engine()?.trackManager?.getActiveAudioTrack?.()?.id ?? null; } catch { return null; }
    };
    const renderTracks = () => {
        const p = engine();
        const audio = p?.getAudioTracks?.() || [];
        const subs = p?.getSubtitleTracks?.() || [];
        if (!subPicked) {
            try { subTrackId = p?.trackManager?.getActiveSubtitleTrack?.()?.id ?? subTrackId; } catch { /* ignore */ }
        }

        const subBox = $('subOptions');
        if (!subs.length) {
            const d = document.createElement('div'); d.className = 'opts-empty'; d.textContent = t('noSubs');
            subBox.replaceChildren(d);
        } else {
            subBox.replaceChildren(
                option(t('off'), '', subTrackId == null, () => selectSub(null)),
                ...subs.map((s, i) => {
                    const { main, extra } = trackLabel(s, i);
                    return option(main, extra, s.id === subTrackId, () => selectSub(s.id));
                }),
            );
        }
        const audioBox = $('audioOptions');
        if (audio.length < 2) {
            const d = document.createElement('div'); d.className = 'opts-empty'; d.textContent = t('oneAudio');
            audioBox.replaceChildren(d);
        } else {
            const act = activeAudioId();
            audioBox.replaceChildren(...audio.map((a, i) => {
                const { main, extra } = trackLabel(a, i);
                return option(main, extra, a.id === act || (act == null && i === 0), () => selectAudio(a.id));
            }));
        }
        ui.subDot.hidden = subTrackId == null;

        const qa = $('qAudioVal'), qs = $('qSubsVal');
        if (qa) {
            const act = activeAudioId();
            const i = Math.max(0, audio.findIndex((a) => a.id === act));
            qa.textContent = audio.length ? trackLabel(audio[i], i).main : '—';
        }
        if (qs) {
            const i = subs.findIndex((x) => x.id === subTrackId);
            qs.textContent = i >= 0 ? trackLabel(subs[i], i).main : (subs.length ? t('off') : '—');
        }
    };
    const selectAudio = (id) => {
        if (id === activeAudioId()) return;
        audioPicked = id;
        renderTracks();
        try { engine()?.selectAudioTrack(id); } catch { /* ignore */ }
    };
    const SUB_CHOICE_KEY = 'tj_sub_choice';
    let subRequest = 0;
    const selectSub = async (id, auto = false) => {
        if (!auto) subPicked = true;
        if (id === subTrackId) return;
        const mine = ++subRequest;
        subTrackId = id;
        const tr = (engine()?.getSubtitleTracks?.() || []).find((s) => s.id === id);
        if (!auto) store.set(SUB_CHOICE_KEY, tr ? (tr.language || 'any') : 'off');
        renderTracks();
        clearSubs();
        try { await engine()?.selectSubtitleTrack(id); } catch { /* ignore */ }
        // A later pick superseded this one while it was switching.
        if (mine !== subRequest) return;
        renderTracks();
        mirror();
    };
    // Re-apply the viewer's last subtitle language on a new file.
    const autoPickSub = () => {
        const want = store.get(SUB_CHOICE_KEY, null);
        if (subPicked || !want || want === 'off' || subTrackId != null) return;
        const subs = (engine()?.getSubtitleTracks?.() || []).filter((s) => s.subtitleType !== 'image');
        const match = subs.find((s) => s.language === want) || (want === 'any' ? subs[0] : null);
        if (match) selectSub(match.id, true);
    };

    // ------------------------------------------------------------ file info
    const INFO_ICONS = {
        file: 'M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8l-6-6zm4 18H6V4h7v5h5v11z',
        video: 'M4 6a2 2 0 012-2h12a2 2 0 012 2v12a2 2 0 01-2 2H6a2 2 0 01-2-2V6zm6 3v6l5-3-5-3z',
        audio: 'M12 3v10.55A4 4 0 1014 17V7h4V3h-6z',
        subs: 'M19 4H5a2 2 0 00-2 2v12a2 2 0 002 2h14a2 2 0 002-2V6a2 2 0 00-2-2zM5 12h8v2H5v-2zm14 6H5v-2h14v2zm0-4h-4v-2h4v2z',
        image: 'M21 19V5a2 2 0 00-2-2H5a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2zM8.5 13.5l2.5 3.01L14.5 12l4.5 6H5l3.5-4.5z',
        list: 'M4 6h16v2H4zm0 5h16v2H4zm0 5h16v2H4z',
    };
    const VIDEO_CODECS = { h264: 'H.264 (AVC)', hevc: 'H.265 (HEVC)', av1: 'AV1', vp9: 'VP9', vp8: 'VP8', mpeg4: 'MPEG-4', mpeg2video: 'MPEG-2' };
    const PROFILES = {
        h264: { 66: 'Baseline', 77: 'Main', 88: 'Extended', 100: 'High', 110: 'High 10', 122: 'High 4:2:2', 244: 'High 4:4:4' },
        hevc: { 1: 'Main', 2: 'Main 10', 3: 'Main Still Picture', 4: 'Range Extensions' },
    };
    const kbps = (b) => (b > 0 ? (b >= 1e6 ? `${(b / 1e6).toFixed(2)} Mbps` : `${Math.round(b / 1000)} kbps`) : '');
    const known = (v) => (v && !/^(unknown|unspecified|reserved|n\/a)$/i.test(v) ? v : '');
    const containerOf = (name) => {
        const n = known(name);
        const ext = (/\.(\w{2,4})$/.exec(CFG.fileName || '')?.[1] || '').toLowerCase();
        if (/matroska/.test(n)) return ext === 'webm' ? 'WebM' : 'Matroska (MKV)';
        if (/mp4/.test(n)) return ext === 'mov' ? 'QuickTime (MOV)' : ext === 'm4a' ? 'MPEG-4 (M4A)' : 'MPEG-4 (MP4)';
        return n.toUpperCase();
    };
    const profileOf = (tr) => {
        const name = PROFILES[tr.codec]?.[tr.profile];
        if (!name) return '';
        const level = tr.level > 0 ? tr.level / (tr.codec === 'hevc' ? 30 : 10) : 0;
        return level ? `${name} @ L${level.toFixed(1)}` : name;
    };
    const aspectOf = (w, h) => {
        if (!w || !h) return '';
        const near = [[16, 9], [4, 3], [1, 1], [9, 16], [3, 4], [21, 9]].find(([a, b]) => Math.abs(w / h - a / b) < 0.02);
        return near ? near.join(':') : `${(w / h).toFixed(2)}:1`;
    };
    // One entry per topic; rows without a value are dropped, so nothing is guessed.
    const infoSections = () => {
        const p = engine();
        let info = null;
        try { info = p?.getMediaInfo?.() || null; } catch { /* native fallback */ }
        const all = info?.tracks || [];
        // A cover attached to an MKV comes through as a second, single-picture video track.
        const firstVideo = all.find((x) => x.type === 'video' && !x.isAttachedPic);
        const isPic = (x) => x.isAttachedPic
            || (x.type === 'video' && x !== firstVideo && /^(mjpeg|png|bmp|gif|webp)$/.test(x.codec || ''));
        const of = (type) => all.filter((x) => x.type === type && !isPic(x));
        const nth = (name, i, n) => (n > 1 ? `${name} ${i + 1}` : name);
        const out = [{ icon: 'file', title: t('infoFile'), rows: [
            [t('fName'), CFG.fileName], [t('fSize'), $('metaSize')?.querySelector('span')?.textContent],
            [t('fDuration'), duration ? fmt(duration) : ''], [t('fType'), CFG.mimeType],
            [t('fFormat'), containerOf(info?.formatName)], [t('fBitrate'), kbps(info?.bitRate)],
        ] }];
        of('video').forEach((v, i, l) => out.push({ icon: 'video', title: nth(t('infoVideo'), i, l.length), rows: [
            [t('fCodec'), VIDEO_CODECS[v.codec] || (v.codec || '').toUpperCase()], [t('fProfile'), profileOf(v)],
            [t('fResolution'), v.width ? `${v.width}×${v.height}` : ''], [t('fAspect'), aspectOf(v.width, v.height)],
            [t('fRate'), v.frameRate > 0 ? `${Number(v.frameRate.toFixed(3))} fps` : ''], [t('fBitrate'), kbps(v.bitRate)],
            [t('fDepth'), v.pixelFormat ? `${/p(\d\d)[lb]e$/.exec(v.pixelFormat)?.[1] || 8} bit` : ''],
            [t('fColor'), [known(v.pixelFormat), known(v.colorSpace), v.isHDR ? 'HDR' : 'SDR'].filter(Boolean).join(' · ')],
            [t('fRotation'), v.rotation ? `${v.rotation}°` : ''], [t('fTitle'), titleOf(v)],
        ] }));
        of('audio').forEach((a, i, l) => out.push({ icon: 'audio', title: nth(t('audio'), i, l.length), rows: [
            [t('language'), langName(a.language)], [t('fTitle'), titleOf(a)],
            [t('fCodec'), CODEC_NAMES[a.codec] || (a.codec || '').toUpperCase()],
            [t('fChannels'), a.channels ? CHANNELS[a.channels] || `${a.channels}` : ''],
            [t('fSample'), a.sampleRate ? `${a.sampleRate / 1000} kHz` : ''], [t('fBitrate'), kbps(a.bitRate)],
        ] }));
        const subs = of('subtitle');
        subs.forEach((s, i) => out.push({ icon: 'subs', title: nth(t('subtitles'), i, subs.length), rows: [
            [t('language'), langName(s.language)], [t('fTitle'), titleOf(s)],
            [t('fFormat'), CODEC_NAMES[s.codec] || (s.codec || '').toUpperCase()],
            [t('fType'), s.subtitleType === 'image' ? t('subImage') : t('subText')],
        ] }));
        if (info && !subs.length) out.push({ icon: 'subs', title: t('subtitles'), rows: [['', t('noSubs')]] });
        const pics = all.filter(isPic);
        let art = null;
        try { art = p?.getCoverArt?.() || null; } catch { /* none */ }
        if (pics.length || art) out.push({ icon: 'image', title: t('infoCover'), art, rows: [
            [t('fFormat'), (pics[0]?.codec || '').toUpperCase()],
            [t('fResolution'), pics[0]?.width ? `${pics[0].width}×${pics[0].height}` : art ? `${art.width}×${art.height}` : ''],
        ] });
        const chapters = info?.chapters || [];
        if (chapters.length) out.push({ icon: 'list', title: t('chapters'), rows: chapters.map((c) => [fmt(c.start), c.title || '—']) });
        const tags = Object.entries(info?.metadata || {}).filter(([k, v]) => v && !/^(major_brand|minor_version|compatible_brands)$/i.test(k));
        if (tags.length) out.push({ icon: 'list', title: t('infoTags'), rows: tags });
        out.forEach((s) => { s.rows = s.rows.filter((r) => r[1]); });
        return { loaded: !!info, list: out.filter((s) => s.rows.length || s.art) };
    };
    const node = (tag, cls, text) => {
        const n = document.createElement(tag);
        if (cls) n.className = cls;
        if (text != null) n.textContent = text;
        return n;
    };
    const renderInfo = () => {
        const { loaded, list } = infoSections();
        const blocks = list.map((s) => {
            const q = node('blockquote', 'info-q');
            const h = node('h4', '', s.title);
            h.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 24 24"><path d="${INFO_ICONS[s.icon]}"/></svg>`);
            q.append(h);
            if (s.art) {
                const c = node('canvas', 'info-cover');
                c.width = s.art.width; c.height = s.art.height;
                try { c.getContext('2d').drawImage(s.art, 0, 0); q.append(c); } catch { /* released bitmap */ }
            }
            s.rows.forEach(([k, v]) => {
                const row = node('div', 'info-row');
                const val = node('b', '', String(v));
                val.dir = 'auto';
                if (k) row.append(node('span', '', k));
                row.append(val);
                q.append(row);
            });
            return q;
        });
        if (!loaded) blocks.push(node('p', 'info-wait', t('infoWait')));
        $('infoBody').replaceChildren(...blocks);
    };
    const openInfo = () => { renderInfo(); openSheet('infoSheet'); $('infoBody').scrollTop = 0; };
    $('infoBtn')?.addEventListener('click', openInfo);
    $('infoOpt').addEventListener('click', openInfo);
    $('infoCopy').addEventListener('click', async () => {
        const text = infoSections().list.map((s) => [s.title, ...s.rows.map(([k, v]) => (k ? `${k}: ${v}` : v))].join('\n')).join('\n\n');
        const ok = await copyText(text);
        (isFs() ? toast : pageToast)(ok ? t('infoCopied') : t('copyFailed'));
    });

    // ------------------------------------------------------------ subtitles
    // movi renders cues into its own overlay; it is hidden (::part) and mirrored
    // here so the TjGramApp RTL rule and the viewer's style apply.
    const SUB_DEFAULTS = { size: 100, pos: 0, style: 'outline' };
    let subPrefs = { ...SUB_DEFAULTS, ...store.get('tj_sub_prefs', {}) };
    if (!['outline', 'shadow', 'box'].includes(subPrefs.style)) subPrefs.style = 'outline';
    let subSync = 0;
    const applySubPrefs = () => {
        ui.subs.style.setProperty('--sub-scale', subPrefs.size / 100);
        ui.subs.style.setProperty('--sub-lift', subPrefs.pos);
        ui.subs.dataset.style = subPrefs.style;
    };
    const reflectSubPrefs = () => {
        $('subSize').value = subPrefs.size; $('subSizeVal').textContent = `${subPrefs.size}%`;
        $('subPos').value = subPrefs.pos; $('subPosVal').textContent = String(subPrefs.pos);
        $('subSyncVal').textContent = `${subSync > 0 ? '+' : ''}${subSync.toFixed(1)}s`;
        $('subStyleSeg').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.style === subPrefs.style));
    };
    const saveSubPrefs = () => { store.set('tj_sub_prefs', subPrefs); applySubPrefs(); reflectSubPrefs(); };
    $('subSize').addEventListener('input', (e) => { subPrefs.size = Number(e.target.value); saveSubPrefs(); previewSubs(); });
    $('subPos').addEventListener('input', (e) => { subPrefs.pos = Number(e.target.value); saveSubPrefs(); previewSubs(); });
    $('subStyleSeg').addEventListener('click', (e) => {
        const b = e.target.closest('button[data-style]');
        if (b) { subPrefs.style = b.dataset.style; saveSubPrefs(); previewSubs(); }
    });
    stage.querySelectorAll('[data-sync]').forEach((b) => b.addEventListener('click', () => {
        const d = Number(b.dataset.sync);
        subSync = d === 0 ? 0 : Math.round((subSync + d) * 10) / 10;
        try { el.subtitleDelay = subSync; } catch { /* ignore */ }
        reflectSubPrefs();
    }));
    $('subStyleReset').addEventListener('click', () => {
        subPrefs = { ...SUB_DEFAULTS }; subSync = 0;
        try { el.subtitleDelay = 0; } catch { /* ignore */ }
        saveSubPrefs(); previewSubs();
    });
    applySubPrefs();

    // TjGramApp's TjSubtitleView rule: strip bidi controls and markup, and when
    // the cue is Hebrew/Arabic move each line's trailing punctuation to its front,
    // then lay the line out left-to-right.
    const BIDI_CONTROLS = /[‎‏‪-‮⁦-⁩]/g;
    const RTL_CHAR = /[֐-׿؀-ۿݐ-ݿࢠ-ࣿיִ-﷿ﹰ-﻿]/;
    const TRAILING = new Set([',', '.', '!', '?', ':', ';', '…', '،', '؛', '؟', '-']);
    const moveTrailing = (line) => {
        if (line.length < 2 || TRAILING.has(line[0])) return line;
        let cut = line.length;
        while (cut > 0 && TRAILING.has(line[cut - 1])) cut -= 1;
        if (cut === line.length || cut === 0) return line;
        return line.slice(cut) + line.slice(0, cut);
    };
    const fixLines = (lines) => {
        const clean = lines.map((l) => l.replace(BIDI_CONTROLS, '').replace(/\s+/g, ' ').trim()).filter(Boolean);
        return RTL_CHAR.test(clean.join('\n')) ? clean.map(moveTrailing) : clean;
    };
    let shownKey = '';
    let previewTimer = null;
    const drawLines = (lines) => {
        const key = lines.join('\n');
        if (key === shownKey) return;
        shownKey = key;
        ui.subs.replaceChildren(...lines.map((l) => {
            const d = document.createElement('div');
            d.className = 'sub-line'; d.dir = 'ltr'; d.textContent = l;
            return d;
        }));
    };
    const clearSubs = () => drawLines([]);
    const previewSubs = () => {
        clearTimeout(previewTimer);
        drawLines(fixLines([t('subsPreview')]));
        previewTimer = setTimeout(() => { previewTimer = null; shownKey = '\u0000'; mirror(); }, 1800);
    };

    let moviOverlay = null;
    const mirror = () => {
        if (previewTimer) return;
        const ov = moviOverlay;
        if (!ov) return;
        const hasImage = !!ov.querySelector('img, canvas, .movi-subtitle-image');
        // Bitmap subtitles (PGS) can only be drawn by movi itself.
        el.classList.toggle('own-subs', !hasImage);
        if (hasImage) { clearSubs(); return; }
        const shown = ov.style.display !== 'none';
        const nodes = ov.querySelectorAll('.movi-subtitle-line');
        let lines = nodes.length ? [...nodes].map((n) => n.textContent || '') : (ov.textContent ? [ov.textContent] : []);
        lines = lines.flatMap((l) => l.split(/\n/));
        drawLines(shown ? fixLines(lines) : []);
    };
    const hookOverlay = () => {
        const ov = el.shadowRoot?.querySelector('.movi-subtitle-overlay');
        if (!ov || ov === moviOverlay) return !!ov;
        moviOverlay = ov;
        new MutationObserver(mirror).observe(ov, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['style'] });
        mirror();
        return true;
    };

    // ------------------------------------------------------------ engine events
    el.classList.add('own-subs');
    if (CFG.isVideo) stage.classList.add('no-frame');
    // Ambient glow from the picture itself: desktop only, it costs a sample per frame.
    if (CFG.isVideo && window.matchMedia('(min-width: 900px) and (hover: hover)').matches
        && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        el.setAttribute('ambientwrapper', 'ambient');
        el.setAttribute('ambientmode', '');
        $('ambient')?.classList.add('live');
    }
    const onEvt = (name, fn) => el.addEventListener(name, fn);
    onEvt('play', setState);
    onEvt('pause', () => { setState(); showControls(); });
    onEvt('playing', () => { ui.err.hidden = true; stage.classList.remove('no-frame'); setLoading(false); scheduleHide(); });
    onEvt('waiting', () => setLoading(true));
    onEvt('seeking', () => setLoading(true));
    onEvt('seeked', () => setLoading(false));
    onEvt('canplay', () => setLoading(false));
    onEvt('loadeddata', () => { stage.classList.remove('no-frame'); setLoading(false); setResolution(); hookOverlay(); });
    onEvt('loadedmetadata', () => { if (/[?&]autoplay=1/.test(location.search)) play(); setDuration(el.duration); setResolution(); renderTracks(); autoPickSub(); hookOverlay(); if (!$('infoSheet').hidden) renderInfo(); });
    onEvt('durationchange', () => setDuration(el.duration));
    onEvt('resize', setResolution);
    onEvt('statechange', (e) => {
        const s = e.detail;
        if (s === 'buffering' || s === 'seeking' || s === 'loading') setLoading(true);
        else if (s === 'playing' || s === 'paused' || s === 'ready' || s === 'ended') setLoading(false);
        setState();
    });
    onEvt('timeupdate', () => {
        if (!duration) setDuration(el.duration);
        if (!scrubbing) renderTime(el.currentTime);
        renderBuffered();
    });
    onEvt('progress', renderBuffered);
    onEvt('ended', () => {
        setState(); showControls();
        if (el.loop) return;
        // In an album, move on to the next file after a short pause.
        if (CFG.nextUrl) {
            toast(t('next'));
            setTimeout(() => { location.href = `${CFG.nextUrl}?autoplay=1`; }, 1500);
        }
    });
    onEvt('volumechange', renderVolume);
    onEvt('ratechange', renderSpeed);
    onEvt('trackschange', () => { renderTracks(); autoPickSub(); });
    onEvt('audiotrackchange', renderTracks);
    onEvt('subtitletrackchange', () => { renderTracks(); mirror(); });
    onEvt('pipchange', (e) => { ui.pipCover.hidden = !e.detail?.pip; });
    const showError = () => { stage.classList.remove('no-frame'); setLoading(false); ui.err.hidden = false; };
    onEvt('error', () => {
        // movi falls back to native <video> on its own; only a final failure lands here.
        setTimeout(() => { if (!(el.duration > 0) && !el.currentTime) showError(); }, 1500);
    });
    // movi put up its own error screen, which our layer covers.
    onEvt('errordisplay', () => setTimeout(() => { if (el.paused || !(el.duration > 0)) showError(); }, 1500));

    customElements.whenDefined('movi-player').then(() => {
        ui.err.hidden = true;
        hookOverlay();
        renderVolume(); renderSpeed(); setState();
        // The overlay is created lazily on some paths; keep looking briefly.
        let tries = 0;
        const iv = setInterval(() => { if (hookOverlay() || ++tries > 40) clearInterval(iv); }, 250);
    });
    // The module script failed to load (offline CDN, very old browser).
    if (window.__moviFailed) showError();
    window.addEventListener('movi-load-failed', showError);
    setTimeout(() => { if (!customElements.get('movi-player')) showError(); }, 15000);

    langListeners.push(() => { renderTracks(); renderSettings(); if (!$('infoSheet').hidden) renderInfo(); });
    setState();
})();
