// =============================================================================
// 三国杀酒馆 · 前端公共工具（纯 UI，不含任何规则判断）
// -----------------------------------------------------------------------------
// 提供给所有页面：
//   - 牌面渲染 cardHTML()、牌名/花色/点数文本
//   - 勾玉（阴阳鱼）体力 hpHTML()、势力/身份印章
//   - 线描图标（<span class="ic" data-icon="gear"> 自动填充）
//   - 主题：夜墨 / 暖纸 / 跟随系统（对局页锁定夜墨）
//   - 详情浮窗：电脑悬停、手机长按卡牌或技能时显示说明
//   - 安全存储（隐私模式下不抛错）、提示条、fetchJSON
// 依赖：card_info.js（可选，提供卡牌说明与插画表；缺失时仍能渲染牌面）
// =============================================================================
(function (global) {
    'use strict';

    // ------------------------------------------------------------------ 常量表
    const SUIT = {
        spade: { sym: '♠', red: false, name: '黑桃' },
        heart: { sym: '♥', red: true, name: '红桃' },
        club: { sym: '♣', red: false, name: '梅花' },
        diamond: { sym: '♦', red: true, name: '方块' }
    };
    const RANK = { 1: 'A', 11: 'J', 12: 'Q', 13: 'K' };

    // 卡牌插画与说明来自 card_info.js；这里保留最小兜底，防止脚本加载顺序出错时整页白屏。
    const CARD_ART = global.SGS_CARD_ART || { '杀': 'sha', '闪': 'shan', '桃': 'tao' };
    const CARD_INFO = global.SGS_CARD_INFO || {};
    // 属性杀：牌名仍是“杀”，属性来自牌的 nature 字段（fire / thunder）。牌面写“火杀 / 雷杀”。
    const NATURE_INFO = global.SGS_NATURE_INFO || {
        fire: { name: '火杀', type: '基本', text: '' }, thunder: { name: '雷杀', type: '基本', text: '' }
    };
    const NATURE_SHORT = { fire: '火', thunder: '雷' };
    /** 只有【杀】带属性；返回 'fire' / 'thunder' / ''。 */
    function natureOf(card) {
        return card && card.name === '杀' && NATURE_INFO[card.nature] ? card.nature : '';
    }
    /** 日志用的带括号牌名：火【杀】、雷【杀】、【闪】。 */
    function bracketName(card) {
        const n = natureOf(card);
        return (n ? NATURE_SHORT[n] : '') + '【' + ((card && card.name) || '') + '】';
    }
    /** 牌面/日志用的显示名：火杀、雷杀，其余原样。 */
    function displayName(card) {
        const n = natureOf(card);
        return n ? NATURE_INFO[n].name : ((card && card.name) || '');
    }

    // 延时锦囊在判定区里显示的单字
    const DELAYED = { '乐不思蜀': '乐', '兵粮寸断': '兵', '闪电': '电' };
    const EQUIP_SLOT = {
        weapon: { short: '武', name: '武器' },
        armor: { short: '防', name: '防具' },
        plus_horse: { short: '+1', name: '防御马' },
        minus_horse: { short: '-1', name: '进攻马' }
    };
    const EQUIP_ORDER = ['weapon', 'armor', 'plus_horse', 'minus_horse'];

    const IDENTITY = {
        lord: { short: '主', name: '主公' },
        loyalist: { short: '忠', name: '忠臣' },
        rebel: { short: '反', name: '反贼' },
        spy: { short: '内', name: '内奸' },
        team_a: { short: 'A', name: 'A队' },
        team_b: { short: 'B', name: 'B队' },
        landlord: { short: '主', name: '地主' },
        farmer: { short: '农', name: '农民' }
    };
    const WINNER = { lord: '主公与忠臣', rebel: '反贼', spy: '内奸', team_a: 'A队', team_b: 'B队', landlord: '地主', farmer: '农民', draw: '平局', aborted: '对局终止' };
    const PHASE = { prepare: '准备阶段', judge: '判定阶段', draw: '摸牌阶段', play: '出牌阶段', discard: '弃牌阶段', end: '结束阶段', none: '' };
    // 阶段栏用的单字与顺序
    const PHASE_ORDER = ['prepare', 'judge', 'draw', 'play', 'discard', 'end'];
    const PHASE_SHORT = { prepare: '准', judge: '判', draw: '摸', play: '出', discard: '弃', end: '结' };

    const SKILL_TAG = { lord: '主公技', locked: '锁定技', limited: '限定技', awaken: '觉醒技', active: '主动技', trigger: '触发技' };

    // ------------------------------------------------------------------ 文本工具
    /** HTML 转义：所有来自服务器或用户输入的文字在拼接进 innerHTML 前都必须经过它。 */
    function esc(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }

    /** 点数显示：1→A，11→J，12→Q，13→K。 */
    function rankText(rank) {
        const n = Number(rank);
        return RANK[n] || (Number.isFinite(n) && n > 0 ? String(n) : '');
    }

    function suitInfo(suit) { return SUIT[suit] || { sym: '', red: false, name: '' }; }

    /** “♠7 杀”这样的一行文字，用于日志与无障碍标签。 */
    function cardLabel(card) {
        if (!card) return '';
        const s = suitInfo(card.suit);
        return s.sym + rankText(card.rank) + ' ' + displayName(card);
    }

    function cardArtURL(name) {
        const key = CARD_ART[name];
        return key ? 'assets/cards/' + key + '.png' : '';
    }

    // ------------------------------------------------------------------ 牌面
    /**
     * 渲染一张牌，返回 HTML 字符串。
     * opts:
     *   cls      追加的 class（selected / can / dim / picked …）
     *   asName   技能转化后的牌名（如“当杀”），会显示一条腰封
     *   back     画牌背（暗置的牌）
     *   attrs    追加到根元素上的原始属性字符串
     *   mini     小号牌
     *   noDetail 不挂详情浮窗的数据属性
     */
    function cardHTML(card, opts) {
        opts = opts || {};
        const cls = ['card'];
        if (opts.mini) cls.push('mini');
        if (opts.cls) cls.push(opts.cls);
        const attrs = opts.attrs || '';
        if (opts.back || !card) {
            cls.push('back');
            return '<div class="' + cls.join(' ') + '" ' + attrs + '></div>';
        }
        const name = card.name || '?';
        const nature = natureOf(card);
        const shown = nature ? NATURE_INFO[nature].name : name;
        if (nature) cls.push('nat-' + nature);
        const s = suitInfo(card.suit);
        const art = cardArtURL(name);
        let typeTag = '';
        if (nature) typeTag = '<span class="c-nature ' + nature + '">' + NATURE_SHORT[nature] + '</span>';
        else if (DELAYED[name]) typeTag = '<span class="c-type delay">延时</span>';
        else if (card.card_type === 'trick') typeTag = '<span class="c-type trick">锦囊</span>';
        else if (card.card_type === 'equipment') typeTag = '<span class="c-type equipment">装备</span>';
        const textArt = '<div class="c-art text-art" aria-hidden="true"' + (art ? ' hidden' : '') + '>' + esc(name.charAt(0)) + '</div>';
        const artHTML = textArt + (art ? '<img class="c-art card-paint" src="' + esc(art) +
            '" alt="" onerror="this.hidden=true;this.previousElementSibling.hidden=false">' : '');
        const corner = s.sym
            ? '<div class="c-corner ' + (s.red ? 'red' : 'black') + '"><span>' + esc(rankText(card.rank)) + '</span><span class="suit">' + s.sym + '</span></div>'
            : '';
        const asTag = opts.asName && opts.asName !== name ? '<div class="c-as">当' + esc(opts.asName) + '</div>' : '';
        const detail = opts.noDetail ? '' : cardDetailAttrs(card);
        // 牌名颜色跟随花色（W1）：红色花色用红字，其余用深色字
        const nameCls = 'c-name' + (shown.length > 3 ? ' long' : '') + (s.red ? ' red' : ' black');
        return '<div class="' + cls.join(' ') + '" ' + attrs + ' ' + detail + ' aria-label="' + esc(cardLabel(card)) + '">' +
            artHTML + corner + typeTag + asTag +
            '<div class="' + nameCls + '">' + esc(shown) + '</div></div>';
    }

    /** 详情浮窗需要的数据属性（牌名、花色、点数）。 */
    function cardDetailAttrs(card) {
        if (!card || !card.name) return '';
        return 'data-card-name="' + esc(card.name) + '"' +
            (natureOf(card) ? ' data-card-nature="' + natureOf(card) + '"' : '') +
            (card.suit ? ' data-card-suit="' + esc(card.suit) + '"' : '') +
            (card.rank ? ' data-card-rank="' + esc(card.rank) + '"' : '');
    }

    // ------------------------------------------------------------------ 勾玉（阴阳鱼）
    // 太极图的一半：起点在顶部，沿右侧大弧到底部，再用两段小弧做出“鱼头”和“鱼尾”。
    const GOUYU_FISH = 'M6 .4A5.6 5.6 0 0 1 6 11.6A2.8 2.8 0 0 1 6 6A2.8 2.8 0 0 0 6 .4Z';
    const GOUYU_EYE = '<circle class="eye" cx="6" cy="8.8" r="1"/>';

    /** 往页面里注入一次勾玉渐变定义（绿 / 黄 / 红）。 */
    function ensureGouyuDefs() {
        if (document.getElementById('sgsGouyuDefs')) return;
        const holder = document.createElement('div');
        holder.innerHTML = '<svg id="sgsGouyuDefs" width="0" height="0" style="position:absolute" aria-hidden="true"><defs>' +
            '<radialGradient id="gy-green" cx="35%" cy="70%" r="75%"><stop offset="0" stop-color="#d6ffc8"/><stop offset=".45" stop-color="#57c05a"/><stop offset="1" stop-color="#1d5a1f"/></radialGradient>' +
            '<radialGradient id="gy-yellow" cx="35%" cy="70%" r="75%"><stop offset="0" stop-color="#fff6c4"/><stop offset=".45" stop-color="#e4c24a"/><stop offset="1" stop-color="#7a5c10"/></radialGradient>' +
            '<radialGradient id="gy-red" cx="35%" cy="70%" r="75%"><stop offset="0" stop-color="#ffd0c4"/><stop offset=".45" stop-color="#d8422f"/><stop offset="1" stop-color="#6a130a"/></radialGradient>' +
            // 铁索连环用的钢灰渐变（W4.7）：chainSVG() 里 url(#steel) 引用它
            '<linearGradient id="steel" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#eef2f6"/><stop offset=".45" stop-color="#9aa6b2"/><stop offset="1" stop-color="#4a545e"/></linearGradient>' +
            '</defs></svg>';
        document.body.appendChild(holder.firstChild);
    }

    /** 体力比例对应的颜色：> 2/3 绿，> 1/3 黄，其余（含只剩 1 点）红。 */
    function hpColor(hp, max) {
        if (max <= 0) return 'r';
        const ratio = hp / max;
        if (hp <= 1 || ratio <= 1 / 3) return 'r';
        if (ratio <= 2 / 3) return 'y';
        return 'g';
    }

    /**
     * 体力条 HTML。体力上限超过 opts.limit（默认 5）时改为“1 颗勾玉 + 数字”，避免一长串。
     * opts.vertical 为 true 时竖排（武将框右侧用）。
     */
    function hpHTML(hp, max, opts) {
        opts = opts || {};
        hp = Math.max(0, Number(hp) || 0);
        max = Math.max(0, Number(max) || 0);
        const col = hpColor(hp, max);
        const one = (c) => '<svg class="gouyu ' + c + '" viewBox="0 0 12 12" aria-hidden="true"><path class="fish" d="' + GOUYU_FISH + '"/>' + GOUYU_EYE + '</svg>';
        const label = '体力 ' + hp + '/' + max;
        const cls = 'hp' + (opts.vertical ? ' vertical' : '');
        if (max > (opts.limit || 5)) {
            return '<span class="' + cls + '" role="img" aria-label="' + label + '">' + one(col) + '<span class="hp-num">' + hp + '/' + max + '</span></span>';
        }
        let html = '';
        for (let i = 0; i < max; i++) html += one(i < hp ? col : 'lost');
        return '<span class="' + cls + '" role="img" aria-label="' + label + '">' + html + '</span>';
    }

    // ------------------------------------------------------------------ 武将框装饰（W4）
    /** 四角云纹角花：放在武将框内侧最上层，pointer-events:none，CSS 用 tl/tr/bl/br 翻转到四个角。 */
    const CORNER_PATH = '<path d="M3 22V10a7 7 0 0 1 7-7h12" fill="none" stroke="#1c1105" stroke-width="4.4"/>' +
        '<path d="M3 22V10a7 7 0 0 1 7-7h12" fill="none" stroke="#f1cf78" stroke-width="2"/>' +
        '<path d="M7.6 15.6c-2.4 0-3.7-1.6-3.7-3.4s1.4-3.2 3.1-3.2 2.7 1.2 2.7 2.6-1 2.2-2.1 2.2" fill="none" stroke="#f1cf78" stroke-width="1.5"/>' +
        '<circle cx="22" cy="3" r="1.9" fill="#f1cf78"/><circle cx="3" cy="22" r="1.9" fill="#f1cf78"/>';
    function cornersHTML() {
        return ['tl', 'tr', 'bl', 'br'].map(k => '<svg class="cn ' + k + '" viewBox="0 0 24 24" aria-hidden="true">' + CORNER_PATH + '</svg>').join('');
    }

    /** 判定区闪电的白色闪电图标（W4.6）。 */
    const BOLT_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 2 5 13.5h5.6L9.5 22 19 9.8h-5.8z" fill="#fff"/></svg>';

    /**
     * 铁索连环：真铁链横贯头像（W4.7）。链环交替：偶数为椭圆环，奇数为扁条。
     * viewBox 固定 9 个链环宽，CSS 里拉满武将框宽度（preserveAspectRatio=none）。
     */
    function chainSVG() {
        const n = 9;
        let s = '';
        for (let i = 0; i < n; i++) {
            const x = i * 15;
            s += i % 2 === 0
                ? '<ellipse cx="' + (x + 7.5) + '" cy="9" rx="8.5" ry="5.6" fill="none" stroke="#1a1d22" stroke-width="5"/><ellipse cx="' + (x + 7.5) + '" cy="9" rx="8.5" ry="5.6" fill="none" stroke="url(#steel)" stroke-width="3"/>'
                : '<rect x="' + (x + 1) + '" y="6.6" width="13" height="4.8" rx="2.4" fill="#1a1d22"/><rect x="' + (x + 1.8) + '" y="7.4" width="11.4" height="3.2" rx="1.6" fill="url(#steel)"/>';
        }
        return '<svg viewBox="0 0 ' + (n * 15) + ' 18" preserveAspectRatio="none" aria-hidden="true">' + s + '</svg>';
    }

    // ------------------------------------------------------------------ 印章与立绘
    function identitySeal(identity, extraCls) {
        const info = IDENTITY[identity];
        const cls = 'seal ' + (info ? 'id-' + identity : 'id-unknown') + (extraCls ? ' ' + extraCls : '');
        return '<span class="' + cls + '" title="' + (info ? info.name : '身份未知') + '">' + (info ? info.short : '?') + '</span>';
    }
    function factionSeal(faction, extraCls) {
        const f = faction || '群';
        return '<span class="seal faction faction-' + esc(f) + (extraCls ? ' ' + extraCls : '') + '" title="' + esc(f) + '势力">' + esc(f) + '</span>';
    }
    // ---- 武将皮肤：服务器按档案保存，浏览器只认 hero_id -> 皮肤地址 ----
    // 皮肤表在 localStorage 里留一份副本（带档案 ID），页面脚本一加载就能同步读到，
    // 所以头像第一次渲染就是皮肤地址，不会“先默认图、再异步替换”。
    const SKIN_CACHE_KEY = 'skinMap';
    const PROFILE_ID_RE = /^[A-Za-z0-9_-]{1,128}$/;
    let skinMap = {};
    let skinsReadyPromise = Promise.resolve(false);
    function skinProfileId() {
        const id = store.get('profileId', '');
        return typeof id === 'string' && PROFILE_ID_RE.test(id) ? id : '';
    }
    function loadSkinCache() {
        const cached = store.get(SKIN_CACHE_KEY, null);
        skinMap = cached && cached.profile && cached.profile === skinProfileId() && cached.map && typeof cached.map === 'object' ? cached.map : {};
    }
    function defaultHeroImageURL(heroId) { return heroId ? 'assets/heroes/' + encodeURIComponent(heroId) + '.jpg' : ''; }
    function heroImageURL(heroId) { return (heroId && skinMap[heroId]) || defaultHeroImageURL(heroId); }
    /** 皮肤表变化后，把页面上已经画出来的头像改成新地址（只改地址不同的，不重复触发加载）。 */
    function repaintHeroImages() {
        document.querySelectorAll('img[data-hero-id]').forEach(img => {
            const next = heroImageURL(img.dataset.heroId);
            if (next && img.getAttribute('src') !== next) { delete img.dataset.skinFallbackChecked; img.setAttribute('src', next); }
        });
        document.querySelectorAll('[data-hero-placeholder]').forEach(div => {
            const hero = div.dataset.heroPlaceholder;
            const next = skinMap[hero];
            if (!next) return;
            const img = document.createElement('img');
            img.className = div.className.replace(/(^|\s)hero-fallback(?=\s|$)/g, '').trim();
            img.alt = div.dataset.heroLabel || '';
            img.dataset.heroId = hero;
            img.dataset.fallback = div.textContent;
            img.dataset.defaultSrc = defaultHeroImageURL(hero);
            img.addEventListener('error', () => imgFallback(img));
            img.src = next;
            div.replaceWith(img);
        });
    }
    /** 向服务器取当前档案的皮肤表；setSkinMap 供皮肤页在改动后直接写入，不必再请求。 */
    function setSkinMap(map, profile) {
        skinMap = map || {};
        store.set(SKIN_CACHE_KEY, { profile: profile || skinProfileId(), map: skinMap });
        repaintHeroImages();
        global.dispatchEvent(new CustomEvent('hero-skins-updated'));
    }
    function skinMapFromState(state) {
        const map = {};
        Object.keys((state && state.selection) || {}).forEach(id => { if (state.selection[id] && state.selection[id].url) map[id] = state.selection[id].url; });
        return map;
    }
    function refreshSkins() {
        const profile = skinProfileId();
        if (!profile || typeof fetch !== 'function') { skinsReadyPromise = Promise.resolve(false); return skinsReadyPromise; }
        skinsReadyPromise = fetch('/api/skins?profile_id=' + encodeURIComponent(profile), { cache: 'no-store' })
            .then(r => r.ok ? r.json() : Promise.reject(new Error('HTTP ' + r.status)))
            .then(state => {
                const map = skinMapFromState(state);
                if (JSON.stringify(map) !== JSON.stringify(skinMap) || (store.get(SKIN_CACHE_KEY, {}) || {}).profile !== profile) setSkinMap(map, profile);
                return true;
            })
            .catch(() => false);   // 服务器暂时取不到皮肤表：沿用本地副本，头像仍可用
        return skinsReadyPromise;
    }
    /** 武将立绘；图片缺失时先退回默认立绘，再用书法首字兜底（见 imgFallback）。 */
    function heroImgHTML(heroId, name, cls) {
        const fallback = esc(String(name || '?').replace(/^界/, '').charAt(0) || '?');
        if (!heroId) return '<div class="hero-fallback ' + esc(cls || '') + '">' + fallback + '</div>';
        const imageURL = heroImageURL(heroId);
        return '<img class="' + esc(cls || '') + '" src="' + esc(imageURL) + '" data-default-src="' + esc(defaultHeroImageURL(heroId)) + '" alt="' + esc(name || '') +
            '" data-hero-id="' + esc(heroId) + '" data-fallback="' + fallback + '" loading="lazy" onerror="SGS.imgFallback(this)">';
    }
    function imgFallback(img) {
        const fallbackSrc = img && img.dataset && img.dataset.defaultSrc;
        // 皮肤文件打不开（服务器丢了文件等）时，先试一次默认立绘
        if (fallbackSrc && !img.dataset.skinFallbackChecked && img.getAttribute('src') !== fallbackSrc) {
            img.dataset.skinFallbackChecked = '1';
            img.setAttribute('src', fallbackSrc);
            return;
        }
        replaceWithHeroFallback(img);
    }
    function replaceWithHeroFallback(img) {
        if (!img || !img.isConnected) return;
        const div = document.createElement('div');
        div.className = 'hero-fallback ' + (img.className || '');
        div.textContent = img.dataset.fallback || '?';
        if (img.dataset.heroId) {
            div.dataset.heroPlaceholder = img.dataset.heroId;
            div.dataset.heroLabel = img.alt;
        }
        img.replaceWith(div);
    }

    // ------------------------------------------------------------------ 线描图标
    // 24×24 视框，统一 1.6 线宽，颜色跟随文字（currentColor）。
    const ICONS = {
        gear: '<circle cx="12" cy="12" r="3.2"/><path d="M12 2.8l1.4 2.6 2.9-.8.7 2.9 2.9.8-.8 2.9 2.6 1.4-2.6 1.4.8 2.9-2.9.8-.7 2.9-2.9-.8L12 21.2l-1.4-2.6-2.9.8-.7-2.9-2.9-.8.8-2.9L2.8 12l2.6-1.4-.8-2.9 2.9-.8.7-2.9 2.9.8z"/>',
        exit: '<path d="M14 4h4.5a1.5 1.5 0 0 1 1.5 1.5v13a1.5 1.5 0 0 1-1.5 1.5H14"/><path d="M10 8l-4 4 4 4"/><path d="M6 12h10"/>',
        chat: '<path d="M4.5 5.5h15a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H11l-4.5 3.5V16.5h-2a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1z"/><path d="M8 10.2h8M8 13h5"/>',
        close: '<path d="M6 6l12 12M18 6L6 18"/>',
        back: '<path d="M15 5l-7 7 7 7"/>',
        sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6"/>',
        moon: '<path d="M19.5 14.5A8 8 0 1 1 9.5 4.5a6.5 6.5 0 0 0 10 10z"/>',
        book: '<path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H11v15H5.5A1.5 1.5 0 0 0 4 20.5z"/><path d="M20 5.5A1.5 1.5 0 0 0 18.5 4H13v15h5.5a1.5 1.5 0 0 1 1.5 1.5z"/>',
        scroll: '<path d="M7 4h11a2 2 0 0 1 0 4h-1v10a2 2 0 0 1-2 2H6a2 2 0 0 1 0-4h1z"/><path d="M10 9h4M10 12.5h4"/>'
    };
    function icon(name) {
        return '<span class="ic" aria-hidden="true"><svg viewBox="0 0 24 24">' + (ICONS[name] || '') + '</svg></span>';
    }
    /** 把页面里所有 <span class="ic" data-icon="xxx"></span> 填上 SVG。 */
    function hydrateIcons(root) {
        (root || document).querySelectorAll('.ic[data-icon]').forEach(el => {
            if (el.firstChild) return;
            el.innerHTML = '<svg viewBox="0 0 24 24">' + (ICONS[el.dataset.icon] || '') + '</svg>';
            el.setAttribute('aria-hidden', 'true');
        });
    }

    // ------------------------------------------------------------------ 主题
    /** 读取设置里的主题：dark（夜墨）/ light（暖纸）/ system（跟随系统）。 */
    function themeSetting() {
        try { return (JSON.parse(localStorage.getItem('globalSettings') || '{}').theme) || 'dark'; } catch (_) { return 'dark'; }
    }
    function resolveTheme(setting) {
        if (setting === 'system') return window.matchMedia && matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
        return setting === 'light' ? 'light' : 'dark';
    }
    /** 应用主题。 */
    function applyTheme(setting) {
        const root = document.documentElement;
        const theme = resolveTheme(setting || themeSetting());
        root.dataset.theme = theme;
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) meta.content = theme === 'light' ? '#ebe1c8' : '#17110c';
        document.querySelectorAll('[data-theme-toggle]').forEach(btn => {
            btn.innerHTML = icon(theme === 'light' ? 'moon' : 'sun');
            btn.setAttribute('aria-label', theme === 'light' ? '切换到夜墨主题' : '切换到暖纸主题');
            btn.title = btn.getAttribute('aria-label');
        });
    }
    /** 主题按钮：在夜墨与暖纸之间切换，并写回全局设置。 */
    function toggleTheme() {
        const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
        try {
            const s = JSON.parse(localStorage.getItem('globalSettings') || '{}');
            s.theme = next;
            localStorage.setItem('globalSettings', JSON.stringify(s));
        } catch (_) {}
        applyTheme(next);
    }

    // ------------------------------------------------------------------ 详情浮窗
    // 电脑：右键卡牌或技能弹出（代替浏览器菜单）；左键、再次右键别处、滚动时收起。
    //       不再随鼠标悬停自动弹出，悬停时界面更安静，也不会误弹。
    // 手机：手指按住 450ms 弹出（并吞掉松手时的那次点击，避免误出牌）；
    //       松手后不自动消失，下一次点任意处收起。
    const Detail = {
        el: null,
        timer: null,
        swallowClick: false,
        shownAt: 0,

        init() {
            // 按下时先收起旧浮窗。右键按下不收起，由下面的 contextmenu 决定是换一张还是收起。
            document.addEventListener('pointerdown', (e) => {
                if (!(e.pointerType === 'mouse' && e.button === 2)) this.hide();
                if (e.pointerType === 'mouse') return;
                const t = e.target.closest('[data-card-name],[data-skill-name]');
                if (!t) return;
                const x0 = e.clientX, y0 = e.clientY;
                const cancel = () => { clearTimeout(this.timer); document.removeEventListener('pointermove', move); };
                const move = (ev) => { if (Math.abs(ev.clientX - x0) > 10 || Math.abs(ev.clientY - y0) > 10) cancel(); };
                document.addEventListener('pointermove', move);
                document.addEventListener('pointerup', cancel, { once: true });
                document.addEventListener('pointercancel', cancel, { once: true });
                this.timer = setTimeout(() => { this.swallowClick = true; this.show(t); if (navigator.vibrate) navigator.vibrate(12); }, 450);
            }, { passive: true, capture: true });
            // 长按之后松手产生的 click 不应触发出牌/选择
            document.addEventListener('click', (e) => {
                if (!this.swallowClick) return;
                this.swallowClick = false;
                e.stopPropagation();
                e.preventDefault();
            }, true);
            // 右键卡牌或技能：弹出小框并阻止浏览器菜单；右键别处：收起旧浮窗，保留浏览器菜单
            document.addEventListener('contextmenu', (e) => {
                const t = e.target.closest('[data-card-name],[data-skill-name]');
                if (!t) { this.hide(); return; }
                e.preventDefault();
                this.show(t);
            });
            // 滚动收起；但刚弹出的 300 毫秒内忽略，避免右键时浏览器把获得焦点的牌滚进视野而误收起
            window.addEventListener('scroll', () => { if (Date.now() - this.shownAt > 300) this.hide(); }, true);
        },

        hide() {
            clearTimeout(this.timer);
            if (this.el) { this.el.remove(); this.el = null; }
        },

        /** 在元素旁边显示详情；优先放在上方，空间不够放下方，并夹在视口内。 */
        show(target) {
            const html = this.content(target);
            if (!html) return;
            if (this.el) this.el.remove();
            this.shownAt = Date.now();
            const pop = document.createElement('div');
            pop.className = 'detail-pop';
            pop.setAttribute('role', 'tooltip');
            pop.innerHTML = html;
            document.body.appendChild(pop);
            this.el = pop;
            const r = target.getBoundingClientRect();
            const pr = pop.getBoundingClientRect();
            let top = r.top - pr.height - 8;
            if (top < 8) top = Math.min(window.innerHeight - pr.height - 8, r.bottom + 8);
            let left = r.left + r.width / 2 - pr.width / 2;
            left = Math.max(8, Math.min(window.innerWidth - pr.width - 8, left));
            pop.style.top = Math.max(8, top) + 'px';
            pop.style.left = left + 'px';
        },

        content(t) {
            if (t.dataset.cardName) return cardDetailHTML(t.dataset.cardName, t.dataset.cardSuit, t.dataset.cardRank, t.dataset.cardNature);
            if (t.dataset.skillName) return skillDetailHTML(t.dataset.skillName, t.dataset.skillDesc, t.dataset.skillType);
            return '';
        }
    };

    /**
     * 卡牌详情（W3）：左上一个 34px 插画缩略图 + 牌名 + 一行小字（类型、花色点数、射程、坐骑距离）+ 效果说明。
     * 不再放整张大牌面，框宽固定约 216px。引擎未实现的特效如实注明。
     */
    function cardDetailHTML(name, suit, rank, nature) {
        const nat = natureOf({ name: name, nature: nature });
        // 火杀 / 雷杀：标题与说明用属性杀自己的条目，没有时退回普通【杀】
        const info = (nat && NATURE_INFO[nat].text) ? NATURE_INFO[nat] : (CARD_INFO[name] || {});
        const title = nat ? NATURE_INFO[nat].name : name;
        const s = suitInfo(suit);
        // 插画缩略图：没有图就用牌名首字（与 cardHTML 的兜底一致）
        const art = cardArtURL(name);
        const artHTML = art
            ? '<div class="dp-art" style="background-image:url(' + art + ')"></div>'
            : '<div class="dp-art text-art">' + esc(name.charAt(0)) + '</div>';
        // 类型、花色点数、射程、坐骑距离挤成一行小字
        const parts = [];
        if (info.type) parts.push(esc(info.type));
        if (s.sym) parts.push(esc(s.name + ' ' + rankText(rank)));
        if (info.range) parts.push('攻击范围 ' + esc(String(info.range)));
        if (info.horse) parts.push('距离 ' + esc(String(info.horse)));
        return '<div class="dp-head">' + artHTML + '<div class="dp-title"><h4>' + esc(title) + '</h4>' +
            (parts.length ? '<div class="dp-meta">' + parts.join(' · ') + '</div>' : '') + '</div></div>' +
            '<div class="dp-body">' + esc(info.text || '暂无说明。') + '</div>' +
            (info.pending ? '<div class="dp-note">本项目引擎暂未实现这件装备的特效' + (info.range ? '，目前只生效攻击范围' : '') + '。</div>' : '');
    }

    /** 技能详情：与卡牌详情同宽，标题加类型标签，下面是技能说明。 */
    function skillDetailHTML(name, desc, type) {
        const tag = SKILL_TAG[type] ? '<span class="dp-tag">' + SKILL_TAG[type] + '</span>' : '';
        return '<div class="dp-head"><div class="dp-title"><h4>【' + esc(name) + '】</h4>' + (tag ? '<div class="dp-meta">' + tag + '</div>' : '') + '</div></div>' +
            '<div class="dp-body">' + esc(desc || '暂无技能说明。') + '</div>';
    }

    // ------------------------------------------------------------------ 存储
    // 隐私窗口或禁用存储时 localStorage 会抛错，这里统一吞掉并返回默认值。
    function read(storage, key, fallback) {
        try {
            const raw = storage.getItem(key);
            return raw == null ? fallback : JSON.parse(raw);
        } catch (_) { return fallback; }
    }
    function write(storage, key, value) {
        try { storage.setItem(key, JSON.stringify(value)); return true; } catch (_) { return false; }
    }
    const store = {
        get: (k, f) => read(localStorage, k, f),
        set: (k, v) => write(localStorage, k, v),
        remove: (k) => { try { localStorage.removeItem(k); } catch (_) {} },
        sget: (k, f) => read(sessionStorage, k, f),   // 本标签页内有效（放带 API Key 的开局配置）
        sset: (k, v) => write(sessionStorage, k, v),
        sremove: (k) => { try { sessionStorage.removeItem(k); } catch (_) {} }
    };

    // ------------------------------------------------------------------ 提示条
    /** 屏幕上方的横幅提示；opts.bad 为错误色，opts.ms 为停留时间。最多同时 4 条。 */
    function toast(text, opts) {
        if (!text) return;
        opts = opts || {};
        let stack = document.getElementById('toastStack');
        if (!stack) {
            stack = document.createElement('div');
            stack.id = 'toastStack';
            stack.className = 'toast-stack';
            stack.setAttribute('role', 'status');
            stack.setAttribute('aria-live', 'polite');
            document.body.appendChild(stack);
        }
        const el = document.createElement('div');
        el.className = 'toast' + (opts.bad ? ' bad' : '');
        el.textContent = text;
        stack.appendChild(el);
        while (stack.children.length > 4) stack.removeChild(stack.firstChild);
        setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 260); }, opts.ms || 1800);
    }

    /** 不缓存的 JSON 请求；HTTP 错误会抛出，便于调用方显示“请确认服务器已启动”。 */
    async function fetchJSON(url, init) {
        const r = await fetch(url, Object.assign({ cache: 'no-store' }, init || {}));
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
    }


    /** 拉取后在独立窗口里搜索、选择服务商返回的全部模型。 */
    function attachModelPicker(input, getParams) {
        if (!input || input.dataset.modelPicker) return;
        input.dataset.modelPicker = '1';
        const wrap = document.createElement('span');
        wrap.className = 'model-pick';
        input.parentNode.insertBefore(wrap, input);
        wrap.appendChild(input);
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn small model-pick-btn';
        btn.textContent = '拉取模型';
        btn.title = '从服务商拉取可用模型列表';
        wrap.appendChild(btn);
        const dialog = document.createElement('dialog');
        dialog.className = 'sgs-dialog model-select-dialog';
        dialog.setAttribute('aria-label', '选择模型');
        dialog.innerHTML = '<div class="frame dialog-body"><div class="dialog-head"><h2>选择模型</h2>' +
            '<button class="icon-btn model-close" type="button" aria-label="关闭">×</button></div>' +
            '<p class="model-status" role="status"></p>' +
            '<input class="model-search" type="search" placeholder="搜索模型名称" aria-label="搜索模型名称">' +
            '<div class="model-dialog-list" role="listbox"></div></div>';
        document.body.appendChild(dialog);
        const status = dialog.querySelector('.model-status');
        const search = dialog.querySelector('.model-search');
        const list = dialog.querySelector('.model-dialog-list');
        let models = [];

        function render() {
            const q = search.value.trim().toLowerCase();
            const shown = q ? models.filter(m => m.toLowerCase().includes(q)) : models;
            status.textContent = '显示 ' + shown.length + ' / ' + models.length + ' 个模型';
            list.innerHTML = shown.map(m =>
                '<button type="button" role="option" class="model-opt' + (m === input.value.trim() ? ' on' : '') +
                '" data-model="' + esc(m) + '">' + esc(m) + '</button>').join('');
            if (!shown.length) list.textContent = '没有匹配的模型';
        }
        function showMessage(message, providerValue) {
            status.textContent = message;
            list.textContent = message;
            const provider = (typeof Protocol !== 'undefined' ? Protocol.PROVIDERS : []).find(p => p.value === providerValue);
            if (provider && provider.default_model) {
                const fallback = document.createElement('button');
                fallback.type = 'button';
                fallback.className = 'model-opt';
                fallback.dataset.model = provider.default_model;
                fallback.textContent = '使用默认模型：' + provider.default_model;
                list.appendChild(fallback);
            }
        }

        btn.addEventListener('click', async (e) => {
            e.preventDefault();
            models = [];
            search.value = '';
            list.textContent = '';
            status.textContent = '正在连接服务商，最多等待 12 秒…';
            dialog.showModal();
            btn.disabled = true;
            btn.textContent = '拉取中…';
            let params = {};
            const controller = new AbortController();
            const timer = setTimeout(() => controller.abort(), 12000);
            try {
                params = getParams() || {};
                const data = await fetchJSON('/api/models', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    signal: controller.signal,
                    body: JSON.stringify(params)
                });
                if (!data.success) {
                    const message = data.message || '拉取失败，请手动填写模型名';
                    showMessage(message, params.provider);
                    toast(message, { bad: true, ms: 3200 });
                    return;
                }
                models = data.models || [];
                render();
            } catch (err) {
                const message = err.name === 'AbortError' ? '拉取超时，请检查 API 地址或手动填写模型名' : '连不上游戏服务，无法拉取模型';
                showMessage(message, params.provider);
                toast(message, { bad: true, ms: 3200 });
            } finally {
                clearTimeout(timer);
                btn.disabled = false;
                btn.textContent = '拉取模型';
            }
        });
        list.addEventListener('click', (e) => {
            const opt = e.target.closest('[data-model]');
            if (!opt) return;
            e.preventDefault();
            input.value = opt.dataset.model;
            input.dispatchEvent(new Event('change', { bubbles: true }));
            dialog.close();
        });
        search.addEventListener('input', render);
        dialog.querySelector('.model-close').addEventListener('click', () => dialog.close());
        dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
        input.addEventListener('picker-reset', () => { models = []; if (dialog.open) dialog.close(); });
        return { reset() { models = []; if (dialog.open) dialog.close(); } };
    }

    /**
     * 身份卡牌面：暗红漆底 + 暗金双线描边、四角卷草纹、中央圆形纹章。
     * opts.identity：选中的身份（lord/loyalist/rebel/spy），没有则显示“令”；opts.count：右下角张数。
     */
    let idCardSeq = 0;
    function identityCardHTML(opts) {
        opts = opts || {};
        const n = ++idCardSeq;
        const g = 'idcGold' + n, c = 'idcCorner' + n, cl = 'idcCloud' + n;
        const info = IDENTITY[opts.identity];
        const corner = '<g id="' + c + '" fill="none" stroke="url(#' + g + ')" stroke-linecap="round">' +
            '<path stroke-width="1.1" d="M8 34 C8 20 13 12 27 9"/>' +
            '<path stroke-width=".9" d="M8 22 C11 22 14 19 14 14 C14 10 16 8 21 8"/>' +
            '<path stroke-width=".8" d="M15 18 c3 -1 6 1 5 4 c-1 2 -4 2 -4 -.5"/>' +
            '<path stroke-width=".8" d="M19 14 q5 -1 8 -6"/><path stroke-width=".7" d="M24 15 q4 0 7 -3"/>' +
            '<path stroke-width=".8" fill="url(#' + g + ')" fill-opacity=".35" d="M22 12 q5 -2 7 -6 q-6 1 -7 6 z"/>' +
            '<circle cx="11" cy="11" r="1.6" fill="url(#' + g + ')" stroke="none"/></g>';
        const svg = '<svg class="idc-frame" viewBox="0 0 100 140" xmlns:xlink="http://www.w3.org/1999/xlink" aria-hidden="true" focusable="false"><defs>' +
            '<linearGradient id="' + g + '" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f0d48c"/>' +
            '<stop offset=".35" stop-color="#b58a3e"/><stop offset=".6" stop-color="#6b4c22"/><stop offset="1" stop-color="#d2ad62"/></linearGradient>' +
            '<pattern id="' + cl + '" width="24" height="16" patternUnits="userSpaceOnUse">' +
            '<path d="M2 12 q4 -7 9 -2 q3 -5 7 0 q3 -2 5 1" fill="none" stroke="#d9b35e" stroke-opacity=".10" stroke-width=".8"/></pattern>' +
            corner + '</defs>' +
            '<rect x="6" y="6" width="88" height="128" rx="3" fill="url(#' + cl + ')"/>' +
            '<rect x="2.5" y="2.5" width="95" height="135" rx="7" fill="none" stroke="url(#' + g + ')" stroke-width="1.8"/>' +
            '<rect x="6.5" y="6.5" width="87" height="127" rx="3.5" fill="none" stroke="url(#' + g + ')" stroke-width=".6" stroke-opacity=".8"/>' +
            // 内圈一串金珠：0 长度虚线 + 圆头 = 等距小圆点
            '<rect x="9.5" y="9.5" width="81" height="121" rx="2" fill="none" stroke="url(#' + g + ')" stroke-width="1.1" stroke-linecap="round" stroke-dasharray="0 3.2" stroke-opacity=".75"/>' +
            '<use href="#' + c + '" xlink:href="#' + c + '" transform="scale(1.22)"/><use href="#' + c + '" xlink:href="#' + c + '" transform="translate(100 0) scale(-1.22 1.22)"/>' +
            '<use href="#' + c + '" xlink:href="#' + c + '" transform="translate(0 140) scale(1.22 -1.22)"/><use href="#' + c + '" xlink:href="#' + c + '" transform="translate(100 140) scale(-1.22 -1.22)"/>' +
            '<path d="M50 3.2 l2.6 3.3 l-2.6 3.3 l-2.6 -3.3 z M50 130.2 l2.6 3.3 l-2.6 3.3 l-2.6 -3.3 z M3.2 70 l3.3 -2.6 l3.3 2.6 l-3.3 2.6 z M90.2 70 l3.3 -2.6 l3.3 2.6 l-3.3 2.6 z" fill="url(#' + g + ')"/>' +
            '<circle cx="50" cy="62" r="25" fill="rgba(0,0,0,.28)" stroke="url(#' + g + ')" stroke-width="1.2"/>' +
            '<circle cx="50" cy="62" r="21" fill="none" stroke="url(#' + g + ')" stroke-width=".5" stroke-dasharray="1.6 1.8"/>' +
            '<path d="M24 62 h-8 M76 62 h8 M50 36 v-6 M50 88 v6" stroke="url(#' + g + ')" stroke-width=".7"/>' +
            '<path d="M26 108 h48 l-4 5 l4 5 h-48 l4 -5 z" fill="rgba(0,0,0,.35)" stroke="url(#' + g + ')" stroke-width=".7"/>' +
            '</svg>';
        return '<div class="id-card' + (info ? ' chosen id-' + opts.identity : '') + '" role="img" aria-label="身份卡' + (info ? '：' + info.name : '') + '">' +
            svg + '<span class="idc-face">' + (info ? info.short : '令') + '</span>' +
            '<span class="idc-label">' + (info ? info.name : '身份卡') + '</span>' +
            (Number.isFinite(opts.count) ? '<span class="idc-count">×' + opts.count + '</span>' : '') +
            '<span class="idc-sheen" aria-hidden="true"></span></div>';
    }

    // ------------------------------------------------------------------ 导出与初始化
    // 大厅和局中设置共享选项和显隐逻辑。描述只作为文本处理。
    function fillPersona(form, config) {
        const select = form.elements.persona;
        const text = form.elements.persona_text;
        if (!select.options.length) {
            const labels = {auto: '自动 · 按座位分配', random: '随机 · 每局抽一次', none: '无性格',
                custom: '自定义', tease: '损友', dry: '冷幽默', warm: '护短', fox: '滑头',
                bold: '直球', sleuth: '爱挑刺', broker: '圆场高手', quiet: '慢热'};
            Object.entries(labels).forEach(([key, label]) => select.add(new Option(label, key)));
        }
        select.value = config.persona || 'auto';
        if (!select.value) select.value = 'auto';
        text.value = config.persona_text || '';
        select.onchange = () => {
            text.closest('label').hidden = select.value !== 'custom';
        };
        select.onchange();
    }

    const SGS = {
        fillPersona,
        SUIT, CARD_ART, CARD_INFO, DELAYED, EQUIP_SLOT, EQUIP_ORDER, IDENTITY, WINNER, PHASE, PHASE_ORDER, PHASE_SHORT, SKILL_TAG,
        esc, rankText, suitInfo, cardLabel, cardArtURL, cardHTML, cardDetailAttrs, hpHTML, hpColor, ensureGouyuDefs, cornersHTML, chainSVG, BOLT_SVG,
        identitySeal, factionSeal, heroImageURL, defaultHeroImageURL, heroImgHTML, imgFallback, refreshSkins, setSkinMap, skinMapFromState, skinProfileId, icon, hydrateIcons,
        applyTheme, toggleTheme, Detail, cardDetailHTML, natureOf, displayName, bracketName, NATURE_INFO, skillDetailHTML, store, toast, fetchJSON, attachModelPicker, identityCardHTML
    };
    global.SGS = SGS;
    Object.defineProperty(SGS, 'skinsReady', { get: () => skinsReadyPromise });

    if (typeof document !== 'undefined') {
        // 主题越早应用越好（本脚本放在 <head> 时可避免闪一下夜墨）
        applyTheme();
        loadSkinCache();
        window.addEventListener('storage', (e) => { if (e.key === SKIN_CACHE_KEY) { loadSkinCache(); repaintHeroImages(); } });
        refreshSkins();
        if (window.matchMedia) {
            const mq = matchMedia('(prefers-color-scheme: light)');
            const onChange = () => { if (themeSetting() === 'system') applyTheme('system'); };
            if (mq.addEventListener) mq.addEventListener('change', onChange);
        }
        window.addEventListener('global-settings-changed', (e) => applyTheme(e.detail && e.detail.theme));
        const ready = () => {
            repaintHeroImages();   // 静态写在 HTML 里的头像也立刻换成缓存里的皮肤
            ensureGouyuDefs();
            hydrateIcons();
            applyTheme();
            Detail.init();
            document.querySelectorAll('[data-theme-toggle]').forEach(b => b.addEventListener('click', toggleTheme));
        };
        if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready);
        else ready();
    }
})(typeof window !== 'undefined' ? window : globalThis);
