# Modular BandaStation (`modular_bandastation/`)

Все форк-модули («модпаки») BandaStation живут в `modular_bandastation/`.

## Структура

- `_platform/` — инфраструктура модпаков (`SSmodpacks`, `/datum/modpack`, обвязка для модульных юнит-тестов).
- `_core/` — общие дефайны, сигналы и синглтоны форка, доступные всем модпакам.
- `<id>/` — отдельный модпак. Имя директории `<id>` должно соответствовать `^[a-z][a-z0-9_]*$`.
- `example/` — живой эталонный отключаемый модпак (`can_disable = TRUE`): демонстрирует сигналы, компоненты, локальные дефайны и модульные юнит-тесты. В прод-сборке выключается через `-DDISABLE_MODPACK_EXAMPLE` вместе с `-DDISABLE_MODPACK_PRIME_ONLY`.
- `modular_bandastation.dme` — **автогенерируемый** файл подключения. Вручную не редактировать.

Директории без `.dm`/`.dme` файлов (например, чисто ресурсные вроде `emojis220/`) пропускаются генератором.

## Контракт манифеста `_<id>.dm` и `_<id>.dme`

Каждый модпак `<id>/` обязан содержать:

1. `_<id>.dme` — список `#include` файлов модпака (обязательно включает `"_<id>.dm"`). Запрещены `../` и абсолютные пути.
2. `_<id>.dm` — манифест с ровно одним объявлением `/datum/modpack/<id>`:

```dm
/datum/modpack/my_modpack
	name = "My Modpack"
	desc = "Краткое описание модпака."
	author = "Author"
	dependencies = list(/datum/modpack/other_modpack)
	can_disable = TRUE
```

Что проверяет `tools/modpacks/modpack_tool.py` до компиляции (существование включённых файлов проверяет `dm.exe`, рантайм-целостность — `SSmodpacks`):

- Тип манифеста обязан строго совпадать с именем папки: `/datum/modpack/<id>`.
- `can_disable` — опционально, только `TRUE` или `FALSE` (по умолчанию `FALSE`). Неотключаемый модпак (`can_disable = FALSE`) не может зависеть от отключаемого (`can_disable = TRUE`).
- `dependencies` — опционально, литерал `list(...)` (однострочный или многострочный) из путей `/datum/modpack/<dep>` без неизвестных зависимостей и циклов.
- `can_disable` и `dependencies` должны задаваться без директив препроцессора (`#ifdef` и т.п.).
- Для `_platform/` (кроме `unit_tests/undefs.dm`), `_core/` и всех модпаков с `can_disable = TRUE` действует ticked-file enforcement: каждый `.dm` файл папки обязан быть подключён в её `.dme`.

## Отключение модпаков и правки в `code/`

- Отключаемый модпак `<id>` (`can_disable = TRUE`) выключается на этапе компиляции флагом `-DDISABLE_MODPACK_<ID>`.
- Если код в `code/` оборачивается в `#ifndef DISABLE_MODPACK_<ID> ... #endif`, дополнительные комментарии-метки `// BANDASTATION ...` вокруг этого блока не нужны — сам флаг уже однозначно маркирует форковую правку.

## Модульные юнит-тесты

- Новые юнит-тесты для кода форка размещаются в `tests/` соответствующего модпака (а не в `code/modules/unit_tests/`).
- Каждый `.dm` файл внутри любой директории `tests/` обязан быть подключён в `.dme` своей папки строго внутри гарда:

```dm
#if defined(UNIT_TESTS) || defined(SPACEMAN_DMM)
#include "tests/my_test.dm"
#endif
```

## Команды

Перегенерация `modular_bandastation/modular_bandastation.dme` после добавления/удаления модпака или изменения `dependencies`/`can_disable`:

```bash
python3 -m tools.modpacks.modpack_tool generate
```

Проверки (выполняются в CI):

```bash
python3 -m tools.modpacks.modpack_tool generate --check
python3 -m tools.modpacks.modpack_tool validate
python3 -m unittest discover -s tools/modpacks
```
