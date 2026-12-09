"""Local two-browser room smoke; isolated data, no external model or network."""
import asyncio
import sys
import os
import random
import json
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from playwright.async_api import async_playwright
import game_server
import multiplayer_server


async def run():
    random.seed(int(os.environ.get('SGS_ROOM_TEST_SEED', '1')))
    with tempfile.TemporaryDirectory(prefix='sgs_room_test_') as directory:
        game_server.HISTORY_PATH = Path(directory) / 'history.json'
        game_server.RECOVERY_DIR = Path(directory) / 'recovery'
        game_server.GAME_LOG_DIR = Path(directory) / 'logs'
        stop, ready = asyncio.Event(), asyncio.Event()
        task = asyncio.create_task(multiplayer_server.run('127.0.0.1', 18788, ready=ready.set, stop=stop))
        await asyncio.wait_for(ready.wait(), 10)
        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(
                    executable_path='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', headless=True)
                pages = [await browser.new_page(viewport={'width': 1100, 'height': 800}),
                         await browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)]
                errors = []
                messages = []
                for index, page in enumerate(pages):
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    def capture(socket, index=index):
                        def received(frame):
                            try:
                                row = json.loads(frame)
                                if row.get('type') in ('action_result', 'selection_result'):
                                    messages.append(row)
                                elif row.get('type') == 'game_state':
                                    messages.append({'page': index, 'state': (row.get('state') or {}).get('hero_draft')})
                                elif row.get('type') == 'require_response':
                                    messages.append({'page': index, 'request': row.get('kind'), 'draft': row.get('draft')})
                                elif row.get('type') == 'chat':
                                    messages.append({'page': index, 'chat': row.get('message'), 'self': row.get('is_self')})
                            except (ValueError, TypeError):
                                pass
                        socket.on('framereceived', received)
                    page.on('websocket', capture)
                a, b = pages
                assert (await a.request.get('http://127.0.0.1:18788/api/history?profile_id=guest')).status == 404
                assert (await a.request.post('http://127.0.0.1:18788/api/hero-packages')).status == 405
                await asyncio.gather(*(page.goto('http://127.0.0.1:18788/game.html?room=1') for page in pages))
                await asyncio.sleep(1)
                print('initial status:', [await page.locator('#roomStatus').all_text_contents() for page in pages], 'errors:', errors)
                for page in pages:
                    await page.get_by_text('已连接，可创建或加入房间。').wait_for(timeout=10000)
                await a.check('#roomPublic')
                await a.fill('#roomPassword', 'test-room-password')
                await a.click('#roomCreate')
                await a.wait_for_function("document.querySelector('#roomCode').value.length === 8")
                await b.click('#roomRefresh')
                code = await a.locator('#roomCode').input_value()
                await b.locator('#roomPublicList button').filter(has_text=code).click()
                await b.fill('#roomPassword', 'wrong')
                await b.click('#roomJoin')
                await b.locator('#roomStatus').get_by_text('房间密码不正确').wait_for()
                await b.fill('#roomPassword', 'test-room-password')
                await b.click('#roomJoin')
                await b.locator('#roomReady:not([disabled])').wait_for()
                await b.click('#roomReady')
                await a.locator('#roomStart:not([disabled])').wait_for()
                await a.click('#roomStart')
                for _ in range(160):
                    for page in pages:
                        card = page.locator('.hd-card').first
                        if await card.count() and await card.is_visible():
                            caocao = page.locator('.hd-card[aria-label*="曹操"]')
                            if await caocao.count():
                                card = caocao.first
                            await card.click()
                            await page.locator('#hdOk').click()
                    complete = [await page.evaluate('''() => {
                        const s = window.GameUI && window.GameUI.state;
                        return !!(s && s.hero_draft && !s.hero_draft.active);
                    }''') for page in pages]
                    if all(complete):
                        break
                    await asyncio.sleep(.1)
                if not all(complete):
                    print('debug:', [await page.evaluate('''() => ({draft: window.GameUI.state && window.GameUI.state.hero_draft,
                        me: window.GameUI.meId, phase: window.GameUI.state && window.GameUI.state.phase,
                        connected: window.gameClient.connected, cards: document.querySelectorAll('.hd-card').length,
                        draft_ui: {submitted: HeroDraftPanel._state.submitted,
                          request_player: HeroDraftPanel._state.req && HeroDraftPanel._state.req.player_id,
                          pending: HeroDraftPanel._state.state && HeroDraftPanel._state.state.hero_draft},
                        overlay: document.querySelector('.room-overlay').hidden})''') for page in pages], 'errors:', errors, 'receipts:', messages)
                assert all(complete), 'both browser views must finish draft'
                viewers = [await page.evaluate('window.GameUI.meId') for page in pages]
                hands = [await page.evaluate('window.GameUI.hand.length') for page in pages]
                assert len(set(viewers)) == 2 and all(count > 0 for count in hands)
                assert not errors, errors
                print('Two browsers completed draft:', viewers, 'hand counts:', hands)
                await a.evaluate("window.gameClient.sendChat('room smoke hello')")
                for _ in range(30):
                    if any(row.get('page') == 1 and row.get('chat') == 'room smoke hello' and row.get('self') is False for row in messages):
                        break
                    await asyncio.sleep(.1)
                else:
                    raise AssertionError('guest did not receive host chat')
                if int(os.environ.get('SGS_ROOM_TEST_SEED', '1')) == 1:
                    await a.locator('#endBtn:not([disabled])').wait_for(timeout=15000)
                    await a.click('#endBtn')
                    await a.wait_for_function('!window.GameUI.turn', timeout=5000)
                    print('Host completed a play phase through the browser')
                old_game = await b.evaluate('window.gameClient.gameId')
                await b.reload()
                await b.wait_for_function('''game => window.gameClient && window.gameClient.gameId === game &&
                    window.GameUI && window.GameUI.state && window.GameUI.meId === 1''', arg=old_game, timeout=10000)
                print('Guest reconnected to its original seat')
                await a.close()
                await b.wait_for_function('''() => !document.querySelector('.room-overlay').hidden &&
                    document.querySelector('#roomStatus').textContent.includes('房主断线')''', timeout=5000)
                print('Host disconnect closed the room')
                await browser.close()
        finally:
            stop.set()
            await asyncio.wait_for(task, 10)


if __name__ == '__main__':
    asyncio.run(run())
