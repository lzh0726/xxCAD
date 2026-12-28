// Node 22+, Playwright and installed Chrome. Only touches a temporary local workspace.
const assert = require('node:assert/strict')
const net = require('node:net')
const { spawn } = require('node:child_process')
const { randomBytes } = require('node:crypto')
const { once } = require('node:events')
const { setTimeout: wait } = require('node:timers/promises')
const path = require('node:path')
const fs = require('node:fs')
const { chromium } = require('playwright')

async function run() {
  const root = path.resolve(__dirname, '..')
  const socket = net.createServer().listen(0, '127.0.0.1')
  await once(socket,'listening')
  const port = socket.address().port.toString()
  const url = 'http://127.0.0.1:' + port
  await new Promise(resolve => socket.close(resolve))
  const dir = fs.mkdtempSync(path.join(root,'.ui-test-'))
  const python = path.join(root,'.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
  const proc = spawn(python, ['-m','uvicorn','backend.main:app','--port',port,'--host','127.0.0.1','--no-access-log'], {
    cwd: root, windowsHide: true, stdio: 'ignore',
    env: {...process.env, CAD_DATA_DIR:dir, CAD_M01_URL:'', CAD_PASSWORD:'', CAD_SERVICE_TOKEN:''}
  })
  let browser
  try {
    for (let i = 0; i < 80; i++) {
      if (await fetch(url + '/api/health').then(r=>r.ok).catch(()=>false)) break
      await wait(100)
    }
    browser = await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']})
    const context = await browser.newContext({viewport:{width:1366,height:860}})
    const page = await context.newPage()
    page.setDefaultTimeout(8000)
    const errors = []
    page.on('pageerror', err => errors.push(err.message))
    const previewRequests = []
    page.on('request', req => {
      const path = new URL(req.url()).pathname
      if (path.startsWith('/models/') || path.startsWith('/api/files/')) previewRequests.push(path)
    })
    const button = name => page.getByRole('button',{name,exact:true}).click()
    const text = value => page.getByText(value,{exact:true}).first().waitFor()
    const label = name => page.getByLabel(name,{exact:true}).first().click()
    const checkBrand = async title => {
      assert.equal(await page.locator('.brand').textContent(),'xxCAD')
      assert.equal(await page.title(),title + ' · xxCAD')
    }
    const checkAuthLayout = async () => {
      const desktop = page.viewportSize()
      assert.equal(await page.locator('.auth-drawing, img[src*="/models/"]').count(),0)
      const form = await page.locator('form').boundingBox()
      assert.ok(form && Math.abs(form.x + form.width / 2 - desktop.width / 2) <= 1)
      await page.setViewportSize({width:375,height:812})
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
      await page.setViewportSize(desktop)
    }
    const password = randomBytes(18).toString('base64url')
    const account = '工程师A'
    const checkSample = async () => {
      await page.locator('.scene-heading h2').filter({hasText:'轴承座总成'}).waitFor()
      await page.locator('.scene').filter({hasText:'暂不显示模型预览'}).waitFor()
      assert.equal(await page.locator('.viewport :is(.cad-viewport,img,canvas,.toolbar,[aria-label="全屏查看"])').count(),0)
    }
    const submitAccount = async register => {
      await page.locator('input[name=username]').fill(account)
      try {
        await page.locator('input[name=password]').fill(password)
        if (register) await page.locator('input[name=confirm]').fill(password)
      } catch {
        throw new Error('Could not fill authentication form')
      }
      await page.locator('button[type=submit]').click()
      await checkSample()
    }
    await page.goto(url + '/#register')
    await page.waitForSelector('input[name=confirm]')
    await page.reload()
    await page.waitForSelector('input[name=confirm]')
    await button('返回登录')
    await page.goto(url + '/#workbench/CAD-0016')
    await page.waitForSelector('input[name=username]')
    await checkAuthLayout()
    await checkBrand('账号登录')
    assert.equal(await page.locator('.workspace').count(),0)
    assert.equal((await page.request.get(url + '/api/tasks')).status(),401)
    await button('注册账号')
    await page.waitForSelector('input[name=confirm]')
    await checkAuthLayout()
    await checkBrand('注册账号')
    await submitAccount(true)
    await checkBrand('工程工作台')
    await page.reload()
    await checkSample()
    const second = await context.newPage()
    second.setDefaultTimeout(8000)
    await second.goto(url + '/#files')
    await second.getByText('bearing.step',{exact:true}).first().waitFor()
    await label('用户菜单')
    await button('退出登录')
    await page.waitForSelector('input[name=username]')
    await second.waitForSelector('input[name=username]')
    assert.equal(await second.locator('.list-card').count(),0)
    await second.close()
    assert.equal((await page.request.get(url + '/api/tasks')).status(),401)
    await page.reload()
    await submitAccount(false)
    console.log('OK: signed-out deep link denied, registration, reload, cross-tab logout, login')
    await page.waitForSelector('.panel .status.review')
    await button('查看任务文件')
    await page.locator('.panel').getByText('bearing.step',{exact:true}).waitFor()
    await button('模型参数')
    await text('Ø50')
    const response = await page.evaluate(() => new Promise(resolve => {
      window.addEventListener('message',e => { if (e.data.type === 'result') resolve(e.data) })
      postMessage({channel:'I03',type:'command',taskId:'CAD-0016',version:2,requestId:'test-1',action:'parameters'},location.origin)
    }))
    assert.equal(response.parameters.design['轴孔直径'],'Ø50')
    await label('切换工程版本')
    await button('V1 · 历史版本')
    await page.locator('.scene .empty').filter({hasText:'此版本暂无可预览的模型'}).waitFor()
    await label('切换工程版本')
    await button('V2 · 当前版本')
    await checkSample()
    assert.deepEqual(previewRequests,[])
    await label('导出文件')
    const [download] = await Promise.all([page.waitForEvent('download'),page.getByText('bearing.step',{exact:true}).first().click()])
    assert.equal(fs.statSync(await download.path()).size,fs.statSync(path.join(root,'frontend/public/models/bearing.step')).size)
    console.log('OK: sample preview disabled, I03 parameters, versions, STEP download')

    await button('新建任务')
    await page.locator('input[type=file]').setInputFiles(path.join(root,'frontend/public/models/bearing.stl'))
    await page.locator('dialog textarea').fill('核对样件包围盒')
    await button('提交任务')
    await page.waitForSelector('.scene-heading:has-text("bearing")')
    await page.waitForSelector('.cad-viewport canvas')
    await button('模型参数')
    await text('三角面数')
    await button('模型实体')
    assert.equal(await page.getByRole('button',{name:'模型实体'}).getAttribute('aria-pressed'),'true')
    await label('切换视角')
    await button('正视图')
    await button('线框模式')
    await button('重置视角')
    await button('全屏查看')
    await page.waitForSelector('.viewport.full')
    await page.keyboard.press('Escape')
    await page.waitForSelector('.viewport:not(.full)')
    await button('任务进度')
    await page.waitForSelector('.panel .status.review')
    await button('退回')
    await page.locator('dialog textarea').fill('请补充尺寸')
    await button('确认退回修改')
    await button('新建版本')
    await page.locator('dialog textarea').fill('核对轴孔直径 50 mm')
    await button('确认新建版本')
    await page.waitForSelector('.panel .status.review')
    await button('通过审批')
    await button('确认通过审批')
    await page.waitForSelector('.panel .status.completed')
    await page.reload()
    await page.waitForSelector('.scene-heading:has-text("bearing")')
    await page.waitForSelector('.panel .status.completed')
    await page.getByRole('link',{name:'工程文件'}).click()
    await text('任务记录-v2.json')
    await page.getByRole('link',{name:'审计日志'}).click()
    await text('请补充尺寸')
    console.log('OK: uploaded STL, SSE, reject, revise, approve, reload, files, audit')

    await page.setViewportSize({width:375,height:812})
    await page.getByRole('link',{name:'任务中心'}).click()
    await page.getByRole('searchbox').fill('联轴器')
    await page.getByText('联轴器法兰盘',{exact:true}).click()
    await button('重新执行')
    await button('确认重新执行')
    await button('取消任务')
    await button('确认取消任务')
    await page.waitForSelector('.panel .status.cancelled')
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),true)
    assert.deepEqual(errors,[])
    console.log('OK: mobile layout, search, retry, cancel, no page errors')
  } finally {
    if (browser) await browser.close()
    if (proc.exitCode === null) {
      const closed = once(proc, 'exit')
      proc.kill()
      await closed
    }
    if (path.dirname(dir) === root && path.basename(dir).startsWith('.ui-test-')) {
      fs.rmSync(dir,{recursive:true,force:true,maxRetries:3})
    }
  }
}
run().catch(err=>{console.error(err.message);process.exitCode=1})

