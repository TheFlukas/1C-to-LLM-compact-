#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cfg2compact.py — сжатие текстового отчёта по конфигурации 1С (дерево свойств с табуляцией)
в компактный Markdown/JSON, удобный для LLM-контекста.

Что делает:
  * убирает «шум»: пустые значения, Имя (дублирует путь), служебные поля и свойства,
    равные значению по умолчанию для данного вида объекта (дефолты считаются автоматически
    как самое частое значение по всей конфигурации и пишутся в _defaults.md — ничего не теряется);
  * печатает реквизиты/измерения/ресурсы одной строкой: `Имя «Синоним»: Тип; отличия`;
  * сокращает типы (СправочникСсылка.X -> Спр.X, Строка(100, Переменная) -> Стр(100));
  * раскладывает по файлам: один файл на вид объектов, крупные виды — по файлу на объект;
  * строит перекрёстные связи: «регистр сведений как поле объекта»
    (измерение регистра имеет тип-ссылку на документ/справочник) — прямо в файле объекта
    и в _register_fields.md.

Использование:
  python3 cfg2compact.py report.txt -o out
  python3 cfg2compact.py main.txt ext1.txt ext2.txt -o out        # основная + расширения
  python3 cfg2compact.py report.txt -o out --format json
Только стандартная библиотека Python 3.8+.
"""
import argparse
import collections
import json
import os
import re
import sys

# ----------------------------------------------------------------------------------------
# Настройки
# ----------------------------------------------------------------------------------------
ALWAYS_DROP = {'Имя', 'ОбъектРасширяемойКонфигурации', 'ПринадлежностьОбъекта'}
NEVER_DEFAULT = {'Тип', 'Синоним', 'ПринадлежностьОбъекта'}
MAX_VALUE_LEN = 500

TYPE_ABBR = [  # порядок важен: длинные префиксы раньше
    ('ПланВидовХарактеристикСсылка.', 'ПВХ.'),
    ('ПланВидовХарактеристикОбъект.', 'ПВХОбъект.'),
    ('ПланОбменаСсылка.', 'ПлОбм.'),
    ('БизнесПроцессСсылка.', 'БП.'),
    ('ПланСчетовСсылка.', 'ПлСч.'),
    ('СправочникСсылка.', 'Спр.'),
    ('ДокументСсылка.', 'Док.'),
    ('ПеречислениеСсылка.', 'Пер.'),
    ('ЗадачаСсылка.', 'Зад.'),
    ('ОпределяемыйТип.', 'ОпрТип.'),
]
TYPE_ABBR_LEGEND = [(b, a) for a, b in TYPE_ABBR]

# вид ссылки -> группа метаданных
REF_TO_GROUP = {
    'СправочникСсылка': 'Справочники', 'ДокументСсылка': 'Документы',
    'ПеречислениеСсылка': 'Перечисления',
    'ПланВидовХарактеристикСсылка': 'ПланыВидовХарактеристик',
    'ПланОбменаСсылка': 'ПланыОбмена', 'БизнесПроцессСсылка': 'БизнесПроцессы',
    'ЗадачаСсылка': 'Задачи',
}
# группы, имена объектов которых выводятся прямо в _index.md
CORE_GROUPS = ('Документы', 'Справочники', 'РегистрыСведений', 'РегистрыНакопления',
               'ПланыВидовХарактеристик', 'ПланыОбмена', 'Задачи', 'БизнесПроцессы',
               'ЖурналыДокументов', 'Обработки', 'Отчеты',
               'HTTPСервисы', 'WebСервисы')

# единственное число (как в ссылках на метаданные) -> группа
SINGULAR_TO_GROUP = {
    'Справочник': 'Справочники', 'Документ': 'Документы', 'Перечисление': 'Перечисления',
    'ПланВидовХарактеристик': 'ПланыВидовХарактеристик', 'Характеристика': 'ПланыВидовХарактеристик',
    'ПланОбмена': 'ПланыОбмена', 'БизнесПроцесс': 'БизнесПроцессы', 'Задача': 'Задачи',
    'РегистрСведений': 'РегистрыСведений', 'РегистрНакопления': 'РегистрыНакопления',
    'РегистрБухгалтерии': 'РегистрыБухгалтерии', 'РегистрРасчета': 'РегистрыРасчета',
    'ПланСчетов': 'ПланыСчетов', 'ПланВидовРасчета': 'ПланыВидовРасчета',
    'Обработка': 'Обработки', 'Отчет': 'Отчеты', 'ОбщийМодуль': 'ОбщиеМодули',
    'ОбщаяФорма': 'ОбщиеФормы', 'ОбщийМакет': 'ОбщиеМакеты', 'ОбщаяКоманда': 'ОбщиеКоманды',
    'Константа': 'Константы', 'ПодпискаНаСобытие': 'ПодпискиНаСобытия',
    'РегламентноеЗадание': 'РегламентныеЗадания', 'ФункциональнаяОпция': 'ФункциональныеОпции',
    'ОпределяемыйТип': 'ОпределяемыеТипы', 'Подсистема': 'Подсистемы', 'Роль': 'Роли',
    'ПараметрСеанса': 'ПараметрыСеанса', 'ОбщийРеквизит': 'ОбщиеРеквизиты',
    'ЖурналДокументов': 'ЖурналыДокументов', 'HTTPСервис': 'HTTPСервисы', 'WebСервис': 'WebСервисы',
    'КритерийОтбора': 'КритерииОтбора', 'ГруппаКоманд': 'ГруппыКоманд',
    'ПараметрФункциональныхОпций': 'ПараметрыФункциональныхОпций',
}
REF_SUFFIXES = ('Ссылка', 'Объект', 'Менеджер', 'Выборка', 'Список', 'НаборЗаписей',
                'МенеджерЗаписи', 'КлючЗаписи')
_ref_names = sorted(SINGULAR_TO_GROUP, key=len, reverse=True)
OBJ_REF_RE = re.compile(
    r'(?<![А-Яа-яЁёA-Za-z0-9_])(%s)(?:%s)?\.([А-Яа-яЁёA-Za-z0-9_]+)'
    % ('|'.join(map(re.escape, _ref_names)), '|'.join(REF_SUFFIXES)))
SKIP_REF_KEYS = {'Имя', 'Синоним', 'Комментарий', 'Подсказка', 'Пояснение',
                 'ОбъектРасширяемойКонфигурации', 'Формат', 'ФорматРедактирования'}
SHORT_GROUP = {
    'ОбщиеМодули': 'ОМ', 'ОбщиеФормы': 'ОФ', 'Подсистемы': 'Подсист', 'ПодпискиНаСобытия': 'Подп',
    'ФункциональныеОпции': 'ФО', 'ОпределяемыеТипы': 'ОпрТип', 'Роли': 'Роль', 'Константы': 'Конст',
    'РегламентныеЗадания': 'РегЗад', 'HTTPСервисы': 'HTTP', 'WebСервисы': 'Web',
    'ЖурналыДокументов': 'ЖД', 'ОбщиеРеквизиты': 'ОбщРек', 'ПараметрыСеанса': 'ПарамСеанса',
    'ОбщиеКоманды': 'ОбщКоманда', 'ПараметрыФункциональныхОпций': 'ПарамФО', 'ОбщиеМакеты': 'ОбщМакет',
}
GROUP_SINGULAR = {
    'Справочники': 'Спр', 'Документы': 'Док', 'Перечисления': 'Пер',
    'ПланыВидовХарактеристик': 'ПВХ', 'ПланыОбмена': 'ПлОбм',
    'БизнесПроцессы': 'БП', 'Задачи': 'Зад', 'РегистрыСведений': 'РС',
    'РегистрыНакопления': 'РН', 'Обработки': 'Обр', 'Отчеты': 'Отч',
}


GROUP_SINGULAR.update(SHORT_GROUP)


# ----------------------------------------------------------------------------------------
# Разбор
# ----------------------------------------------------------------------------------------
class Node:
    __slots__ = ('path', 'name', 'kind', 'props', 'children', 'indent', 'is_section', 'parent')

    def __init__(self, path, indent, is_section=False):
        self.path = path
        self.name = path.split('.')[-1] if not is_section else path
        self.kind = ''
        self.props = collections.OrderedDict()
        self.children = []
        self.indent = indent
        self.is_section = is_section
        self.parent = None


class ListProp:
    __slots__ = ('key', 'items', 'indent')

    def __init__(self, key, indent):
        self.key, self.items, self.indent = key, [], indent


def read_text(path):
    """Читает отчёт в любой из частых кодировок: UTF-16 (BOM), UTF-8 (с BOM или без), иначе cp1251.
    Читает в текстовом режиме (переводы строк нормализуются сами) — без лишних копий в памяти."""
    with open(path, 'rb') as f:
        head = f.read(2)
    encs = ['utf-16'] if head in (b'\xff\xfe', b'\xfe\xff') else ['utf-8-sig', 'cp1251']
    for enc in encs:
        try:
            with open(path, encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    with open(path, encoding='cp1251', errors='replace') as f:
        return f.read()


def logical_lines(path):
    """Читает файл, склеивая многострочные значения в кавычках. Возвращает (indent, text)."""
    raw = read_text(path).split('\n')
    i, n = 0, len(raw)
    while i < n:
        line = raw[i]
        i += 1
        if not line.strip():
            continue
        s = line.lstrip('\t')
        indent = len(line) - len(s)
        s = s.rstrip('\r')
        if s.startswith(' ') and s.lstrip(' ').startswith('- '):   # « - 0» в секции Характеристики
            s = s.lstrip(' ')
        if s.count('"') % 2 == 1:           # незакрытая кавычка — значение продолжается
            parts = [s]
            while i < n:
                nxt = raw[i].rstrip('\r')
                i += 1
                parts.append(nxt.strip())
                if sum(p.count('"') for p in parts) % 2 == 0:
                    break
            s = ' '.join(parts)
        yield indent, s


def unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        v = v[1:-1].replace('""', '"')
    return re.sub(r'\s+', ' ', v).strip()


KV = re.compile(r'^([^\s":][^":]*?):\s*(".*")\s*$', re.S)
KEY_LIST = re.compile(r'^([^\s":][^":]*?):\s*$')


def parse(path):
    root = Node('__root__', -1, True)
    root.kind = ''
    stack = [root]
    bad = 0
    for indent, s in logical_lines(path):
        while len(stack) > 1 and stack[-1].indent >= indent:
            stack.pop()
        top = stack[-1]
        if s.startswith('- '):
            p = s[2:].strip()
            node = Node(p, indent)
            parent = top
            while isinstance(parent, ListProp):   # не должно случаться
                stack.pop()
                parent = stack[-1]
            node.parent = parent
            parts = p.split('.')
            if parent is root or (parent.kind == 'Конфигурации' and len(parts) == 2):
                node.kind = parts[0]
            elif parent.is_section:
                node.kind = parent.kind + '/' + parent.name
            elif len(parts) >= 2:
                node.kind = parent.kind + '/' + parts[-2]
            else:
                node.kind = parent.kind + '/?'
            parent.children.append(node)
            stack.append(node)
        elif s.startswith('"'):
            if isinstance(top, ListProp):
                top.items.append(unquote(s))
            else:
                bad += 1
        else:
            m = KV.match(s)
            if m:
                if isinstance(top, ListProp):
                    stack.pop()
                    top = stack[-1]
                top.props[m.group(1)] = unquote(m.group(2))
                continue
            m = KEY_LIST.match(s)
            if m:
                lp = ListProp(m.group(1), indent)
                top.props[m.group(1)] = lp.items
                stack.append(lp)
                continue
            if re.match(r'^[^\s":][^":]*$', s):       # «голый» ключ — секция (СтандартныеРеквизиты…)
                sec = Node(s.strip(), indent, True)
                sec.kind = top.kind
                sec.parent = top
                top.children.append(sec)
                stack.append(sec)
            else:
                bad += 1
    return root, bad


def walk(node):
    yield node
    for c in node.children:
        yield from walk(c)


# ----------------------------------------------------------------------------------------
# Дефолты и форматирование
# ----------------------------------------------------------------------------------------
def norm(v):
    if isinstance(v, list):
        return tuple(x for x in v if x)
    return v


def is_empty(v):
    return v in ('', ()) or v == ''


def compute_defaults(nodes, min_count):
    cnt = collections.defaultdict(collections.Counter)
    total = collections.Counter()
    for n in nodes:
        if n.is_section:
            continue
        total[n.kind] += 1
        for k, v in n.props.items():
            if k in NEVER_DEFAULT or k in ALWAYS_DROP:
                continue
            cnt[(n.kind, k)][norm(v) if not isinstance(v, list) else tuple(v)] += 1
    defaults = {}
    for (kind, k), c in cnt.items():
        if total[kind] < min_count:
            continue
        val, num = c.most_common(1)[0]
        # дефолт — значение, которое встречается у большинства объектов вида
        # (отсутствие свойства у части объектов учитывается через total)
        if num * 2 >= total[kind] and not is_empty(val):
            defaults[(kind, k)] = val
    return defaults, total


def abbr_type(t, short):
    if not short:
        return t
    for a, b in TYPE_ABBR:
        if t.startswith(a):
            return b + t[len(a):]
    m = re.match(r'^Строка\((\d+), (Переменная|Фиксированная)\)$', t)
    if m:
        ln = '' if m.group(1) == '0' else '(' + m.group(1) + (',ф' if m.group(2) == 'Фиксированная' else '') + ')'
        return 'Стр' + ln
    m = re.match(r'^Число\((\d+), (\d+)(, Неотрицательный)?\)$', t)
    if m:
        return 'Чис(%s,%s%s)' % (m.group(1), m.group(2), ',+' if m.group(3) else '')
    if t == 'Булево':
        return 'Бул'
    return t


def humanized_equal(name, syn):
    return re.sub(r'[\s_]', '', syn).lower() == re.sub(r'[\s_]', '', name).lower()


def clip(s, limit=None):
    limit = limit or MAX_VALUE_LEN
    return s if len(s) <= limit else s[:limit] + '…'


LONG_TEXT_KEYS = ('Подсказка', 'Пояснение', 'Комментарий')
_abbr_re = re.compile('(?<![А-Яа-яA-Za-z])(' + '|'.join(re.escape(a) for a, _ in TYPE_ABBR) + ')')
_abbr_map = dict(TYPE_ABBR)


def sv(k, v, ctx):
    """Сокращает значение свойства: свой префикс объекта убирается, ...Ссылка. -> Спр. и т.п."""
    if ctx.short:
        if ctx.cur:
            v = re.sub(r'(?<![А-Яа-яA-Za-z])[А-Яа-яA-Za-z]+\.%s\.' % re.escape(ctx.cur), '', v)
        v = _abbr_re.sub(lambda m: _abbr_map[m.group(1)], v)
    return clip(v, ctx.hint_len if k in LONG_TEXT_KEYS else None)


class Ctx:
    def __init__(self, defaults, short, hint_len=200):
        self.defaults = defaults
        self.short = short
        self.hint_len = hint_len
        self.cur = ''


def extras(n, ctx, skip=()):
    """Свойства узла, отличающиеся от умолчаний -> список строк 'Ключ=знач' / 'Флаг' / '!Флаг'."""
    out = []
    for k, v in n.props.items():
        if k in ALWAYS_DROP or k in ('Тип', 'Синоним') or k in skip:
            continue
        nv = tuple(v) if isinstance(v, list) else v
        if is_empty(norm(v)):
            continue
        if ctx.defaults.get((n.kind, k)) == nv:
            continue
        if isinstance(v, list):
            out.append('%s=%s' % (k, sv(k, ','.join(x for x in v if x), ctx)))
        elif v == 'Истина':
            out.append(k)
        elif v == 'Ложь':
            out.append('!' + k)
        else:
            out.append('%s=%s' % (k, sv(k, v, ctx)))
    return out


def label(n):
    syn = n.props.get('Синоним', '')
    s = n.name
    if syn and not humanized_equal(n.name, syn):
        s += ' «%s»' % syn
    own = n.props.get('ПринадлежностьОбъекта', 'Собственный')
    if own and own != 'Собственный':
        s += ' [З]'
    return s


def group_children(n):
    groups = collections.OrderedDict()
    for c in n.children:
        if c.is_section:                       # СтандартныеРеквизиты, Характеристики: пустые пропускаем
            if c.children:
                groups.setdefault(c.name, []).extend(c.children)
            continue
        parts = c.path.split('.')
        g = parts[-2] if len(parts) >= 2 else '?'
        groups.setdefault(g, []).append(c)
    return groups


def render_group(gname, items, ctx, pad, out, extra_props=None):
    infos = []
    simple = True
    for c in items:
        ex = extras(c, ctx)
        types = c.props.get('Тип')
        sub = c.children
        if types or ex or sub:
            simple = False
        infos.append((c, ex, types))
    if simple:
        out.append('%s%s: %s' % (pad, gname, ', '.join(label(c) for c in items)))
        return
    out.append('%s%s:' % (pad, gname))
    for c, ex, types in infos:
        rest = []
        if types:
            rest.append('|'.join(abbr_type(t, ctx.short) for t in types if t))
        rest += ex
        line = '%s- %s' % (pad, label(c))
        if rest:
            line += ': ' + '; '.join(rest)
        out.append(line)
        for g, its in group_children(c).items():
            render_group(g, its, ctx, pad + '  ', out)


def render_object(n, ctx, extra_lines=()):
    ctx.cur = n.name
    out = ['### %s' % label(n)]
    head_scalar, head_lists = [], []
    for k, v in n.props.items():
        if k in ALWAYS_DROP or k == 'Синоним':
            continue
        nv = tuple(v) if isinstance(v, list) else v
        if is_empty(norm(v)) or ctx.defaults.get((n.kind, k)) == nv:
            continue
        if isinstance(v, list):
            head_lists.append('%s: %s' % (k, sv(k, ', '.join(x for x in v if x), ctx)))
        elif v == 'Истина':
            head_scalar.append(k)
        elif v == 'Ложь':
            head_scalar.append('!' + k)
        else:
            head_scalar.append('%s=%s' % (k, sv(k, v, ctx)))
    if head_scalar:
        out.append('Свойства: ' + '; '.join(head_scalar))
    out += head_lists
    for g, its in group_children(n).items():
        render_group(g, its, ctx, '', out)
    out += list(extra_lines)
    return '\n'.join(out) + '\n'


def to_json(n, ctx):
    d = collections.OrderedDict()
    syn = n.props.get('Синоним', '')
    if syn and not humanized_equal(n.name, syn):
        d['синоним'] = syn
    own = n.props.get('ПринадлежностьОбъекта', 'Собственный')
    if own and own != 'Собственный':
        d['заимств'] = True
    types = n.props.get('Тип')
    if types:
        d['тип'] = [abbr_type(t, ctx.short) for t in types if t]
    ex = collections.OrderedDict()
    for k, v in n.props.items():
        if k in ALWAYS_DROP or k in ('Тип', 'Синоним'):
            continue
        nv = tuple(v) if isinstance(v, list) else v
        if is_empty(norm(v)) or ctx.defaults.get((n.kind, k)) == nv:
            continue
        ex[k] = [x for x in v if x] if isinstance(v, list) else (True if v == 'Истина' else False if v == 'Ложь' else v)
    if ex:
        d['св'] = ex
    for g, its in group_children(n).items():
        d[g] = collections.OrderedDict((c.name, to_json(c, ctx)) for c in its)
    return d


# ----------------------------------------------------------------------------------------
# Перекрёстные связи: регистры сведений как «поля» объектов
# ----------------------------------------------------------------------------------------
def parse_ref(t):
    """'СправочникСсылка.X' -> ('Справочники','X'); иначе None."""
    if '.' not in t:
        return None
    pre, name = t.split('.', 1)
    g = REF_TO_GROUP.get(pre)
    return (g, name) if g else None


def build_links(top_objects):
    dtypes = {}
    for o in top_objects:
        if o.kind == 'ОпределяемыеТипы':
            dtypes[o.name] = [t for t in o.props.get('Тип', []) if t]

    def expand(t, seen=()):
        if t.startswith('ОпределяемыйТип.'):
            nm = t.split('.', 1)[1]
            if nm in seen:
                return []
            res = []
            for x in dtypes.get(nm, []):
                res += expand(x, seen + (nm,))
            return res
        return [t]

    owner_regs = collections.defaultdict(list)      # (group,name) -> [(reg, dim, resources, period)]
    reg_info = collections.OrderedDict()
    for o in top_objects:
        if o.kind != 'РегистрыСведений':
            continue
        dims = [c for c in o.children if c.kind == 'РегистрыСведений/Измерения']
        res = [c for c in o.children if c.kind == 'РегистрыСведений/Ресурсы']
        res_s = ', '.join('%s(%s)' % (r.name, '|'.join(abbr_type(t, True) for t in r.props.get('Тип', []) if t))
                          for r in res)
        period = o.props.get('ПериодичностьРегистраСведений', '')
        owners_all = []
        dim_s = []
        for d in dims:
            ts = [t for t in d.props.get('Тип', []) if t]
            dim_s.append('%s(%s)' % (d.name, '|'.join(abbr_type(t, True) for t in ts)))
            for t in ts:
                for e in expand(t):
                    r = parse_ref(e)
                    if r:
                        owner_regs[r].append((o.name, d.name, res_s, period))
                        owners_all.append(r)
        reg_info[o.name] = dict(dims=dim_s, res=res_s, period=period, owners=owners_all,
                                syn=o.props.get('Синоним', ''),
                                mode=o.props.get('РежимЗаписи', ''))
    return owner_regs, reg_info



def build_refs(top_objects):
    """Обратные ссылки: (группа, имя) -> {владелец(группа, имя): [расположения]}.
    Берутся все значения свойств, где встречается ссылка на объект метаданных
    (типы, ПараметрыВыбора, Движения, Состав подсистем/ФО/планов обмена, Источник подписок и т.д.)."""
    refs = collections.defaultdict(lambda: collections.OrderedDict())
    for o in top_objects:
        okey = (o.kind, o.name)
        for n in walk(o):
            if n.is_section:
                continue
            parts = n.path.split('.')
            if n is o:
                loc = ''
            elif len(parts) >= 4:
                loc = '.'.join(parts[2:])
            else:
                loc = n.name
            for k, v in n.props.items():
                if k in SKIP_REF_KEYS:
                    continue
                vals = v if isinstance(v, list) else [v]
                found = set()
                for item in vals:
                    if item and '.' in item:
                        for m in OBJ_REF_RE.finditer(item):
                            found.add((SINGULAR_TO_GROUP[m.group(1)], m.group(2)))
                for tgt in found:
                    if tgt == okey:
                        continue
                    where = loc + ('' if k == 'Тип' else ('.' if loc else '') + k)
                    lst = refs[tgt].setdefault(okey, [])
                    if where not in lst:
                        lst.append(where)
    return refs


def ref_lines(refs, group, name, cap=60):
    r = refs.get((group, name))
    if not r:
        return []
    items = sorted(r.items(), key=lambda kv: (kv[0][0], kv[0][1]))
    parts = []
    for (g, nm), locs in items[:cap]:
        shown = [l for l in locs if l][:3]
        extra = len(locs) - len(shown)
        loc_s = ''
        if shown:
            loc_s = ' [' + '; '.join(shown) + (' +%d' % extra if extra > 0 else '') + ']'
        parts.append('%s.%s%s' % (GROUP_SINGULAR.get(g, g), nm, loc_s))
    tail = ' … ещё %d (ищи по имени grep-ом)' % (len(items) - cap) if len(items) > cap else ''
    return ['Используется в (%d объектов): %s%s' % (len(items), ', '.join(parts), tail)]


def owner_lines(owner_regs, group, name, cap=25):
    regs = owner_regs.get((group, name))
    if not regs:
        return []
    seen, lines = set(), []
    for reg, dim, res, period in regs:
        key = (reg, dim)
        if key in seen:
            continue
        seen.add(key)
        p = '' if period in ('', 'Непериодический') else ' ' + period
        lines.append('- РС.%s [изм. %s%s]: %s' % (reg, dim, p, res))
    more = ''
    if len(lines) > cap:
        more = ['- … ещё %d' % (len(lines) - cap)]
        lines = lines[:cap] + more
    return ['Регистры сведений с измерением-ссылкой на этот объект («поля через РС»):'] + lines


# ----------------------------------------------------------------------------------------
# Запись результата
# ----------------------------------------------------------------------------------------
def safe(name):
    return re.sub(r'[\\/:*?"<>|]', '_', name)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    return len(text.encode('utf-8'))


def process(inp, outdir, args):
    root, bad = parse(inp)
    cfg = root.children[0] if root.children and root.children[0].kind == 'Конфигурации' else root
    cfg_name = cfg.name if cfg is not root else os.path.splitext(os.path.basename(inp))[0]
    odir = os.path.join(outdir, safe(cfg_name))
    top = [c for c in cfg.children if not c.is_section]
    allnodes = list(walk(cfg))
    defaults, total = compute_defaults(allnodes, args.min_defaults)
    ctx = Ctx(defaults, not args.no_abbrev, args.hint_len)
    owner_regs, reg_info = build_links(top)
    refs = {} if args.no_refs else build_refs(top)

    groups = collections.OrderedDict()
    for o in top:
        groups.setdefault(o.kind, []).append(o)

    sizes = {}
    # 1. файлы групп
    for g, objs in groups.items():
        if args.format == 'json':
            data = collections.OrderedDict((o.name, to_json(o, ctx)) for o in objs)
            text = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
            sizes[g] = write(os.path.join(odir, g + '.json'), text)
            continue
        blocks = []
        for o in objs:
            extra = (owner_lines(owner_regs, g, o.name) if g in REF_TO_GROUP.values() else []) \
                + ref_lines(refs, g, o.name)
            blocks.append((o, render_object(o, ctx, extra)))
        full = '# %s (%d)\n\n' % (g, len(objs)) + '\n'.join(b for _, b in blocks)
        if len(full.encode('utf-8')) > args.split_bytes:
            idx = ['# %s (%d) — по файлу на объект: %s/<Имя>.md\n' % (g, len(objs), g)]
            tot = 0
            for o, b in blocks:
                sz = write(os.path.join(odir, g, safe(o.name) + '.md'), b)
                tot += sz
                idx.append('- %s  (%d КБ)' % (label(o), max(1, round(sz / 1024))))
            write(os.path.join(odir, g, '_список.md'), '\n'.join(idx) + '\n')
            sizes[g + '/ (по объектам)'] = tot
        else:
            sizes[g] = write(os.path.join(odir, g + '.md'), full)

    # 2. индекс (карта конфигурации)
    idx = ['# Карта конфигурации %s' % cfg_name, '']
    for k in ('Синоним', 'Версия', 'Поставщик'):
        if cfg.props.get(k):
            idx.append('%s: %s' % (k, cfg.props[k]))
    idx.append('')
    for g, objs in groups.items():
        if g == 'Конфигурации':
            continue
        fname = g + ('/' if any(k.startswith(g + '/') for k in sizes) else '.md')
        if g in CORE_GROUPS:
            idx.append('## %s (%d) — %s' % (g, len(objs), fname))
            # синонимы — только в небольших группах, иначе индекс разрастается
            idx.append(', '.join(label(o) if len(objs) <= 100 else o.name + (' [З]' if label(o).endswith('[З]') else '')
                                 for o in objs))
        else:
            idx.append('## %s (%d) — %s (список имён в файле)' % (g, len(objs), fname))
        idx.append('')
    write(os.path.join(odir, '_index.md'), '\n'.join(idx))

    # 3. регистры-как-поля
    if reg_info:
        rf = ['# Регистры сведений: измерения, ресурсы и объекты-«владельцы»',
              'Владельцы = типы-ссылки из измерений (ОпределяемыйТип раскрыт). Формат: РС.Имя «Синоним» [периодичность; режим записи]', '']
        for nm, ri in reg_info.items():
            syn = ' «%s»' % ri['syn'] if ri['syn'] and not humanized_equal(nm, ri['syn']) else ''
            owners = sorted({'%s.%s' % (GROUP_SINGULAR.get(g, g), n) for g, n in ri['owners']})
            rf.append('## РС.%s%s [%s; %s]' % (nm, syn, ri['period'] or '-', ri['mode'] or '-'))
            rf.append('Измерения: ' + (', '.join(ri['dims']) or '-'))
            rf.append('Ресурсы: ' + (ri['res'] or '-'))
            if owners:
                rf.append('Владельцы(%d): %s' % (len(owners), ', '.join(owners[:40]) + (' …' if len(owners) > 40 else '')))
            rf.append('')
        sizes['_register_fields'] = write(os.path.join(odir, '_register_fields.md'), '\n'.join(rf))

    # 4. дефолты
    df = ['# Значения свойств по умолчанию (в файлах объектов НЕ выводятся)',
          'Свойство опущено, если его значение = значению здесь (самое частое для вида объекта) или пусто.', '']
    byk = collections.OrderedDict()
    for (kind, k), v in sorted(defaults.items()):
        byk.setdefault(kind, []).append('%s=%s' % (k, ','.join(v) if isinstance(v, tuple) else v))
    for kind, items in byk.items():
        df.append('## %s (n=%d)' % (kind, total[kind]))
        df.append('; '.join(items))
        df.append('')
    write(os.path.join(odir, '_defaults.md'), '\n'.join(df))

    # 5. README / легенда
    rd = ['# Как читать эти файлы', '',
          'Сжатый вид отчёта по конфигурации 1С «%s». Файл на вид объектов (`Документы.md`, ...); '
          'крупные виды — каталог с файлом на объект (`Справочники/Имя.md`). Начни с `_index.md`.' % cfg_name, '',
          '## Нотация',
          '- `Имя «Синоним»` — синоним показан только если он отличается от имени (без пробелов/регистра).',
          '- `- Имя: Тип; свойство=значение; Флаг; !Флаг` — строка реквизита/измерения/ресурса. '
          '`Флаг` = Истина, `!Флаг` = Ложь (только если отличается от умолчания).',
          '- `Группа: А, Б, В` — вложенные элементы без особенностей (формы, команды, макеты, значения перечислений).',
          '- `[З]` — объект заимствован из основной конфигурации (для расширений).',
          '- Пустые значения и значения «по умолчанию» опущены — они в `_defaults.md`.',
          '- `Регистры сведений с измерением-ссылкой на этот объект` — вычислено: РС, у которых измерение допускает ссылку на объект '
          '(с раскрытием ОпределяемыйТип). Это и есть «поля через регистры сведений».',
          '- `_register_fields.md` — те же связи со стороны регистров.',
          '', '## Сокращения типов']
    if not args.no_abbrev:
        rd += ['- `%s` = %s' % (a, b) for a, b in TYPE_ABBR_LEGEND]
        rd += ['- `Стр(100)` = Строка(100, Переменная); `Стр(10,ф)` — фиксированная; `Стр` — неограниченная',
               '- `Чис(15,2)` = Число(15, 2); `Чис(3,0,+)` — неотрицательное; `Бул` = Булево']
    else:
        rd.append('- не применяются')
    rd += ['', '## Размеры файлов (КБ)'] + ['- %s: %d' % (k, round(v / 1024)) for k, v in sizes.items()]
    write(os.path.join(odir, '_README.md'), '\n'.join(rd) + '\n')

    in_size = os.path.getsize(inp)
    out_size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(odir) for f in fs)
    return cfg_name, in_size, out_size, len(allnodes), bad, sizes


def main():
    ap = argparse.ArgumentParser(description='Сжатие отчёта по конфигурации 1С в компактный Markdown/JSON')
    ap.add_argument('inputs', nargs='+', help='текстовые отчёты (основная конфигурация, расширения)')
    ap.add_argument('-o', '--out', required=True, help='каталог результата')
    ap.add_argument('--format', choices=['md', 'json'], default='md')
    ap.add_argument('--no-refs', action='store_true', help='не строить «Используется в»')
    ap.add_argument('--no-abbrev', action='store_true', help='не сокращать типы')
    ap.add_argument('--min-defaults', type=int, default=8,
                    help='мин. число объектов вида, чтобы считать умолчания (по умолч. 8)')
    ap.add_argument('--hint-len', type=int, default=200,
                    help='макс. длина Подсказка/Пояснение/Комментарий (по умолч. 200)')
    ap.add_argument('--split-bytes', type=int, default=250_000,
                    help='группа крупнее порога раскладывается по файлу на объект (по умолч. 250000)')
    args = ap.parse_args()
    for inp in args.inputs:
        name, a, b, n, bad, sizes = process(inp, args.out, args)
        print('%s: %.1f МБ -> %.1f МБ (%.1f%%), узлов: %d, нераспознанных строк: %d'
              % (name, a / 1e6, b / 1e6, 100.0 * b / a, n, bad))
        for k, v in sorted(sizes.items(), key=lambda x: -x[1])[:8]:
            print('   %-40s %8d КБ' % (k, v // 1024))


if __name__ == '__main__':
    main()
