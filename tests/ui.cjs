const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
(async () => {
  const b = await chromium.launch({ channel: process.env.PW_CHANNEL || 'msedge', headless: true });
  try {
    const pg = await b.newPage({ viewport: { width: 1294, height: 964 } });
    const clock = Math.round(Date.now() / 1000),
      stamp = clock - 12;
    const nodes = ['研究区', '验证区', '实验室'].map((name, id) => ({
      id,
      name,
      kind: ['official', 'uvpn', 'unispoke'][id],
      gate: '192.0.2.' + (10 + id) + ':443',
      port: id === 0 ? null : 12000 + id,
      link: true,
      phase: '全部可达',
      fail: 0,
      at: stamp,
      active: 0,
      busy: false,
      auto: id !== 1,
      msg: '',
      otp: false,
      hold: false,
      expiry: 0,
      stats: {
        samples: 6180,
        down: [2, 9, 0][id],
        incidents: 1,
        restored: 1,
        auto: 0,
        manual: 1,
        otp: 0,
      },
      hosts: Array.from({ length: [6, 5, 3][id] }, (_, j) => ({
        ip: '198.51.100.' + (id * 20 + j + 1),
        ssh: j === 0 && id === 0 ? null : 'vpn-node-' + id + '-' + j,
        alias: ['research', 'verify', 'lab'][id] + '-' + (j + 1),
        ms: [15, 20, 39, 24, 30, 24][j] + id * 17,
      })),
    }));
    nodes[1].hosts[2].ms = -1;
    nodes[0].hosts[2].login = { result: '已验证', at: stamp };
    nodes[2].hosts[0].login = { result: '认证失败', at: stamp };
    nodes[1].phase = '部分可达';
    const sshRequests = [], idleModes = [];
    let requests = [],
      errors = [],
      idleFailed = false,
      offline = false;
    pg.setDefaultTimeout(4000);
    pg.on('pageerror', (e) => errors.push(e.message));
    await pg.route('**/*', (r) => {
      const u = new URL(r.request().url());
      if (['/', '/ui.js', '/style.css'].includes(u.pathname))
        return r.fulfill({
          path: path.join(process.cwd(), u.pathname === '/' ? 'index.html' : u.pathname.slice(1)),
        });
      if (u.pathname === '/state' && offline) return r.fulfill({ status: 403, json: {} });
      if (u.pathname === '/state')
        return r.fulfill({
          json: {
            clock,
            nodes,
            scanning: false,
            events: [{ at: stamp, msg: '全部可达', title: '实验室' }],
          },
        });
      if (u.pathname === '/quality')
        return r.fulfill({
          json: {
            buckets: Array.from({ length: 24 }, (_, j) => ({
              at: stamp - j * 3600,
              ms: 30,
              count: 20,
              down: 0,
            })),
            incidents: 0,
            restored: [],
          },
        });
      if (u.pathname === '/diagnose') return r.fulfill({ json: { ok: true, message: '测试完成' } });
      if (u.pathname === '/idle') {
        idleModes.push(r.request().postDataJSON().mode);
        if (idleModes.length === 1)
          return r.fulfill({ json: { rows: [], clock, busy: true, waiting_login: true } });
      }
      if (u.pathname === '/idle' && idleFailed) return r.fulfill({ status: 500, json: {} });
      if (u.pathname === '/idle')
        return r.fulfill({
          json: {
            rows: nodes
              .filter((n) => n.inventory !== false)
              .flatMap((n) =>
                n.hosts.map((h, j) =>
                  h.ms < 0
                    ? { ...h, id: n.id, error: 'SSH 未就绪' }
                    : {
                        ...h,
                        id: n.id,
                        at: stamp,
                        frames: [
                          [
                            stamp,
                            ['FFFFFFFF', 'BBBBBBBB', 'BBBFFFFF', 'FFFFFFBB', 'BBBBBBBB', 'FFFFFFFF'][
                              (j + n.id) % 6
                            ],
                            Array(8).fill(61440),
                          ],
                        ],
                        host: { cpu: 12 + j, ram: [40960, 524288], disk: [524288, 163840, 360448] },
                        devices: Array.from({ length: 8 }, (_, k) => ({
                          util: 0,
                          used: 4096,
                          total: 65536,
                          free: 61440,
                          watts: 130 + k,
                          temp: 36 + k,
                        })),
                        cards: ['FFFFFFFF', 'BBBBBBBB', 'BBBFFFFF', 'FFFFFFBB', 'BBBBBBBB', 'FFFFFFFF'][
                          (j + n.id) % 6
                        ],
                      },
                ),
              ),
            busy: false,
          },
        });
      if (u.pathname === '/ssh') {
        sshRequests.push(r.request().postDataJSON());
        return r.fulfill({ json: { ok: true, message: '已请求打开 SSH 终端' } });
      }
      if (u.pathname === '/otp') {
        requests.push(r.request().postDataJSON());
        return r.fulfill({ json: { ok: true } });
      }
      if (u.pathname === '/favicon.ico') return r.abort();
      errors.push(u.pathname);
      return r.abort();
    });
    await pg.goto('http://127.0.0.1:18786/#demo');
    await pg.waitForSelector('.host', { timeout: 3000 });
    assert.equal(await pg.locator('.host').count(), 14);
    assert.equal(await pg.locator('.open').count(), 1);
    assert.equal(await pg.title(), '服务器 VPN');
    assert.equal(await pg.locator('#servers [data-verified="ok"]').count(), 1);
    assert.match(await pg.locator('#summary').textContent(), /1 台验证异常/);
    assert.match(await pg.locator('#servers [data-verified="error"]').getAttribute('title'), /认证失败/);
    nodes[2].hosts[0].login = { result: '已验证', at: stamp };
    await pg.evaluate(() => refresh());
    if (process.argv.includes('--screenshots'))
      await pg.screenshot({ path: 'docs/overview.png', fullPage: true });
    for (const width of [768, 860, 950, 1024, 1200, 1440]) {
      await pg.setViewportSize({ width, height: 754 });
      assert.ok(
        await pg.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'overflow at ' + width,
      );
    }
    await pg.setViewportSize({ width: 1294, height: 964 });
    await pg.selectOption('#environment', '1');
    assert.equal(await pg.locator('.row').count(), 5);
    await pg.click('#problems');
    assert.equal(await pg.locator('.row').count(), 1);
    assert.equal(await pg.locator('.row .host').textContent(), '198.51.100.23');
    await pg.selectOption('#environment', '0');
    await pg.click('[data-clear]');
    assert.equal(await pg.locator('.row').count(), 14);
    await pg.evaluate(() => {
      latest.nodes[0].at = latest.clock - 121;
      render(latest);
    });
    assert.equal(await pg.locator('#servers [data-terminal="0"]:enabled').count(), 0);
    assert.equal(await pg.locator('#servers [data-terminal="1"]:enabled').count(), 4);
    await pg.fill('#find', 'research');
    assert.equal(await pg.locator('.row .latency span:text("已过期")').count(), 6);
    await pg.fill('#find', '');
    await pg.evaluate(() => refresh());
    await pg.click('#r0 summary');
    await pg.evaluate(() => refresh());
    assert.ok(await pg.locator('#r0').evaluate((x) => x.open));
    await pg.locator('.terminal').first().click();
    await pg.click('#dismiss');
    await pg.locator('.diagnose').first().click();
    await pg.waitForSelector('#explain:text("测试完成")');
    await pg.click('#dismiss');
    await pg.click('#capacity');
    await pg.waitForSelector('.machine');
    assert.deepEqual(idleModes.slice(0, 2), ['view', 'view']);
    assert.equal(await pg.locator('.machine').count(), 14);
    if (process.argv.includes('--screenshots'))
      await pg.screenshot({ path: 'docs/inventory.png', fullPage: true });
    await pg.keyboard.press('/');
    assert.ok(await pg.locator('#poolFind').evaluate((el) => el === document.activeElement));
    await pg.fill('#poolFind', 'RESEARCH-6');
    assert.equal(await pg.locator('.machine').count(), 1);
    await pg.check('#poolResume');
    await pg.locator('.machine .terminal').click();
    assert.deepEqual(sshRequests, [{ id: 0, host: 5, resume: true }]);
    assert.ok(await pg.locator('#resumeSSH').isChecked());
    assert.equal(await pg.inputValue('#poolFind'), 'RESEARCH-6');
    await pg.fill('#poolFind', 'unmatched');
    await pg.click('[data-reset]');
    assert.equal(await pg.locator('.machine').count(), 14);
    await pg.fill('#poolFind', '验证区');
    assert.equal(await pg.locator('.machine').count(), 5);
    assert.equal(await pg.locator('.machine .terminal:disabled').count(), 1);
    await pg.click('#resetFilters');
    await pg.locator('.resource summary').first().click();
    assert.equal(await pg.locator('.resource[open] tbody tr').count(), 8);
    await pg.locator('.resource summary').first().click();
    await pg.selectOption('#duration', '10');
    await pg.waitForSelector('#sampleNote:text("采样时间还不足")');
    await pg.check('#filterMatch');
    assert.equal(await pg.locator('.machine').count(), 0);
    await pg.selectOption('#duration', '0');
    await pg.fill('#hbm', '61');
    assert.equal(await pg.locator('.machine').count(), 0);
    await pg.fill('#hbm', '60');
    assert.ok((await pg.locator('.machine').count()) > 0);
    await pg.fill('#hbm', '0');
    await pg.uncheck('#filterMatch');
    await pg.click('#only');
    assert.equal(await pg.locator('.machine').count(), 3);
    assert.equal(await pg.locator('.watchCards').count(), 3);
    await pg.click('#resetFilters');
    assert.equal(await pg.locator('.machine').count(), 14);
    assert.equal(await pg.locator('#only').getAttribute('aria-pressed'), 'false');
    await pg.fill('#hbm', '1025');
    await pg.waitForSelector('#sampleNote:text("整数")');
    await pg.click('#resetFilters');
    await pg.evaluate(() => {
      latest.nodes[0].link = false;
      paintIdle();
    });
    assert.equal(await pg.locator('#pools article').first().locator('.resource').count(), 0);
    assert.equal(await pg.locator('#pools [data-terminal="0"]:enabled').count(), 0);
    await pg.evaluate(() => {
      latest.nodes[0].link = true;
      paintIdle();
    });
    assert.equal(await pg.locator('#pools article').first().locator('.resource').count(), 0);
    idleFailed = true;
    await pg.evaluate(() => loadIdle('refresh'));
    await pg.waitForSelector('#sampleNote:text("采集失败")');
    assert.equal(await pg.locator('.machine').count(), 0);
    idleFailed = false;
    await pg.click('#sampleNote button');
    await pg.waitForSelector('.machine');
    // Keep /state consistent with the dialog even when a background poll fires.
    async function setChallenge(seconds) {
      const expiry = seconds ? clock + seconds : 0;
      Object.assign(nodes[1], { otp: !!seconds, busy: !!seconds, expiry });
      await pg.waitForFunction(() => !reading);
      await pg.evaluate(() => refresh());
      await pg.waitForFunction((value) => latest.nodes[1].expiry === value, expiry);
    }
    await setChallenge(40);
    await pg.waitForSelector('#otp');
    assert.match(await pg.title(), /验证区.*剩余/);
    assert.match(await pg.locator('#ttl').textContent(), /剩余/);
    await pg.click('#later');
    assert.ok(await pg.locator('#inventory').isVisible());
    await pg.click('#pendingCode');
    await pg.evaluate(() => {
      challenge.until = Date.now() - 1;
      tickCode();
    });
    await pg.evaluate(() => refresh());
    assert.ok(await pg.locator('#send').isDisabled());
    assert.match(await pg.title(), /超时/);
    await pg.waitForSelector('#otp');
    await pg.keyboard.press('Escape');
    await pg.waitForSelector('#otp', { state: 'hidden' });
    await setChallenge(0);
    assert.equal(await pg.title(), '服务器 VPN');
    for (const width of [768, 1024, 1440]) {
      await pg.setViewportSize({ width, height: 754 });
      assert.ok(
        await pg.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'inventory overflow at ' + width,
      );
    }
    await pg.click('#timeline');
    await pg.waitForSelector('#chart button');
    assert.equal(await pg.locator('#chart button').count(), 24);
    await pg.selectOption('#period', '7');
    await pg.waitForSelector('#metrics:text("7 小时")');
    await pg.selectOption('#eventFilter', { label: '实验室' });
    await pg.click('#network');
    await pg.fill('#find', 'research');
    assert.equal(await pg.locator('.row').count(), 6);
    await pg.fill('#find', '');
    await pg.click('#sort');
    await setChallenge(95);
    assert.ok((await pg.locator('#otp-title').textContent()).startsWith('验证区'));
    await pg.evaluate(() => {
      challenge.until = Date.now() + 18000;
      tickCode();
    });
    assert.ok(await pg.locator('#ttl').evaluate((el) => el.classList.contains('ending')));
    await pg.fill('#code', '10');
    await pg.click('#send');
    assert.ok(await pg.locator('#codeError').isVisible());
    assert.equal(requests.length, 0);
    await pg.fill('#code', '1234');
    await Promise.all([pg.waitForResponse('**/otp'), pg.click('#send')]);
    await pg.waitForFunction(() => !reading && !document.querySelector('#otp').open);
    await setChallenge(0);
    assert.equal(requests.length, 1);
    assert.equal(requests[0].id, 1);
    nodes.forEach((n) => {
      n.inventory = false;
    });
    await pg.evaluate(() => refresh());
    await pg.click('#capacity');
    await pg.waitForSelector('#setupIdle');
    assert.ok(await pg.locator('#scan').isDisabled());
    offline = true;
    await pg.evaluate(() => refresh());
    await pg.waitForSelector('#warn');
    assert.ok(await pg.locator('#inventory').evaluate((x) => x.inert));
    assert.deepEqual(errors, []);
    console.log('Layout, filters, sorting, OTP, disabled inventory and offline states passed');
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
