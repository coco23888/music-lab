"""muscriptor 的 35 个乐器组（--instruments 的可选值）与中文名。

来源：`muscriptor list-instruments`（v1，与 MT3 full-plus 音色组一致）。
英文 id 直接进命令行，中文名只做显示；第三列是对出谱的影响提示。

两份数据必须同步：本文件（Python 侧：lab/run.py、web/transcribe_service.py）
与 `web/instruments.js`（前端下拉）。`tests/test_instruments.py` 会比对。

分组按 GM 家族归并，方便前端 <optgroup>。
"""

# (组 id, 组中文名, [(英文 id, 中文名, 提示)])
GROUPS = [
    ('keys', '键盘与槌击', [
        ('acoustic_piano', '原声钢琴', '纯钢琴曲首选'),
        ('electric_piano', '电钢琴', '电钢/加效果器的钢琴'),
        ('chromatic_percussion', '色彩打击乐', '钟琴、马林巴、八音盒'),
        ('organ', '风琴', '管风琴、手风琴'),
    ]),
    ('guitar', '吉他', [
        ('acoustic_guitar', '原声吉他', '民谣/古典吉他'),
        ('clean_electric_guitar', '清音电吉他', '无失真'),
        ('distorted_electric_guitar', '失真电吉他', '过载/失真'),
    ]),
    ('bass', '贝司', [
        ('acoustic_bass', '原声贝司', '低音提琴拨奏'),
        ('electric_bass', '电贝司', '混音里的低音线'),
    ]),
    ('strings', '弦乐', [
        ('violin', '小提琴', ''),
        ('viola', '中提琴', ''),
        ('cello', '大提琴', ''),
        ('contrabass', '低音提琴', ''),
        ('orchestral_harp', '竖琴', '拨弦，适合手碟改编'),
    ]),
    ('ensemble', '合奏与打击', [
        ('timpani', '定音鼓', ''),
        ('string_ensemble', '弦乐合奏', '弦乐群，不是独奏'),
        ('synth_strings', '合成弦乐', ''),
        ('orchestra_hit', '乐队齐奏', 'Orchestra Hit'),
        ('drums', '鼓组', '识别成鼓后基本没法转手碟'),
    ]),
    ('brass', '铜管', [
        ('trumpet', '小号', ''),
        ('trombone', '长号', ''),
        ('tuba', '大号', ''),
        ('french_horn', '圆号', ''),
        ('brass_section', '铜管组', '整组铜管'),
    ]),
    ('reed', '萨克斯与木管', [
        ('soprano_and_alto_sax', '高音/中音萨克斯', ''),
        ('tenor_sax', '次中音萨克斯', ''),
        ('baritone_sax', '上低音萨克斯', ''),
        ('oboe', '双簧管', ''),
        ('english_horn', '英国管', ''),
        ('bassoon', '巴松（大管）', ''),
        ('clarinet', '单簧管', ''),
        ('flutes', '长笛', ''),
    ]),
    ('synth', '合成与人声', [
        ('synth_lead', '合成主音', ''),
        ('synth_pad', '合成铺底', ''),
        ('voice', '人声', '歌唱旋律；纯器乐别选'),
    ]),
]

IDS = [item[0] for _, _, items in GROUPS for item in items]
LABELS = {item[0]: item[1] for _, _, items in GROUPS for item in items}
HINTS = {item[0]: item[2] for _, _, items in GROUPS for item in items}

# 手碟改编里真正好用的四个：单旋律/单键盘类。其余多为「有就该选」，选了会把别的声部丢掉。
HANDY = ('acoustic_piano', 'chromatic_percussion', 'orchestral_harp', 'voice')

AUTO = 'auto'


def is_known(name: str) -> bool:
    return name in LABELS


def label(name: str) -> str:
    return '自动检测' if name == AUTO else LABELS.get(name, name)


def _width(text: str) -> int:
    """终端显示宽度：中文/全角算 2，其余算 1。"""
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in text)


def table_text() -> str:
    """给 --list-instruments 用的纯文本表。"""
    key_w = max(len(i) for i in IDS) + 2
    cn_w = max(_width(cn) for cn in LABELS.values()) + 3
    lines = []
    for _, group_cn, items in GROUPS:
        lines.append(f'[{group_cn}]')
        for key, cn, hint in items:
            mark = ' *' if key in HANDY else '  '
            pad = ' ' * max(1, cn_w - _width(cn))
            lines.append(f'  {key.ljust(key_w)}{cn}{pad}{mark}' + (f' {hint}' if hint else ''))
    lines.append('')
    lines.append('  * = 手碟改编常用；auto = 自动检测（本项目不建议，会把钢琴误拆成鼓/贝司）')
    return '\n'.join(lines)
