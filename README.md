# Trustpilot Name Search

Проєкт тепер має два режими:

- CLI для точкового запуску з терміналу;
- локальний веб-інтерфейс із красивим UI для пошуку через браузер.

Пошук знаходить потенційні збіги у відгуках Trustpilot за англійським ім'ям і прізвищем, навіть якщо reviewer:

- написав ім'я з помилкою;
- вказав тільки ім'я або тільки ініціал;
- використав неповне або неточне ім'я.

Інструмент не дає 100% ідентифікації, якщо користувач анонімний або використовує довільний нікнейм. Замість цього він збирає кандидатів і ранжує їх за `score`.

## Як це працює

1. Скрипт завантажує публічні сторінки виду `https://www.trustpilot.com/review/<domain>?page=N&languages=all`.
2. Дістає reviews із вбудованого JSON-блоку `__NEXT_DATA__`.
3. Порівнює `consumer.displayName` з цільовими `first_name` і `last_name`.
4. Дає вищий `score` точним збігам і нижчий нечітким або неповним.

## Веб-інтерфейс

Найзручніший запуск:

```bash
python3 trustpilot_web_app.py
```

Після запуску відкриється локальна сторінка:

```text
http://127.0.0.1:8000/
```

На сторінці ви вводите ім'я та прізвище, натискаєте `Start search`, і результати з'являються прямо в браузері з прямими посиланнями на відгуки.

Що нового у веб-версії:

- паралельне сканування доменів для швидшого пошуку;
- ручний поріг `threshold`, можна вводити і `0.5`, і `0,5`;
- фільтр `Date from / Date to`;
- швидкі режими `Current month` і `Previous month`;
- фільтр по зірках, за замовчуванням показує тільки `4-5 stars`;
- якщо окремі домени віддають `404`, пошук не падає, а показує попередження.

## CLI запуск

```bash
python3 trustpilot_name_search.py \
  --domains-file trustpilot_domains.txt \
  --first-name John \
  --last-name Smith \
  --language all \
  --max-pages 10 \
  --threshold 0.62 \
  --csv results.csv
```

## Основні параметри

- `--domain`: домен бізнесу на Trustpilot; параметр можна повторювати.
- `--domains-file`: файл зі списком доменів, розділених пробілами, табами, комами або новими рядками.
- `--first-name`: ім'я англійською.
- `--last-name`: прізвище англійською; можна лишити порожнім.
- `--language`: `all`, `en` або інший Trustpilot language filter.
- `--max-pages`: скільки сторінок відгуків сканувати на кожен домен.
- `--threshold`: мінімальний score від `0.0` до `1.0`.
- `--json`: повернути JSON.
- `--csv`: експортувати знайдені збіги в CSV.

## Приклад результату

```text
1. score=0.93 confidence=high name='John Smith' domain=example.com rating=5 page=2 published=2026-03-16T10:00:00.000Z
   title: Fast delivery
   text : Everything was fine.
   why  : first-name:exact, last-name:exact
   link : https://www.trustpilot.com/reviews/abc123
```

## Обмеження

- Якщо reviewer name порожній, `Customer`, `Anonymous` або інший псевдонім, точність буде низька.
- Trustpilot може змінити HTML/JSON-структуру сторінок, тоді парсер треба буде підправити.
- Для великих доменів варто піднімати `--max-pages` поступово, щоб не робити зайвих запитів.

## Тести

```bash
python3 -m unittest discover -s tests
```

## Швидкий локальний запуск UI

```bash
python3 trustpilot_web_app.py
```

Потім відкрийте [http://127.0.0.1:8000/](http://127.0.0.1:8000/).

## Ваш список доменів

У репозиторії вже додано готовий файл [trustpilot_domains.txt](/Users/nuhcluv/Documents/Playground/trustpilot_domains.txt), тому запуск по всіх ваших сайтах виглядає так:

```bash
python3 trustpilot_name_search.py \
  --domains-file trustpilot_domains.txt \
  --first-name John \
  --last-name Smith \
  --language all \
  --max-pages 10 \
  --threshold 0.62 \
  --csv matches.csv
```
