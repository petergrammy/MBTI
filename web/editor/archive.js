// ZIP store mode, with UTF-8 paths and no network dependencies.
const Archive = (() => {
  const utf8 = new TextEncoder();
  function ensure(ok, message) {
    if (!ok) throw Error(tr(message,'Check the archive size and file names.'));
  }
  function join(chunks) {
    const data = new Uint8Array(chunks.reduce((size, chunk) => size + chunk.length, 0));
    let position = 0;
    for (const chunk of chunks) {
      data.set(chunk, position);
      position += chunk.length;
    }
    return data;
  }

  function safePath(name) {
    ensure(typeof name === 'string' && !/^(?:[a-z]:|[\\/])/i.test(name), '压缩包只允许相对路径。');
    const parts = name.normalize('NFC').replaceAll('\\', '/').split('/');
    return parts.map(part => {
      ensure(part && !/[\x00-\x1f]/.test(part) && !/^[. ]+$/.test(part), '压缩包文件名无效。');
      const safe = part.replace(/[<>:"|?*]/g, c => String.fromCharCode(c.charCodeAt(0) + 0xfee0))
        .replace(/[. ]+$/, '');
      return /^(con|prn|aux|nul|com\d|lpt\d)(?:\.|$)/i.test(safe) ? '_' + safe : safe;
    }).join('/');
  }

  const crcTable = Uint32Array.from({length: 256}, (_, index) => {
    let n = index;
    for (let i = 0; i < 8; i++) n = (n >>> 1) ^ ((n & 1) ? 0xedb88320 : 0);
    return n;
  });
  function crc32(data) {
    let value = 0xffffffff;
    for (const byte of data) value = crcTable[(value ^ byte) & 255] ^ (value >>> 8);
    return (value ^ 0xffffffff) >>> 0;
  }

  // Store each entry with its size and CRC in both headers. Bit 11 marks UTF-8.
  function zip(files) {
    ensure(Array.isArray(files) && files.length < 65535, '文件过多，超出标准 ZIP 限制。');
    const short = n => [n & 255, n >>> 8];
    const long = n => [...short(n & 65535), ...short(n >>> 16)];
    const data = [], directory = [], names = new Set();
    const now = new Date();
    const date = (now.getFullYear() - 1980) << 9 | (now.getMonth() + 1) << 5 | now.getDate();
    const time = now.getHours() << 11 | now.getMinutes() << 5 | now.getSeconds() >>> 1;
    let offset = 0, length = 0;
    for (const {name, bytes} of files) {
      const path = safePath(name);
      const key = path.toLowerCase();
      ensure(!names.has(key), '压缩包中出现重名文件 ' + path);
      names.add(key);
      const encoded = utf8.encode(path);
      ensure(encoded.length <= 65535 && bytes instanceof Uint8Array, 'ZIP 文件名过长或内容无效。');
      const size = bytes.length;
      ensure(offset + size + 30 + encoded.length < 0xffffffff, '文件过大，超出标准 ZIP 限制。');
      const header = [
        ...short(20), ...short(0x800), ...short(0), ...short(time), ...short(date),
        ...long(crc32(bytes)), ...long(size), ...long(size), ...short(encoded.length), ...short(0)
      ];
      data.push(long(0x04034b50), header, encoded, bytes);
      directory.push(long(0x02014b50), short(20), header, new Uint8Array(10), long(offset), encoded);
      offset += 30 + encoded.length + size;
      length += 46 + encoded.length;
    }
    ensure(offset + length + 22 < 0xffffffff, '压缩包过大，超出标准 ZIP 限制。');
    const end = [80, 75, 5, 6, 0, 0, 0, 0, ...short(files.length), ...short(files.length),
      ...long(length), ...long(offset), 0, 0];
    return join([...data, ...directory, end]);
  }

  return {safePath, zip};
})();
