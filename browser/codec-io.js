/* Adapt a seekable disk file to the Emscripten filesystem. File offsets stay
   JavaScript Numbers (including offsets above 4 GiB). Only the requested view
   of WASM memory crosses the boundary for each read or write. */
function diskNode(fs, path, io) {
  const node = fs.create(path, io.write ? 0o666 : 0o444);
  node.usedBytes = io.size();
  const attrs = node.node_ops;
  node.node_ops = {...attrs, setattr(n, changes) {
    if (changes.size !== undefined) {
      if (!io.truncate) throw new fs.ErrnoError(63);
      io.truncate(changes.size);
      n.usedBytes = changes.size;
    }
    if (changes.mode !== undefined) n.mode = changes.mode;
    if (changes.timestamp !== undefined) n.timestamp = changes.timestamp;
  }};
  node.stream_ops = {
    llseek: node.stream_ops.llseek,
    read(stream, buffer, offset, length, at) {
      return io.read(buffer.subarray(offset, offset + length), at);
    },
    write(stream, buffer, offset, length, at) {
      if (!io.write) throw new fs.ErrnoError(63);
      const n = io.write(buffer.subarray(offset, offset + length), at);
      if (n !== length) throw new Error('Das Zielmedium ist voll oder kann nicht beschrieben werden.');
      node.usedBytes = Math.max(node.usedBytes, at + n);
      return n;
    }
  };
  return node;
}

const inputFormats = {aif:'aiff',aiff:'aiff',aifc:'aiff',wav:'wav',flac:'flac',m4a:'mov',mp4:'mov',mp3:'mp3',aac:'aac',ogg:'ogg',opus:'ogg'};

function convertFile(core, ext, format, input, output) {
  if (!Object.hasOwn(inputFormats, ext) || !['wav','m4a'].includes(format)) throw new Error('Unbekanntes Audioformat.');
  const fs = core.FS, dest = '/result.' + format;
  const args = format === 'wav' ? ['-c:a','pcm_s16le','-rf64','auto'] : ['-c:a','aac','-profile:a','aac_low','-b:a','256k'];
  try {
    diskNode(fs, '/source', input);
    diskNode(fs, dest, output);
    core.exec('-hide_banner','-v','error','-xerror','-f',inputFormats[ext],'-i','/source',
      '-map','0:a:0','-map_metadata','-1','-map_chapters','-1','-ar','48000',...args,dest);
    if (core.ret !== 0 || !output.size()) throw new Error('Keine lesbare Tonspur oder unvollständige Datei.');
  } finally {
    for (const path of ['/source', dest]) if (fs.analyzePath(path).exists) fs.unlink(path);
    core.reset();
  }
}
