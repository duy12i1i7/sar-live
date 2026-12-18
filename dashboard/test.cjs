const {chromium}=require("playwright-core")
const assert=require("node:assert/strict")
;(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROME || '/usr/bin/chromium',args:['--no-sandbox']})
  try {
    const page=await browser.newPage({httpCredentials:{username:'sar',password:process.env.VIEW_PASSWORD||''}})
    page.on('pageerror',console.error)
    page.on('console',m=>console.log(m.text()))
    await page.goto('http://127.0.0.1:8080')
    await page.waitForFunction(()=>document.querySelectorAll('.det-label.found').length===3,null,{timeout:20000})
    await page.waitForTimeout(3300)
    assert.equal(await page.locator('.det-label.found').count(),3)
    assert.equal(await page.locator('video').evaluateAll(v=>v.filter(x=>x.currentTime>2).length),3)
    assert.ok(await page.locator('.radar-dot').count())
    await page.getByLabel('Nguồn radar').selectOption('2')
    if(process.env.SNAPSHOT) await page.screenshot({path:process.env.SNAPSHOT})
    console.log('PASS 3 live feeds, detection, radar, continuous playback')
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
