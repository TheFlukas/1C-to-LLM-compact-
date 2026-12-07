#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cfg_pack.py — собирает «пакет контекста» под конкретную доработку из результата cfg2compact.py.

Кладёшь один файл вместе с промптом — и модель видит объект, его связи и памятку «что проверить»,
не загружая всю конфигурацию.

Примеры:
  python3 cfg_pack.py out/УправлениеПеревозками Документы.ЗаявкаНаПеревозку -o pack.md
  python3 cfg_pack.py out/УправлениеПеревозками Док.ЗаявкаНаПеревозку Спр.Адреса --linked
  python3 cfg_pack.py out/УправлениеПеревозками --find заявк        # поиск объекта по части имени
Что попадает в пакет:
  1) нотация (как читать сокращения) и памятка по доработке;
  2) файлы запрошенных объектов (реквизиты, ТЧ, формы, «Используется в», «поля через РС»);
  3) с --linked: связанные регистры целиком (поля через РС, Движения) и краткие сводки
     по соседним объектам (типы реквизитов).
Только стандартная библиотека.
"""
import argparse
import os
import re
import sys

PREFIX_TO_GROUP = {
    'Спр': 'Справочники', 'Док': 'Документы', 'Пер': 'Перечисления',
    'ПВХ': 'ПланыВидовХарактеристик', 'ПлОбм': 'ПланыОбмена', 'БП': 'БизнесПроцессы',
    'Зад': 'Задачи', 'РС': 'РегистрыСведений', 'РН': 'РегистрыНакопления',
    'Обр': 'Обработки', 'Отч': 'Отчеты', 'ОМ': 'ОбщиеМодули', 'ОФ': 'ОбщиеФормы',
    'Подсист': 'Подсистемы', 'Подп': 'ПодпискиНаСобытия', 'ФО': 'ФункциональныеОпции',
    'ОпрТип': 'ОпределяемыеТипы', 'Роль': 'Роли', 'Конст': 'Константы',
    'РегЗад': 'РегламентныеЗадания', 'HTTP': 'HTTPСервисы', 'Web': 'WebСервисы',
    'ЖД': 'ЖурналыДокументов',
}
SINGULAR_TO_GROUP = {
    'Справочник': 'Справочники', 'Документ': 'Документы', 'Перечисление': 'Перечисления',
    'ПланВидовХарактеристик': 'ПланыВидовХарактеристик', 'ПланОбмена': 'ПланыОбмена',
    'БизнесПроцесс': 'БизнесПроцессы', 'Задача': 'Задачи', 'РегистрСведений': 'РегистрыСведений',
    'РегистрНакопления': 'РегистрыНакопления', 'Обработка': 'Обработки', 'Отчет': 'Отчеты',
    'ОбщийМодуль': 'ОбщиеМодули', 'ОпределяемыйТип': 'ОпределяемыеТипы',
}
NAME = r'[А-Яа-яЁёA-Za-z0-9_]+'

CHECKLIST = """\
## Памятка: как не упустить связанное при доработке
1. **«Используется в»** у объекта — все, кто на него ссылается (реквизиты, измерения, ПараметрыВыбора,
   подсистемы, функциональные опции, планы обмена, определяемые типы, подписки на события). Правка типа/имени/состава
   затрагивает каждого из них.
2. **«Регистры сведений с измерением-ссылкой на этот объект» («поля через РС»)** — в этой конфигурации часть «полей»
   объекта хранится в регистрах сведений. Прежде чем добавлять реквизит, проверь: нет ли уже такого значения
   в регистре (и нужно ли новое поле делать ресурсом/измерением РС, а не реквизитом).
3. **Движения / ВводитсяНаОсновании / Владельцы** — какие регистры и объекты связаны жёстко.
4. **Формы, Макеты (печатные формы), Команды** — список в файле объекта; новые поля обычно нужно вывести на форму
   и в печатную форму.
5. **Подписки на события**, у которых объект — источник (ищи `Подп.` в «Используется в»).
6. **Чего НЕТ в этом пакете:** код модулей, раскладка элементов на формах, запросы СКД/отчётов, права ролей.
   Если доработка их касается — запроси соответствующие модули (grep по выгрузке BSL по имени объекта).
