"""Real Chromium toolbox regression. Serve dist-rh at the URL supplied.
Usage: python scripts/test-rhmath-toolbox-browser.py http://127.0.0.1:8000
Set CHROMIUM to use a system Chromium executable instead of Playwright's.
"""
import base64
import json
import os
import sys
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

url = sys.argv[1].rstrip('/') + '/toolbox/'
origin = urlparse(url).netloc

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM'))
    page = browser.new_page(accept_downloads=True, viewport={"width": 390, "height": 844})
    # Keep this deterministic and never send fixtures to external/private services.
    page.route('**/*', lambda route: route.continue_() if urlparse(route.request.url).netloc == origin else route.abort())
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(url, wait_until='domcontentloaded')
    page.locator('#catalog button').first.wait_for()
    catalog = page.evaluate("async () => (await import('/toolbox/toolbox-catalog.js')).ALL_TOOLS.map(({id,title,inputs}) => ({id,title,count:inputs.length}))")
    core = page.evaluate("async () => (await import('/toolbox/toolbox-core.js')).TOOLS.map(x => x.id)")
    assert len({row['id'] for row in catalog}) == len(catalog)
    assert len(catalog) == page.locator('#catalog button[data-tool-id]').count()
    core_runs = 0
    for row in catalog:
        page.locator(f"#catalog button[data-tool-id='{row['id']}']").click()
        expect(page.locator('#title')).to_have_text(row['title'])
        expect(page.locator('#fields label')).to_have_count(row['count'])
        assert page.url.endswith('?tool=' + row['id'])
        if row['id'] in core:
            page.locator('#run').click()
            expect(page.locator('#status')).to_have_text('完成（本机计算）')
            assert page.locator('#result').text_content(), row['id']
            core_runs += 1

    def select(tool):
        page.goto(url + '?tool=' + tool, wait_until='domcontentloaded')
        expect(page.locator(f"#catalog button[data-tool-id='{tool}']")).to_have_attribute('aria-pressed', 'true')

    select('date-add')
    page.locator('#fields input').nth(0).fill('9999-12-31')
    page.locator('#fields input').nth(1).fill('1')
    page.locator('#run').click()
    expect(page.locator('#status')).to_have_text('计算结果超出四位年份范围')
    expect(page.locator('#download')).to_be_disabled()
    select('temperature')
    fields = page.locator('#fields input')
    for value, source, target, expected_status, expected_value in [
        ('1e308', 'F', 'C', '完成（本机计算）', 5.555555555555556e307),
        ('1e308', 'F', 'F', '完成（本机计算）', 1e308),
        ('-459.67', 'F', 'K', '完成（本机计算）', 0),
        ('-459.670001', 'F', 'F', '低于绝对零度', None),
        ('1e308', 'C', 'F', '换算结果超出可表示范围', None),
    ]:
        for index, entry in enumerate((value, source, target)):
            fields.nth(index).fill(entry)
        page.locator('#run').click()
        expect(page.locator('#status')).to_have_text(expected_status)
        if expected_value is None:
            expect(page.locator('#download')).to_be_disabled()
        else:
            result = float(page.locator('#result').text_content())
            assert result == 0 if expected_value == 0 else abs(result / expected_value - 1) < 1e-14
    # Check the real form, including clearing the preceding successful result.
    for tool, values, status, field, expected in [
        ('bmi', ('1e308', '1e155'), '完成（本机计算）', None, '0.01 kg/m²（仅指标，不作诊断）'),
        ('bmi', ('1e308', '1e-155'), '计算结果超出可表示范围', None, None),
        ('social-contribution', ('1e308', '1e308', '50', '100'), '完成（本机计算）', 'personal', 5e307),
        ('mortgage', ('1e308', '2', '0'), '完成（本机计算）', 'total', 1e308),
        ('mortgage', ('1e308', '2', '1200'), '计算结果超出可表示范围', None, None),
        ('mortgage-principal', ('1e308', '2', '0'), '完成（本机计算）', 'total', 1e308),
        ('mortgage-principal', ('1e308', '2', '1200'), '计算结果超出可表示范围', None, None),
    ]:
        select(tool)
        for index, value in enumerate(values):
            page.locator('#fields input').nth(index).fill(value)
        page.locator('#run').click()
        expect(page.locator('#status')).to_have_text(status)
        result = page.locator('#result')
        if expected is None:
            expect(result).to_be_empty()
            expect(page.locator('#download')).to_be_disabled()
        elif field is None:
            expect(result).to_have_text(expected)
        else:
            assert json.loads(result.text_content())[field] == expected
    # The forward and inverse tools must agree at milliseconds and year limits.
    for tool, values, status, wanted in [
        ('timestamp', ('1.001', 's'), '完成（本机计算）', '1970-01-01T00:00:01.001Z'),
        ('timestamp', ('-1.001', 's'), '完成（本机计算）', '1969-12-31T23:59:58.999Z'),
        ('timestamp', ('8640000000000', 's'), '完成（本机计算）', '+275760-09-13T00:00:00.000Z'),
        ('timestamp-inverse', ('+275760-09-13T00:00:00.000Z',), '完成（本机计算）', 8640000000000000),
        ('timestamp', ('8640000000000.0001', 's'), '时间戳超出日期范围', None),
    ]:
        select(tool)
        for index, value in enumerate(values):
            page.locator('#fields input').nth(index).fill(value)
        page.locator('#run').click()
        expect(page.locator('#status')).to_have_text(status)
        result = page.locator('#result')
        if wanted is None:
            expect(result).to_be_empty()
            expect(page.locator('#download')).to_be_disabled()
        elif tool == 'timestamp-inverse':
            assert json.loads(result.text_content())['milliseconds'] == wanted
        else:
            expect(result).to_have_text(wanted)
    select('partition-plan')
    page.locator('#fields input').nth(0).fill('0.3')
    page.locator('#fields input').nth(1).fill('0.1,0.2')
    page.locator('#run').click()
    expect(page.locator('#status')).to_have_text('完成（本机计算）')
    assert json.loads(page.locator('#result').text_content())['remainingGiB'] == 0
    with page.expect_download() as info:
        page.locator('#download').click()
    assert info.value.suggested_filename == 'partition-plan.txt'
    # Simulate the documented back/forward cache lifecycle without requiring
    # headless Chromium to enable the cache for this browser run.
    page.evaluate("""() => {
        dispatchEvent(new PageTransitionEvent('pagehide', {persisted:true}));
        dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}));
    }""")
    expect(page.locator('#run')).to_be_enabled()
    expect(page.locator('#download')).to_be_disabled()
    expect(page.locator('#result')).to_be_empty()
    select('regex')
    page.locator('#run').click()
    expect(page.locator('#status')).to_have_text('完成（本机计算）')
    assert json.loads(page.locator('#result').text_content())
    select('image-resize')
    png = base64.b64decode(page.evaluate("""() => {
        const c = document.createElement('canvas');
        c.width = 10; c.height = 20;
        const p = c.getContext('2d');
        p.fillStyle = '#489'; p.fillRect(0, 0, 10, 20);
        return c.toDataURL().split(',')[1];
    }"""))
    page.locator('#fields input[type=file]').set_input_files({'name':'fixture.png','mimeType':'image/png','buffer':png})
    page.locator('#run').click()
    expect(page.locator('#status')).to_have_text('完成（本机图像处理）')
    with page.expect_download() as picture:
        page.locator('#files a[download]').click()
    output = picture.value.path().read_bytes()
    assert output[:8] == b'\x89PNG\r\n\x1a\n'
    assert (int.from_bytes(output[16:20], 'big'), int.from_bytes(output[20:24], 'big')) == (800,600)
    select('images-to-pdf')
    page.locator('#fields input[type=file]').set_input_files({'name':'fixture.png','mimeType':'image/png','buffer':png})
    page.locator('#run').click()
    expect(page.locator('#status')).to_have_text('完成（本机PDF处理）')
    with page.expect_download() as pdf:
        page.locator('#files a[download]').click()
    assert pdf.value.path().read_bytes().startswith(b'%PDF-')
    if '--bundled' in sys.argv:
        # Deliberately exercise the shipped offline fallback even if native
        # BarcodeDetector happens to be present on the CI browser.
        page.add_init_script("Object.defineProperty(window, 'BarcodeDetector', {value:undefined})")
        select('qr-generate')
        marker='弱水 QR 123'
        page.locator('#fields textarea').fill(marker)
        page.locator('#run').click()
        with page.expect_download() as qr:
            page.locator('#files a[download]').click()
        select('qr-scan')
        page.locator('#fields input[type=file]').set_input_files({'name':'fixture-qr.png','mimeType':'image/png','buffer':qr.value.path().read_bytes()})
        page.locator('#run').click()
        expect(page.locator('#status')).to_have_text('完成（本机图像处理）')
        with page.expect_download() as decoded:
            page.locator('#files a[download]').click()
        assert json.loads(decoded.value.path().read_text()) == [marker]
        select('yaml-to-json')
        page.locator('#run').click()
        expect(page.locator('#status')).to_have_text('完成（本机安全子集转换）')
        assert json.loads(page.locator('#result').text_content()) == {'name': 'RHMath', 'items': [1, 2]}
        select('markdown')
        page.locator('#fields textarea').fill('# 浏览器验收')
        expect(page.locator('#markdownPreview h1')).to_have_text('浏览器验收')
        with page.expect_download() as html:
            page.locator('#download').click()
        assert '<h1' in html.value.path().read_text() and '浏览器验收' in html.value.path().read_text()
    assert not errors, errors
    print(f'{len(catalog)} catalog controls initialized; {core_runs} local defaults and browser boundary/download/worker checks passed.')
    browser.close()
