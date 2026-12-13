/*!
 * QR Code generator - 纯 JS 实现，无外部依赖
 * 支持 byte 模式，自动选择版本 1-10，纠错级别 M
 * 生成 SVG 二维码（可缩放、可打印）
 * 算法参考 qrcode 公共实现（MIT），精简内联以便独立运行
 */
(function (global) {
  'use strict';

  // Galois Field(256) 乘法表与 Reed-Solomon 相关工具
  var EXP = new Uint8Array(512), LOG = new Uint8Array(256);
  (function () {
    var x = 1;
    for (var i = 0; i < 255; i++) { EXP[i] = x; LOG[x] = i; x <<= 1; if (x & 0x100) x ^= 0x11D; }
    for (var j = 255; j < 512; j++) EXP[j] = EXP[j - 255];
  })();
  function gmul(a, b) { return (a === 0 || b === 0) ? 0 : EXP[LOG[a] + LOG[b]]; }

  // 每个版本的数据码字总数与每块纠错码字数（纠错级别 M）
  // [totalDataCodewords, ecCodewordsPerBlock, numBlocks]
  var ECC = [
    null,
    [16, 10, 1], [28, 16, 1], [44, 26, 1], [64, 18, 2], [86, 24, 2],
    [108, 16, 4], [124, 18, 4], [154, 22, 4], [182, 22, 5], [216, 26, 5]
  ];

  function rsGenerator(degree) {
    var result = [1];
    for (var i = 0; i < degree; i++) {
      var next = new Array(result.length + 1).fill(0);
      for (var j = 0; j < result.length; j++) {
        next[j] ^= gmul(result[j], EXP[i]);
        next[j + 1] ^= result[j];
      }
      result = next;
    }
    return result;
  }
  function rsRemainder(data, generator) {
    var result = new Array(generator.length).fill(0);
    for (var i = 0; i < data.length; i++) {
      var factor = data[i] ^ result.shift();
      result.push(0);
      for (var j = 0; j < generator.length; j++) result[j] ^= gmul(generator[j], factor);
    }
    return result;
  }

  function utf8Bytes(str) {
    var out = [], i = 0;
    while (i < str.length) {
      var c = str.charCodeAt(i++);
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xC0 | (c >> 6), 0x80 | (c & 0x3F));
      else if (c >= 0xD800 && c <= 0xDBFF && i < str.length) {
        var c2 = str.charCodeAt(i++);
        var cp = 0x10000 + ((c - 0xD800) << 10) + (c2 - 0xDC00);
        out.push(0xF0 | (cp >> 18), 0x80 | ((cp >> 12) & 0x3F), 0x80 | ((cp >> 6) & 0x3F), 0x80 | (cp & 0x3F));
      } else out.push(0xE0 | (c >> 12), 0x80 | ((c >> 6) & 0x3F), 0x80 | (c & 0x3F));
    }
    return out;
  }

  function buildCodewords(text) {
    var data = utf8Bytes(text);
    var version = 0;
    for (var v = 1; v <= 10; v++) {
      var capacity = ECC[v][0];
      if (data.length + 2 <= capacity) { version = v; break; }
    }
    if (!version) throw new Error('内容过长，超出支持范围');
    var capacity = ECC[version][0];
    var bits = [];
    function append(num, len) { for (var i = len - 1; i >= 0; i--) bits.push((num >> i) & 1); }
    append(4, 4);                       // byte 模式
    append(data.length, version < 10 ? 8 : 16);
    for (var i = 0; i < data.length; i++) append(data[i], 8);
    // 终止符 + 补齐到字节
    for (var t = 0; t < 4 && bits.length < capacity * 8; t++) bits.push(0);
    while (bits.length % 8 !== 0) bits.push(0);
    var codewords = [];
    for (var b = 0; b < bits.length; b += 8) {
      var byte = 0;
      for (var k = 0; k < 8; k++) byte = (byte << 1) | bits[b + k];
      codewords.push(byte);
    }
    // 交替填充 0xEC 0x11
    var pad = 0xEC;
    while (codewords.length < capacity) { codewords.push(pad); pad ^= (0xEC ^ 0x11); }

    var ecPerBlock = ECC[version][1], numBlocks = ECC[version][2];
    var shortBlockLen = Math.floor(capacity / numBlocks);
    var numShort = numBlocks - (capacity % numBlocks);
    var gen = rsGenerator(ecPerBlock);
    var blocks = [], eccBlocks = [], idx = 0;
    for (var n = 0; n < numBlocks; n++) {
      var len = shortBlockLen + (n >= numShort ? 1 : 0);
      var block = codewords.slice(idx, idx + len); idx += len;
      blocks.push(block);
      eccBlocks.push(rsRemainder(block, gen));
    }
    // 交织数据码字与纠错码字
    var final = [];
    var maxDataLen = Math.max.apply(null, blocks.map(function (x) { return x.length; }));
    for (var c = 0; c < maxDataLen; c++)
      for (var n2 = 0; n2 < numBlocks; n2++) if (c < blocks[n2].length) final.push(blocks[n2][c]);
    for (var e = 0; e < ecPerBlock; e++)
      for (var n3 = 0; n3 < numBlocks; n3++) final.push(eccBlocks[n3][e]);
    return { modules: placeModules(final, version), version: version, size: version * 4 + 17 };
  }

  var ALIGN = [
    null, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]
  ];

  function placeModules(codewords, version) {
    var size = version * 4 + 17;
    var modules = [], reserved = [];
    for (var r = 0; r < size; r++) { modules.push(new Array(size).fill(0)); reserved.push(new Array(size).fill(0)); }
    function setfn(r, c, dark) { if (r >= 0 && r < size && c >= 0 && c < size) { modules[r][c] = dark ? 1 : 0; reserved[r][c] = 1; } }

    // 定位图案 + 分隔符
    function finder(row, col) {
      for (var dr = -1; dr <= 7; dr++) for (var dc = -1; dc <= 7; dc++) {
        var rr = row + dr, cc = col + dc;
        if (rr < 0 || rr >= size || cc < 0 || cc >= size) continue;
        var inDark = (dr >= 0 && dr <= 6 && (dc === 0 || dc === 6)) ||
                     (dc >= 0 && dc <= 6 && (dr === 0 || dr === 6)) ||
                     (dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4);
        setfn(rr, cc, inDark);
      }
    }
    finder(0, 0); finder(0, size - 7); finder(size - 7, 0);

    // 校准图案
    var positions = ALIGN[version];
    for (var i = 0; i < positions.length; i++) for (var j = 0; j < positions.length; j++) {
      var pr = positions[i], pc = positions[j];
      if ((i === 0 && j === 0) || (i === 0 && j === positions.length - 1) || (i === positions.length - 1 && j === 0)) continue;
      for (var dr2 = -2; dr2 <= 2; dr2++) for (var dc2 = -2; dc2 <= 2; dc2++)
        setfn(pr + dr2, pc + dc2, Math.max(Math.abs(dr2), Math.abs(dc2)) !== 1);
    }

    // 时序图案
    for (var i2 = 8; i2 < size - 8; i2++) { setfn(6, i2, i2 % 2 === 0); setfn(i2, 6, i2 % 2 === 0); }

    // 预留格式信息区（注意跳过 row/col 6，那是时序图案交叉点）
    for (var i3 = 0; i3 < 6; i3++) { setfn(8, i3, false); setfn(i3, 8, false); }
    setfn(8, 7, false); setfn(8, 8, false); setfn(7, 8, false);
    for (var i3b = 0; i3b < 8; i3b++) { setfn(size - 1 - i3b, 8, false); setfn(8, size - 1 - i3b, false); }
    // 版本信息（version >= 7）
    if (version >= 7) {
      var bits = version, rem = version;
      for (var b2 = 0; b2 < 12; b2++) rem = (rem << 1) ^ ((rem >> 11) * 0x1F25);
      bits = (version << 12) | rem;
      for (var i4 = 0; i4 < 18; i4++) {
        var bit = ((bits >> i4) & 1) !== 0;
        var a = size - 11 + i4 % 3, b3 = Math.floor(i4 / 3);
        setfn(b3, a, bit); setfn(a, b3, bit);
      }
    }

    // 放置数据码字（之字形）
    var bitIndex = 0, upward = true;
    for (var right = size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (var vert = 0; vert < size; vert++) {
        var row2 = upward ? size - 1 - vert : vert;
        for (var col2 = right; col2 >= right - 1; col2--) {
          if (!reserved[row2][col2] && bitIndex < codewords.length * 8) {
            var bit = ((codewords[bitIndex >> 3] >> (7 - (bitIndex & 7))) & 1) !== 0;
            modules[row2][col2] = bit ? 1 : 0;
            bitIndex++;
          }
        }
      }
      upward = !upward;
    }

    // 掩码（选择 8 种中罚分最低）
    var bestMask = 0, bestPenalty = Infinity, bestModules = null;
    for (var mask = 0; mask < 8; mask++) {
      var candidate = modules.map(function (row) { return row.slice(); });
      applyMask(candidate, reserved, mask);
      drawFormat(candidate, size, mask);
      var penalty = computePenalty(candidate);
      if (penalty < bestPenalty) { bestPenalty = penalty; bestMask = mask; bestModules = candidate; }
    }
    return bestModules;
  }

  function maskBit(mask, r, c) {
    switch (mask) {
      case 0: return (r + c) % 2 === 0;
      case 1: return r % 2 === 0;
      case 2: return c % 3 === 0;
      case 3: return (r + c) % 3 === 0;
      case 4: return (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
      case 5: return (r * c) % 2 + (r * c) % 3 === 0;
      case 6: return ((r * c) % 2 + (r * c) % 3) % 2 === 0;
      case 7: return ((r + c) % 2 + (r * c) % 3) % 2 === 0;
    }
  }
  function applyMask(modules, reserved, mask) {
    for (var r = 0; r < modules.length; r++) for (var c = 0; c < modules.length; c++)
      if (!reserved[r][c] && maskBit(mask, r, c)) modules[r][c] ^= 1;
  }
  function drawFormat(modules, size, mask) {
    var data = (0 << 3) | mask; // 纠错级别 M = 0x00
    var rem = data;
    for (var i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >> 9) * 0x537);
    var bits = (((data << 10) | rem) ^ 0x5412);
    function put(row, col, bit) { modules[row][col] = bit ? 1 : 0; }
    for (var i2 = 0; i2 <= 5; i2++) put(8, i2, ((bits >> i2) & 1) !== 0);
    put(8, 7, ((bits >> 6) & 1) !== 0); put(8, 8, ((bits >> 7) & 1) !== 0);
    put(7, 8, ((bits >> 8) & 1) !== 0);
    for (var i3 = 9; i3 < 15; i3++) put(14 - i3, 8, ((bits >> i3) & 1) !== 0);
    for (var i4 = 0; i4 < 8; i4++) put(size - 1 - i4, 8, ((bits >> i4) & 1) !== 0);
    for (var i5 = 8; i5 < 15; i5++) put(8, size - 15 + i5, ((bits >> i5) & 1) !== 0);
    put(size - 8, 8, 1);
  }
  function computePenalty(modules) {
    var size = modules.length, penalty = 0;
    function runPenalty(n) { return n === 5 ? 3 : n === 6 ? 4 : n === 7 ? 4 : n >= 8 ? (n - 5) : 0; }
    for (var r = 0; r < size; r++) { var run = 1; for (var c = 1; c < size; c++) { if (modules[r][c] === modules[r][c - 1]) run++; else { penalty += runPenalty(run); run = 1; } } penalty += runPenalty(run); }
    for (var c2 = 0; c2 < size; c2++) { var run2 = 1; for (var r2 = 1; r2 < size; r2++) { if (modules[r2][c2] === modules[r2 - 1][c2]) run2++; else { penalty += runPenalty(run2); run2 = 1; } } penalty += runPenalty(run2); }
    return penalty;
  }

  function toSVG(text, opts) {
    opts = opts || {};
    var result = buildCodewords(text);
    var modules = result.modules, size = result.size;
    var quiet = opts.quiet !== undefined ? opts.quiet : 4;
    var scale = opts.scale || 6;
    var dim = (size + quiet * 2) * scale;
    var s = '<svg xmlns="http://www.w3.org/2000/svg" width="' + dim + '" height="' + dim + '" viewBox="0 0 ' + (size + quiet * 2) + ' ' + (size + quiet * 2) + '" shape-rendering="crispEdges">';
    s += '<rect width="100%" height="100%" fill="' + (opts.light || '#ffffff') + '"/>';
    for (var r = 0; r < size; r++) for (var c = 0; c < size; c++)
      if (modules[r][c]) s += '<rect x="' + (c + quiet) + '" y="' + (r + quiet) + '" width="1" height="1" fill="' + (opts.dark || '#000000') + '"/>';
    s += '</svg>';
    return s;
  }

  global.QRCode = {
    toSVG: toSVG,
    toDataURL: function (text, opts) {
      var svg = toSVG(text, opts);
      return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
    }
  };
})(typeof window !== 'undefined' ? window : this);