7. После правки перечисли, что ещё нужно обновить (формы, макеты, обмены, отчёты, права, миграция данных).
"""


def split_blocks(text):
    parts = re.split(r'^### ', text, flags=re.M)
    return parts[0], ['### ' + p for p in parts[1:]]


class Config:
    def __init__(self, root):
        self.root = root
        self.cache = {}

    def groups(self):
        out = set()
        for f in os.listdir(self.root):
            p = os.path.join(self.root, f)
            if f.startswith('_'):
                continue
            out.add(f[:-3] if f.endswith('.md') else f)
        return out

    def names(self, group):
        d = os.path.join(self.root, group)
        if os.path.isdir(d):
            return [f[:-3] for f in os.listdir(d) if f.endswith('.md') and not f.startswith('_')]
        f = os.path.join(self.root, group + '.md')
        if os.path.isfile(f):
            _, blocks = split_blocks(open(f, encoding='utf-8').read())
            return [b[4:].split(' ')[0].split('\n')[0] for b in blocks]
        return []

    def block(self, group, name):
        key = (group, name)
        if key in self.cache:
            return self.cache[key]
        res = None
        d = os.path.join(self.root, group, name + '.md')
        if os.path.isfile(d):
            res = open(d, encoding='utf-8').read()
        else:
            f = os.path.join(self.root, group + '.md')
            if os.path.isfile(f):
                _, blocks = split_blocks(open(f, encoding='utf-8').read())
                for b in blocks:
                    if re.match(r'### %s( |\n|$)' % re.escape(name), b):
                        res = b
                        break
        self.cache[key] = res
        return res


def resolve(cfg, spec):
    """'Документы.X' | 'Док.X' | 'X' -> (группа, имя)"""
    if '.' in spec:
        g, n = spec.split('.', 1)
        g = PREFIX_TO_GROUP.get(g, g)
        if cfg.block(g, n):
            return g, n
        sys.exit('Не найден объект: %s' % spec)
    found = [(g, spec) for g in cfg.groups() if spec in cfg.names(g)]
    if len(found) == 1:
        return found[0]
    sys.exit('Имя «%s» %s. Укажи Группа.Имя.' % (spec, 'неоднозначно: ' + ', '.join(g for g, _ in found) if found else 'не найдено'))


def brief(block):
    """Заголовок + имена верхнеуровневых реквизитов/значений, без деталей."""
    lines = block.split('\n')
    out = [lines[0]]
    sec = None
    names = {}
    for ln in lines[1:]:
        m = re.match(r'^([А-Яа-яA-Za-z]+):\s*$', ln)
        if m:
            sec = m.group(1)
            names[sec] = []
            continue
        m = re.match(r'^(Реквизиты|ЗначенияПеречисления|ТабличныеЧасти|Измерения|Ресурсы): (.+)$', ln)
        if m:
            names[m.group(1)] = [x.strip() for x in m.group(2).split(', ')]
            sec = None
            continue
        if sec in ('Реквизиты', 'ТабличныеЧасти', 'Измерения', 'Ресурсы') and ln.startswith('- '):
            names[sec].append(re.split(r'[:\s]', ln[2:], maxsplit=1)[0])
        elif ln and not ln.startswith(' '):
            sec = None
    for k, v in names.items():
        if k in ('Реквизиты', 'ТабличныеЧасти', 'Измерения', 'Ресурсы', 'ЗначенияПеречисления') and v:
            out.append('%s: %s' % (k, ', '.join(v[:25]) + (' …(+%d)' % (len(v) - 25) if len(v) > 25 else '')))
    return '\n'.join(out) + '\n'


def linked_of(block):
    """(полные: регистры из «поля через РС» и Движения; соседи: типы-ссылки)"""
    full, neigh = [], []
    m = re.search(r'поля через РС.*?\n((?:- РС\..*\n?)+)', block)
    if m:
        for r in re.findall(r'^- РС\.(%s)' % NAME, m.group(1), flags=re.M):
            full.append(('РегистрыСведений', r))
    m = re.search(r'^Движения: (.+)$', block, flags=re.M)
    if m:
        for it in m.group(1).split(', '):
            mm = re.match(r'(%s)\.(%s)$' % (NAME, NAME), it.strip())
            if mm and mm.group(1) in SINGULAR_TO_GROUP:
                full.append((SINGULAR_TO_GROUP[mm.group(1)], mm.group(2)))
    for pre, nm in re.findall(r'(?<![А-Яа-яA-Za-z])(Спр|Док|Пер|ПВХ|ПлОбм|БП|Зад|ОпрТип)\.(%s)' % NAME, block):
        neigh.append((PREFIX_TO_GROUP[pre], nm))
    uniq = lambda seq: list(dict.fromkeys(seq))
    return uniq(full), uniq(neigh)


def legend(root):
    p = os.path.join(root, '_README.md')
    if not os.path.isfile(p):
        return ''
    t = open(p, encoding='utf-8').read()
    t = t.split('## Размеры файлов')[0]
    i = t.find('## Нотация')
    return '## ' + t[i + 3:] if i >= 0 else t


def find(cfg, q):
    q = q.lower()
    for g in sorted(cfg.groups()):
        hits = []
        for n in cfg.names(g):
            if q in n.lower():
                hits.append(n)
            else:
                b = cfg.block(g, n) or ''
                if q in b.split('\n', 1)[0].lower():
                    hits.append(n)
        if hits:
            print('%s: %s' % (g, ', '.join(sorted(hits)[:40]) + (' …' if len(hits) > 40 else '')))


def main():
    ap = argparse.ArgumentParser(description='Пакет контекста для доработки из результата cfg2compact.py')
    ap.add_argument('dir', help='каталог конфигурации (out/<ИмяКонфигурации>)')
    ap.add_argument('objects', nargs='*', help='Группа.Имя, Сокр.Имя (Док.X, Спр.X, РС.X) или просто Имя')
    ap.add_argument('--linked', action='store_true', help='добавить связанные регистры и краткие сводки соседей')
    ap.add_argument('--max-linked', type=int, default=8, help='сколько связанных регистров брать целиком')
    ap.add_argument('--max-neighbors', type=int, default=25)
    ap.add_argument('--budget', type=int, default=120000, help='мягкий лимит размера пакета, символов')
    ap.add_argument('--find', help='найти объекты по части имени/синонима и выйти')
    ap.add_argument('-o', '--out', help='файл результата (по умолчанию stdout)')
    a = ap.parse_args()

    cfg = Config(a.dir)
    if a.find:
        find(cfg, a.find)
        return
    if not a.objects:
        ap.error('укажи объекты или --find')

    main_objs = [resolve(cfg, s) for s in a.objects]
    parts = ['# Пакет контекста: ' + ', '.join('%s.%s' % o for o in main_objs), '',
             legend(a.dir), CHECKLIST, '## Объекты доработки', '']
    seen = set(main_objs)
    for g, n in main_objs:
        parts.append('<!-- %s.%s -->' % (g, n))
        parts.append(cfg.block(g, n))
    notes = []
    if a.linked:
        full, neigh = [], []
        for g, n in main_objs:
            f, nb = linked_of(cfg.block(g, n))
            full += f
            neigh += nb
        full = [x for x in dict.fromkeys(full) if x not in seen and cfg.block(*x)]
        neigh = [x for x in dict.fromkeys(neigh) if x not in seen and x not in full and cfg.block(*x)]
        size = sum(len(p) for p in parts)
        if full:
            parts += ['## Связанные регистры (полностью)', '']
            for x in full[:a.max_linked]:
                b = cfg.block(*x)
                if size + len(b) > a.budget:
                    notes.append('бюджет: регистр %s.%s не включён' % x)
                    continue
                parts += ['<!-- %s.%s -->' % x, b]
                size += len(b)
            if len(full) > a.max_linked:
                notes.append('ещё связанных регистров: %s' % ', '.join('%s.%s' % x for x in full[a.max_linked:]))
        if neigh:
            parts += ['## Соседние объекты (кратко: из типов реквизитов)', '']
            for x in neigh[:a.max_neighbors]:
                b = cfg.block(*x)
                b = b if len(b) < 1200 else brief(b)
                if size + len(b) > a.budget:
                    notes.append('бюджет исчерпан: остальные соседи опущены')
                    break
                parts += ['<!-- %s.%s -->' % x, b]
                size += len(b)
            if len(neigh) > a.max_neighbors:
                notes.append('соседей не показано: %d' % (len(neigh) - a.max_neighbors))
    if notes:
        parts += ['## Примечания сборщика'] + ['- ' + n for n in notes]
    text = '\n'.join(parts)
    if a.out:
        with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        print('Пакет: %s, %d КБ (%d символов)' % (a.out, len(text.encode('utf-8')) // 1024, len(text)))
    else:
        sys.stdout.write(text)


if __name__ == '__main__':
    main()
