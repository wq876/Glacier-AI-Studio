/* 公共前端工具（纯函数、无副作用，各页最先加载）
 *
 * esc()：HTML 转义。凡是把后端数据（任务名/影像名/错误信息/文件名）拼进
 * innerHTML 的地方都必须套一层，否则一次写入即可在 5 个页面执行脚本
 * （存储型 XSS，可读取同源全部 API 数据）。
 */
function esc(v) {
  if (v === null || v === undefined) return '';
  return String(v).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

/* attr()：属性值转义（title/data-* 等），比 esc 少处理换行 */
function attr(v) {
  return esc(v).replace(/\n/g, ' ');
}
