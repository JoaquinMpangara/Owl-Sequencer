const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const {chromium} = require('playwright-core');
(async () => {
  const {DIR, CHROME, ORIGIN} = process.env;
  const browser = await chromium.launchPersistentContext(DIR + '/chrome-profile',{executablePath:CHROME, args:['--no-sandbox']});
  try {
    const page = await browser.newPage();
    page.on('pageerror', e => console.error(e.message));
    // Exercise the real asynchronous directory stream using a sandbox folder
    // in place of the OS dialog in headless Chrome.
    await page.addInitScript(() => {
      window.showDirectoryPicker = async options => {
        if (!window.pickerOptions) {
          window.pickerOptions = options;
          throw new DOMException('Dialog abgebrochen','AbortError');
        }
        return (await navigator.storage.getDirectory()).getDirectoryHandle('qa-output',{create:true});
      };
    });
    await page.goto(ORIGIN);
    console.log('Speicherkontingent',await page.evaluate(()=>navigator.storage.estimate()));
    const single = page.getByRole('radio',{name:/Einzeldownload/});
    const folder = page.getByRole('radio',{name:/Zielordner/});
    assert.ok(await single.isChecked());
    await page.locator('#file').setInputFiles(['gross.wav','stumm.mp4','ende.aif'].map(n=>DIR+'/'+n));
    await folder.check();
    await page.locator('#folder').click();
    assert.ok(await page.locator('#start').isDisabled());
    assert.equal(await page.evaluate(()=>window.pickerOptions.startIn),'downloads');
    await page.locator('#folder').click();
    await page.getByText('Gewählter Zielordner: qa-output',{exact:true}).waitFor();
    await page.locator('#start').click();
    await page.waitForFunction(()=>document.querySelector('#status').textContent.startsWith('Stapel beendet.'),null,{timeout:720000});
    const states=await page.locator('#rows li').evaluateAll(rows=>rows.map(r=>r.dataset.state));
    console.log('Stapelstatus',await page.locator('#rows').innerText());
    assert.deepEqual(states,['ok','error','ok']);
    const info=await page.evaluate(async ()=>{
      const root=await navigator.storage.getDirectory(),out=await root.getDirectoryHandle('qa-output');
      const f=await (await out.getFileHandle('gross - 48kHz 16bit.wav')).getFile();
      const h=new DataView(await f.slice(0,48).arrayBuffer());
      const temp=await root.getDirectoryHandle('owl-batches'),left=[];for await(const k of temp.keys()) left.push(k);
      return {tag:await f.slice(0,4).text(),bytes:f.size,data:Number(h.getBigUint64(28,true)),tail:Array.from(new Uint8Array(await f.slice(-4).arrayBuffer())),left};
    });
    assert.equal(info.tag,'RF64');assert.equal(info.data,2**32+4194304);
    assert.deepEqual(info.tail,[17,0,34,0]);assert.deepEqual(info.left,[]);
    console.log('Chrome-Stapel, RF64 über 4 GiB, Fehler isoliert, zweiter Erfolg, Arbeitsdateien bereinigt:',info);
    await page.getByRole('button',{name:'Liste leeren'}).click();
    await page.locator('#file').setInputFiles(DIR+'/ende.aif');
    await page.locator('[value=m4a]').check();
    await page.locator('#start').click();
    await page.getByText('Stapel abgeschlossen.',{exact:true}).waitFor();
    const m4a=await page.evaluate(async ()=>{
      const d=await (await navigator.storage.getDirectory()).getDirectoryHandle('qa-output');
      const f=await(await d.getFileHandle('ende - 48kHz AAC.m4a')).getFile();
      return Array.from(new Uint8Array(await f.arrayBuffer()));
    });
    await fs.writeFile(DIR+'/abnahme.m4a',Buffer.from(m4a));
    await page.locator('#clear').click();
    await single.check();
    await page.locator('[value=wav]').check();
    await page.locator('#file').setInputFiles(DIR+'/ende.aif');
    await page.locator('#start').click();
    const [download] = await Promise.all([
      page.waitForEvent('download'), page.getByRole('link',{name:'Herunterladen'}).click()
    ]);
    assert.equal(download.suggestedFilename(),'ende - 48kHz 16bit.wav');
    await download.saveAs(DIR+'/einzeldownload.wav');
    const folderBytes = await page.evaluate(async () => {
      const out = await (await navigator.storage.getDirectory()).getDirectoryHandle('qa-output');
      const wav = await (await out.getFileHandle('ende - 48kHz 16bit.wav')).getFile();
      return Array.from(new Uint8Array(await wav.arrayBuffer()));
    });
    assert.deepEqual(await fs.readFile(DIR+'/einzeldownload.wav'),Buffer.from(folderBytes));
    await page.locator('#next').click();
    await page.getByText('Stapel abgeschlossen.',{exact:true}).waitFor();
    console.log('Einzeldownload und Zielordner liefern bytegleiche WAV-Dateien.');
    await page.addInitScript(() => { Object.defineProperty(window,'showDirectoryPicker',{value:undefined,configurable:false,writable:false}); });
    await page.reload();
    await folder.check();
    assert.ok(await page.locator('#folder').isHidden());
    await page.getByText(/Für die Ordnerwahl Owl/).waitFor();
    await single.check();
    await page.locator('#file').setInputFiles(DIR+'/ende.aif');
    assert.ok(await page.locator('#start').isEnabled());
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
