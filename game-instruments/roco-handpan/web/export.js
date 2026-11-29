/* 手碟 · 九音 —— 导出
 *
 * 只干「把已经画好的东西变成文件」这一件事：排版在 jianpu.js，绘制也在那儿。
 * 多页 PNG 会拼成一张长图（曲谱通常是 A4 一页一张，但发群里长图更好用）；
 * 多页 SVG 合并成一个文件，外面的排版软件能直接置入。
 */
(function (global) {
  'use strict';

  function pad2(n) { return String(n).padStart(2, '0'); }

  function stamp(date) {
    const d = date || new Date();
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
  }

  function safeName(title) {
    const base = String(title || 'handpan').replace(/[\\/:*?"<>|\s]+/g, '_').trim();
    return (base || 'handpan').slice(0, 60);
  }

  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 5000);
  }

  function canvasToBlob(canvas) {
    return new Promise(function (resolve, reject) {
      if (canvas.toBlob) {
        canvas.toBlob(function (blob) {
          if (blob) resolve(blob);
          else reject(new Error('PNG 编码失败'));
        }, 'image/png');
      } else {
        try {
          const url = canvas.toDataURL('image/png');
          const buf = atob(url.split(',')[1]);
          const arr = new Uint8Array(buf.length);
          for (let i = 0; i < buf.length; i++) arr[i] = buf.charCodeAt(i);
          resolve(new Blob([arr], { type: 'image/png' }));
        } catch (err) {
          reject(err);
        }
      }
    });
  }

  /** 导出 PNG（多页拼长图）。render 由调用方给：本文件不认识简谱。 */
  function exportPNG(pages, title, opts) {
    opts = opts || {};
    const render = opts.render;
    if (!render) return Promise.reject(new Error('缺少渲染函数'));
    if (!pages.length) return Promise.reject(new Error('没有可导出的页'));

    // 长曲子不能无脑 2×：10 页长图在手机上会吃掉几百 MB。
    // 超过 12000 物理像素就往下退，最低 1×（打印仍然清楚，只是放大看会糊）。
    let scale = opts.scale || 2;
    let totalH = 0;
    let maxW = 0;
    pages.forEach(function (p) {
      totalH += p.height;
      maxW = Math.max(maxW, p.width);
    });
    while (scale > 1 && (totalH + pages.length * 14) * scale > 12000) scale -= 0.25;

    const gap = Math.round(14 * scale);
    const width = Math.round(maxW * scale);
    const height = Math.round(totalH * scale) + gap * (pages.length - 1);

    const out = document.createElement('canvas');
    out.width = width;
    out.height = height;
    const ctx = out.getContext('2d');
    ctx.fillStyle = '#e4dfd2';
    ctx.fillRect(0, 0, width, height);

    // 复用同一张临时画布：画一页贴一页，峰值内存只有「长图 + 一页」
    const tmp = document.createElement('canvas');
    let y = 0;
    pages.forEach(function (page) {
      render(tmp, page, scale);
      ctx.drawImage(tmp, 0, y);
      y += tmp.height + gap;
    });

    return canvasToBlob(out).then(function (blob) {
      const name = safeName(title) + '.png';
      download(blob, name);
      const info = { name: name, size: blob.size, pages: pages.length, scale: scale };
      out.width = 1;
      out.height = 1;
      tmp.width = 1;
      tmp.height = 1;
      return info;
    });
  }

  /** 导出 SVG（多页堆成一列，仍是矢量） */
  function exportSVG(pages, title) {
    const inner = [];
    let offset = 0;
    let width = 0;
    pages.forEach(function (page) {
      inner.push('<g transform="translate(0 ' + offset + ')">');
      inner.push(page.svg);
      inner.push('</g>');
      offset += page.height + 14;
      width = Math.max(width, page.width);
    });

    const head = '<svg xmlns="http://www.w3.org/2000/svg" width="' + width + '" height="'
      + Math.max(1, offset - 14) + '" viewBox="0 0 ' + width + ' ' + Math.max(1, offset - 14) + '">'
      + '<rect width="100%" height="100%" fill="#e4dfd2"/>';
    const text = [head].concat(inner).concat(['</svg>']).join('\n');
    const blob = new Blob([text], { type: 'image/svg+xml;charset=utf-8' });
    const name = safeName(title) + '.svg';
    download(blob, name);
    return { name: name, size: blob.size, pages: pages.length };
  }

  global.HandpanExport = {
    exportPNG: exportPNG,
    exportSVG: exportSVG,
    stamp: stamp,
    safeName: safeName
  };
})(window);
