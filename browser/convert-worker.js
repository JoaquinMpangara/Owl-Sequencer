importScripts('codec-io.js', 'vendor/core.js');
let core;
self.onmessage = async ({data:{file, format, tmp}}) => {
  let access, failed = false;
  try {
    if (!core) {
      postMessage({type:'phase',text:'Audiocodec wird geladen …'});
      const response = await fetch('vendor/codec.gz.bin');
      if (!response.ok) throw new Error('Der Audiocodec konnte nicht geladen werden.');
      const bytes = await new Response(response.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
      core = await createFFmpegCore({wasmBinary:bytes});
    }
    const root = await navigator.storage.getDirectory();
    const cache = await root.getDirectoryHandle('owl-batches', {create:true});
    const scratch = await cache.getFileHandle(tmp, {create:true});
    access = await scratch.createSyncAccessHandle();
    const reader = new FileReaderSync();
    let last = 0;
    core.setProgress(({progress}) => {
      if (Date.now() - last > 350 && Number.isFinite(progress) && progress >= 0 && progress <= 1) {
        postMessage({type:'progress', value:progress}); last = Date.now();
      }
    });
    postMessage({type:'phase',text:'Wird konvertiert …'});
    convertFile(core, file.name.split('.').pop().toLowerCase(), format, {
      size: () => file.size,
      read(view, at) {
        const chunk = new Uint8Array(reader.readAsArrayBuffer(file.slice(at, at + view.length)));
        view.set(chunk);
        return chunk.length;
      }
    }, {
      size: () => access.getSize(),
      read: (view, at) => access.read(view, {at}),
      write: (view, at) => access.write(view, {at}),
      truncate: size => access.truncate(size)
    });
    access.flush(); access.close(); access = null;
    postMessage({type:'ready', file:await scratch.getFile()});
  } catch (e) {
    failed = true;
    const message = e.name === 'QuotaExceededError' ? 'Zu wenig freier Browserspeicher für diese Ausgabedatei.' : e.message;
    postMessage({type:'error', message:message || 'Die Konvertierung ist fehlgeschlagen.'});
  } finally {
    if (access) access.close();
    if (failed) self.close();
  }
};
