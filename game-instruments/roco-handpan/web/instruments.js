/* 转录声部（乐器）表：英文 id 与 `muscriptor --instruments` 完全一致，中文名只做显示。
 *
 * 唯一外部数据源是 tools/instruments.py（Python 侧同名表），两边必须同步：
 * tests/test_instruments.py 会逐项比对，少一个/顺序不同都会报错。
 *
 * 用法：
 *   HandpanInstruments.label('acoustic_piano')     -> '原声钢琴'
 *   HandpanInstruments.fill(selectElement, allowed) // allowed 可传服务端 caps.targets
 *
 * 页面加载时自动填充 #transcribe-target（若存在），默认选中原声钢琴：
 * 留「自动识别」会把钢琴曲误拆成 drums / electric_bass 两条轨（实测），所以不做默认。
 */
(function (g) {
  const GROUPS = [
    { id: 'keys', label: '键盘与槌击', items: [
      ['acoustic_piano', '原声钢琴', '纯钢琴曲首选', 1],
      ['electric_piano', '电钢琴', '电钢/加效果器的钢琴'],
      ['chromatic_percussion', '色彩打击乐', '钟琴、马林巴、八音盒', 1],
      ['organ', '风琴', '管风琴、手风琴']
    ] },
    { id: 'guitar', label: '吉他', items: [
      ['acoustic_guitar', '原声吉他', '民谣/古典吉他'],
      ['clean_electric_guitar', '清音电吉他', '无失真'],
      ['distorted_electric_guitar', '失真电吉他', '过载/失真']
    ] },
    { id: 'bass', label: '贝司', items: [
      ['acoustic_bass', '原声贝司', '低音提琴拨奏'],
      ['electric_bass', '电贝司', '混音里的低音线']
    ] },
    { id: 'strings', label: '弦乐', items: [
      ['violin', '小提琴', ''],
      ['viola', '中提琴', ''],
      ['cello', '大提琴', ''],
      ['contrabass', '低音提琴', ''],
      ['orchestral_harp', '竖琴', '拨弦，适合手碟改编', 1]
    ] },
    { id: 'ensemble', label: '合奏与打击', items: [
      ['timpani', '定音鼓', ''],
      ['string_ensemble', '弦乐合奏', '弦乐群，不是独奏'],
      ['synth_strings', '合成弦乐', ''],
      ['orchestra_hit', '乐队齐奏', 'Orchestra Hit'],
      ['drums', '鼓组', '识别成鼓后基本没法转手碟']
    ] },
    { id: 'brass', label: '铜管', items: [
      ['trumpet', '小号', ''],
      ['trombone', '长号', ''],
      ['tuba', '大号', ''],
      ['french_horn', '圆号', ''],
      ['brass_section', '铜管组', '整组铜管']
    ] },
    { id: 'reed', label: '萨克斯与木管', items: [
      ['soprano_and_alto_sax', '高音/中音萨克斯', ''],
      ['tenor_sax', '次中音萨克斯', ''],
      ['baritone_sax', '上低音萨克斯', ''],
      ['oboe', '双簧管', ''],
      ['english_horn', '英国管', ''],
      ['bassoon', '巴松（大管）', ''],
      ['clarinet', '单簧管', ''],
      ['flutes', '长笛', '']
    ] },
    { id: 'synth', label: '合成与人声', items: [
      ['synth_lead', '合成主音', ''],
      ['synth_pad', '合成铺底', ''],
      ['voice', '人声', '歌唱旋律；纯器乐别选', 1]
    ] }
  ];

  const labels = {}, ids = [];
  GROUPS.forEach(group => group.items.forEach(item => { ids.push(item[0]); labels[item[0]] = item[1]; }));

  const DEFAULT_TARGET = 'acoustic_piano';
  let filled = false;

  function label(id) {
    if (id === 'auto') return '自动识别';
    return labels[id] || id;
  }

  /* 用 35 项全表重建一个 <select>。allowed 传了就只留其中的（服务端 transkun 只支持 2 个）。
     保持已选中的值；没有就落到原声钢琴。 */
  function fill(select, allowed) {
    if (!select) return null;
    const allow = Array.isArray(allowed) && allowed.length ? new Set(allowed) : null;
    const previous = select.value;
    select.textContent = '';

    if (!allow || allow.has('auto')) {
      const opt = document.createElement('option');
      opt.value = 'auto';
      opt.textContent = '自动识别（不推荐：会把钢琴拆成鼓/贝司）';
      select.appendChild(opt);
    }
    GROUPS.forEach(group => {
      const visible = group.items.filter(item => !allow || allow.has(item[0]));
      if (!visible.length) return;
      const box = document.createElement('optgroup');
      box.label = group.label;
      visible.forEach(item => {
        const opt = document.createElement('option');
        opt.value = item[0];
        opt.textContent = item[1];
        if (item[2]) opt.title = item[0] + ' · ' + item[2];
        if (item[3]) opt.dataset.handy = '1';
        box.appendChild(opt);
      });
      select.appendChild(box);
    });

    select.value = (previous && select.querySelector('option[value="' + previous + '"]'))
      ? previous
      : (allow && !allow.has(DEFAULT_TARGET) ? (select.options[0] || {}).value : DEFAULT_TARGET);
    filled = true;
    return select.value;
  }

  const api = { groups: GROUPS, ids, labels, label, fill, DEFAULT_TARGET, isFilled: () => filled };
  g.HandpanInstruments = api;

  if (typeof document !== 'undefined') {
    const boot = () => {
      const select = document.getElementById('transcribe-target');
      if (select) fill(select);
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
  }
})(typeof window !== 'undefined' ? window : globalThis);
